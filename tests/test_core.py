import base64
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from core import (FixtureAdapter, Policy, build_report, cpmm_exit_proceeds,
                  parse_mint_authorities, split_schedule)

FIXTURE = os.path.join(os.path.dirname(__file__), "..", "fixtures", "demo_wallet.json")


class ExitMath(unittest.TestCase):
    def test_small_position_near_spot(self):
        # $100 into a $2M pool: proceeds ~ $99.99
        self.assertAlmostEqual(cpmm_exit_proceeds(100, 2_000_000), 99.99, places=2)

    def test_position_equal_to_quote_reserve_halves(self):
        # P = Q -> proceeds = P/2
        self.assertAlmostEqual(cpmm_exit_proceeds(5_000, 10_000), 2_500.0)

    def test_no_pool_no_proceeds(self):
        self.assertEqual(cpmm_exit_proceeds(1_000, 0), 0.0)

    def test_schedule_caps_at_participation(self):
        sched = split_schedule(2_000, 26_000, 0.10)
        self.assertEqual(sched["daily_cap_usd"], 2_600.0)
        self.assertEqual(sched["days"], 1)
        sched = split_schedule(3_600, 1_100, 0.10)
        self.assertEqual(sched["days"], 33)  # ceil(3600/110)

    def test_schedule_no_volume_is_forever(self):
        self.assertIsNone(split_schedule(100, 0)["days"])


class MintParsing(unittest.TestCase):
    def test_authority_flags(self):
        raw = bytearray(82)
        struct.pack_into("<I", raw, 0, 1)    # mint authority live
        struct.pack_into("<I", raw, 46, 0)   # freeze authority revoked
        mint_live, freeze_live = parse_mint_authorities(
            base64.b64encode(bytes(raw)).decode())
        self.assertTrue(mint_live)
        self.assertFalse(freeze_live)


class FixtureReport(unittest.TestCase):
    def setUp(self):
        adapter = FixtureAdapter(FIXTURE)
        self.report = build_report(adapter.data["wallet"], adapter.scan(""),
                                   Policy(), mode="FIXTURE")
        self.by_symbol = {h["symbol"]: h for h in self.report["holdings"]}

    def test_verdicts_cover_the_spectrum(self):
        self.assertEqual(self.by_symbol["USDC"]["verdict"], "EXITABLE")
        self.assertEqual(self.by_symbol["TAILCAT"]["verdict"], "ILLIQUID_TRAP")
        self.assertEqual(self.by_symbol["GHOST"]["verdict"], "NO_MARKET")
        self.assertEqual(self.by_symbol["DUST"]["verdict"], "DUST")

    def test_paper_overstates_realizable(self):
        t = self.report["totals"]
        self.assertGreater(t["paper_usd"], t["realizable_usd_one_shot"])
        self.assertGreater(t["trapped_usd"], 0)

    def test_every_holding_is_sourced(self):
        for h in self.report["holdings"]:
            self.assertTrue(h["sources"], h["symbol"])
            self.assertTrue(h["reasons"], h["symbol"])


if __name__ == "__main__":
    unittest.main()
