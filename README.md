# TailExit

**An exit-liquidity agent for Solana long-tail wallets.**
Wallets show balance × spot price. TailExit answers the harder question:
*if I had to sell today, what would I actually get?*

Paste a Solana wallet and the agent reads its SPL + Token-2022 holdings
on-chain, pulls CoinGecko onchain pool data for every mint, simulates
selling each position into its deepest Solana DEX pool, and returns:

- **Paper value vs realizable value** (one-shot), and the exit haircut %
- A verdict per holding: `EXITABLE`, `EXIT_IN_TRANCHES`, `ILLIQUID_TRAP`,
  `NO_MARKET`, or `DUST` — each with grounded reasons
- A **tranche exit plan**: days-to-exit and per-day amounts, capped at a
  policy share of 24h volume (default 10%)
- Caution flags read from Solana itself: live mint authority, live freeze
  authority, very young deepest pool
- A **watch loop** that re-scans, alerts only when a verdict changes, and
  appends every decision to `decision-log.jsonl`

Every number carries the endpoint it came from. No figure is invented.

![TailExit demo report](docs/screenshot-demo.png)

*Screenshot: offline fixture demo (`python3 app.py demo`), labelled as such
in the report itself. Live mode produces the same layout from real data.*

## Quick start (from zero)

Requirements: Python 3.10+. No packages to install — standard library only.

```bash
git clone <this-repo>
cd tailexit

# 1. Offline demo, no key, no network (fixture data, clearly labelled)
python3 app.py demo

# 2. Live scan of any Solana wallet (keyless, rate-limited)
python3 app.py scan <WALLET_ADDRESS>

# 3. Web UI
python3 app.py serve --port 8765     # http://127.0.0.1:8765

# 4. Agent watch step (alerts on verdict change, writes decision log)
python3 app.py watch <WALLET_ADDRESS> --once

# Tests
python3 -m unittest discover -s tests -v
```

## Configuration

Copy `.env.example` to `.env` (or export the variables):

| Variable | Required | Meaning |
|---|---|---|
| `COINGECKO_API_KEY` | No | CoinGecko Analyst/Pro key. With it, calls go to `pro-api.coingecko.com` with header `x-cg-pro-api-key`. Without it, keyless GeckoTerminal public endpoints are used at lower rate limits. |
| `SOLANA_RPC_URL` | No | Solana RPC endpoint. Default `https://api.mainnet-beta.solana.com`. |
| `TAILEXIT_MAX_RANK_MINTS` | No | Cap on mints batch-priced when ranking a wallet (default 300). When the cap bites, the report mode line says so — never silently. |

Exit policy lives in `policy.json` (copy `policy.example.json`):
max one-shot price impact %, max days-to-exit, participation rate of 24h
volume, dust floor, minimum pool age.

**Never commit a real API key.** `.env` and `policy.json` are git-ignored;
only `.env.example` (empty values) is in the repo.

## How CoinGecko API is used

CoinGecko data is the product, not decoration: remove it and there is no
price, no reserve, no volume — no simulation and no verdict.

| Purpose | With Analyst/Pro key | Keyless fallback |
|---|---|---|
| Rank a wallet's mints by paper value (30/call) | `GET pro-api.coingecko.com/api/v3/onchain/networks/solana/tokens/multi/{addresses}` | `GET api.geckoterminal.com/api/v2/networks/solana/tokens/multi/{addresses}` |
| Deepest pool, reserve, 24h volume, pool age/count per mint | `GET pro-api.coingecko.com/api/v3/onchain/networks/solana/tokens/{mint}/pools?include=base_token,quote_token,dex` | `GET api.geckoterminal.com/api/v2/networks/solana/tokens/{mint}/pools?include=base_token,quote_token,dex` |

Auth (key mode): header `x-cg-pro-api-key: <key>`, read from the
environment only. The report's `mode` field states which path ran
(`live-pro`, `live-keyless`, or `FIXTURE`), and each holding lists its
source endpoints.

The exit math: for a position worth `P` at spot in a balanced
constant-product pool with total reserve `R`, one-shot proceeds are
estimated as `P / (1 + P/(R/2))`. The tranche schedule caps daily selling
at the policy participation rate × CoinGecko 24h pool volume.

## How Solana is used

- **Holdings**: `getTokenAccountsByOwner` over both the SPL Token program
  (`TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA`) and Token-2022
  (`TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb`) — real on-chain balances
  for any wallet address, no connection or signing required.
- **Authority risk**: `getMultipleAccounts` on each mint; mint-authority
  and freeze-authority option flags are parsed from the mint account
  layout itself.
- **Market side**: all CoinGecko onchain queries use network id `solana`;
  pools, reserves and volumes are Solana DEX data.
- The agent is read-only by design: it never signs, swaps, or moves funds.

## Honest limitations

- Realizable value is a constant-product **estimate** from a reserve
  snapshot, not a swap quote. Concentrated-liquidity pools differ.
- **DEX-only**: CEX liquidity is not counted; the report flags this on
  every trapped verdict.
- Keyless mode is rate-limited; the Analyst key (500 RPM) removes the
  ranking cap for wallets with thousands of dust accounts.

## Attribution

Market data by [CoinGecko API](https://www.coingecko.com/en/api)
(onchain DEX data via GeckoTerminal). Attribution is shown in the CLI
report, the JSON report, and the web UI footer wherever data is displayed.

Built for the CoinGecko × Superteam **Long Tail** hackathon, AI Agents
track (build window 1–15 Dec 2026). New project, built during the
hackathon.
