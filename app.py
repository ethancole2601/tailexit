#!/usr/bin/env python3
"""TailExit — an exit-liquidity agent for Solana long-tail wallets.

Usage:
  python3 app.py demo                      # offline fixture report (labelled)
  python3 app.py scan <wallet>             # live scan (keyless or Analyst key)
  python3 app.py scan <wallet> --json      # machine-readable report
  python3 app.py watch <wallet> --once     # agent loop step: alert on change
  python3 app.py serve --port 8765         # local web UI

Environment:
  COINGECKO_API_KEY   Analyst/Pro key (optional; keyless mode without it)
  SOLANA_RPC_URL      default https://api.mainnet-beta.solana.com
"""
from __future__ import annotations

import argparse
import html
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core import FixtureAdapter, LiveAdapter, Policy, build_report  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE = os.path.join(HERE, "fixtures", "demo_wallet.json")
STATE = os.path.join(HERE, ".tailexit-state.json")
LOG = os.path.join(HERE, "decision-log.jsonl")


def make_report(wallet: str | None, fixture: bool, policy: Policy) -> dict:
    if fixture:
        adapter = FixtureAdapter(FIXTURE)
        return build_report(adapter.data["wallet"], adapter.scan(wallet or ""),
                            policy, mode="FIXTURE (offline demo data)")
    adapter = LiveAdapter()
    enriched = adapter.scan(wallet)
    mode = adapter.mode + (" (ranking capped, see TAILEXIT_MAX_RANK_MINTS)"
                           if getattr(adapter, "rank_truncated", False) else "")
    return build_report(wallet, enriched, policy, mode=mode)


def render_text(report: dict) -> str:
    t = report["totals"]
    lines = [
        f"TailExit — {report['question']}",
        f"wallet {report['wallet']}  mode {report['mode']}  {report['generated_at']}",
        f"paper ${t['paper_usd']:,.2f}  ->  realizable one-shot "
        f"${t['realizable_usd_one_shot']:,.2f}  (haircut {t['exit_haircut_pct']}%)  "
        f"trapped ${t['trapped_usd']:,.2f}",
        "",
    ]
    for h in report["holdings"]:
        lines.append(
            f"[{h['verdict']:<16}] {h['symbol']:<10} paper ${h['paper_usd']:>12,.2f}  "
            f"realizable ${h['realizable_usd']:>12,.2f}  "
            f"impact {h['price_impact_pct']}%  pools {h['pool_count']}")
        for reason in h["reasons"]:
            lines.append(f"    - {reason}")
        if h["schedule"]["tranches_usd"]:
            tranches = h["schedule"]["tranches_usd"]
            shown = tranches if len(tranches) <= 7 else tranches[:3] + ["..."] + tranches[-1:]
            lines.append(f"    - exit plan: {h['schedule']['days']} day(s), "
                         f"tranches {shown}")
        lines.append(f"    - sources: {'; '.join(h['sources'])}")
    lines += ["", report["attribution"]]
    return "\n".join(lines)


def render_html(report: dict) -> str:
    t = report["totals"]
    rows = ""
    for h in report["holdings"]:
        reasons = "<br>".join(html.escape(r) for r in h["reasons"])
        rows += (f"<tr><td><b>{html.escape(h['verdict'])}</b></td>"
                 f"<td>{html.escape(h['symbol'])}</td>"
                 f"<td>${h['paper_usd']:,.2f}</td>"
                 f"<td>${h['realizable_usd']:,.2f}</td>"
                 f"<td>{h['price_impact_pct']}%</td>"
                 f"<td>{reasons}</td></tr>")
    return f"""<!doctype html><html><head><meta charset="utf-8">
<title>TailExit</title><style>
body{{font-family:system-ui,sans-serif;max-width:980px;margin:2rem auto;padding:0 1rem;background:#0b1020;color:#e8ecf8}}
table{{border-collapse:collapse;width:100%}}td,th{{border-bottom:1px solid #2a3355;padding:.5rem;text-align:left;vertical-align:top}}
input,button{{font-size:1rem;padding:.5rem}} .card{{background:#141b36;border-radius:12px;padding:1rem;margin:1rem 0}}
</style></head><body>
<h1>TailExit</h1><p>{html.escape(report['question'])}</p>
<form method="get" action="/scan">
<input name="wallet" size="52" placeholder="Solana wallet address">
<button>Scan wallet</button> <a href="/demo" style="color:#8fd">offline demo</a></form>
<div class="card"><b>Paper ${t['paper_usd']:,.2f}</b> &rarr;
<b>Realizable one-shot ${t['realizable_usd_one_shot']:,.2f}</b>
(haircut {t['exit_haircut_pct']}%, trapped ${t['trapped_usd']:,.2f})<br>
<small>wallet {html.escape(report['wallet'])} · mode {html.escape(report['mode'])} ·
{html.escape(report['generated_at'])}</small></div>
<table><tr><th>Verdict</th><th>Token</th><th>Paper</th><th>Realizable</th>
<th>Impact</th><th>Why (grounded)</th></tr>{rows}</table>
<p><small>{html.escape(report['attribution'])}</small></p>
</body></html>"""


