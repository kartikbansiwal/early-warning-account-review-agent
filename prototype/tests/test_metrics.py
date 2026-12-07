"""Unit tests for deterministic repayment, bureau, and arrears calculations."""
import json
import unittest
from pathlib import Path

from agent.metrics import extract_account_metrics

DEV_CASES = Path(__file__).resolve().parents[2] / "dev_cases.jsonl"


class TestMetrics(unittest.TestCase):
    def test_all_40_dev_cases_key_figures_exact_match(self):
        cases = [json.loads(l) for l in DEV_CASES.read_text().splitlines() if l.strip()]
        self.assertEqual(len(cases), 40)
        for c in cases:
            m = extract_account_metrics(c["account_id"])
            kf = m["key_figures"]
            exp = c["key_figures"]
            self.assertEqual(kf["current_dpd"], exp["current_dpd"], f"DPD mismatch on {c['account_id']}")
            self.assertEqual(kf["missed_emis_last_3m"], exp["missed_emis_last_3m"], f"missed_3m mismatch on {c['account_id']}")
            self.assertEqual(kf["missed_emis_12m"], exp["missed_emis_12m"], f"missed_12m mismatch on {c['account_id']}")
            self.assertAlmostEqual(kf["arrears_usd"], exp["arrears_usd"], places=2, msg=f"arrears mismatch on {c['account_id']}")

    def test_late_emi_not_counted_as_missed(self):
        # ACC206369 has 2 recent late (paid in full) EMIs and 0 missed EMIs
        m = extract_account_metrics("ACC206369")
        self.assertEqual(m["key_figures"]["missed_emis_last_3m"], 0)
        self.assertEqual(m["key_figures"]["missed_emis_12m"], 0)
        self.assertEqual(m["late_emis_last_3m"], 2)
        self.assertEqual(m["key_figures"]["arrears_usd"], 0.0)

    def test_missing_month_12_flagged_gracefully(self):
        for acct in ("ACC208244", "ACC201335"):
            m = extract_account_metrics(acct)
            self.assertTrue(m["month_12_missing"])
            self.assertIsNone(m["key_figures"]["current_dpd"])
            self.assertGreaterEqual(m["key_figures"]["missed_emis_last_3m"], 1)

    def test_unknown_account_raises(self):
        with self.assertRaises(ValueError):
            extract_account_metrics("ACC_DOES_NOT_EXIST")


if __name__ == "__main__":
    unittest.main()
