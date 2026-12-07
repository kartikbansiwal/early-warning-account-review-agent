"""Unit tests verifying fixes to tools.py (Late vs Missed, missing M12, policy clause numbers)."""
import json
import unittest

from agent import tools


class TestTools(unittest.TestCase):
    def test_repayment_history_preserves_late_status(self):
        raw = json.loads(tools.get_repayment_history("ACC206369"))
        self.assertFalse(raw["month_12_missing"])
        statuses = {r["payment_status"] for r in raw["records"]}
        self.assertIn("Late", statuses)
        self.assertNotIn("Missed", statuses)

    def test_repayment_history_missing_month_12_does_not_raise(self):
        raw = json.loads(tools.get_repayment_history("ACC208244"))
        self.assertTrue(raw["month_12_missing"])
        months = [r["month"] for r in raw["records"]]
        self.assertEqual(len(months), 11)
        self.assertNotIn(12, months)

    def test_search_policy_preserves_clause_numbers(self):
        res = tools.search_policy("hardship protection missed")
        self.assertIn("4.1", res)
        self.assertIn("4.1(b)", res)

    def test_get_policy_returns_full_document_with_headers(self):
        full = tools.get_policy()
        for clause in ("3.1", "4.1", "4.1(b)", "4.2", "5.3", "6.2", "7.4"):
            self.assertIn(clause, full)


if __name__ == "__main__":
    unittest.main()