def watch_once(wallet: str, fixture: bool, policy: Policy) -> dict:
    """One agent step: scan, diff verdicts vs last state, log the decision."""
    report = make_report(wallet, fixture, policy)
    previous = {}
    if os.path.exists(STATE):
        with open(STATE) as fh:
            previous = json.load(fh).get(wallet or "demo", {})
    alerts = []
    current = {}
    for h in report["holdings"]:
        current[h["mint"]] = h["verdict"]
        old = previous.get(h["mint"])
        if old and old != h["verdict"]:
            alerts.append(f"{h['symbol']}: {old} -> {h['verdict']}")
    state = {}
    if os.path.exists(STATE):
        with open(STATE) as fh:
            state = json.load(fh)
    state[wallet or "demo"] = current
    with open(STATE, "w") as fh:
        json.dump(state, fh, indent=1)
    with open(LOG, "a") as fh:
        fh.write(json.dumps({"at": report["generated_at"], "wallet": report["wallet"],
                             "mode": report["mode"], "totals": report["totals"],
                             "alerts": alerts}) + "\n")
    return {"report": report, "alerts": alerts}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        policy = Policy.load(os.path.join(HERE, "policy.json"))
        try:
            if parsed.path == "/demo":
                report = make_report(None, fixture=True, policy=policy)
            elif parsed.path == "/scan":
                wallet = parse_qs(parsed.query).get("wallet", [""])[0].strip()
                if not wallet:
                    raise ValueError("wallet query parameter is required")
                report = make_report(wallet, fixture=False, policy=policy)
            elif parsed.path == "/api/report":
                qs = parse_qs(parsed.query)
                if qs.get("demo"):
                    report = make_report(None, fixture=True, policy=policy)
                else:
                    report = make_report(qs.get("wallet", [""])[0], False, policy)
                body = json.dumps(report, indent=1).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
                return
            else:
                report = make_report(None, fixture=True, policy=policy)
            body = render_html(report).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)
        except Exception as exc:  # surface the real error, never fabricate a report
            body = f"TailExit error: {html.escape(str(exc))}".encode()
            self.send_response(502)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)

    def log_message(self, *args):  # keep demo output clean
        pass


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo")
    for name in ("scan", "watch"):
        p = sub.add_parser(name)
        p.add_argument("wallet", nargs="?", default="")
        p.add_argument("--fixture", action="store_true")
        p.add_argument("--json", action="store_true")
        p.add_argument("--once", action="store_true", help="watch: single step")
    serve = sub.add_parser("serve")
    serve.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    policy = Policy.load(os.path.join(HERE, "policy.json"))

    if args.cmd == "demo":
        print(render_text(make_report(None, fixture=True, policy=policy)))
    elif args.cmd == "scan":
        if not args.fixture and not args.wallet:
            parser.error("scan needs a wallet address (or --fixture)")
        report = make_report(args.wallet or None, args.fixture, policy)
        print(json.dumps(report, indent=1) if args.json else render_text(report))
    elif args.cmd == "watch":
        result = watch_once(args.wallet or None, args.fixture, policy)
        print(render_text(result["report"]))
        print("\nALERTS:", result["alerts"] or "none (verdicts unchanged)")
    elif args.cmd == "serve":
        print(f"TailExit UI on http://127.0.0.1:{args.port} (Ctrl+C to stop)")
        HTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
