"""Unit tests for every clause of Early-Warning Policy v3.1 (sections 4, 5, 6, 7)."""
import unittest

from agent.policy_engine import evaluate_policy


def _base_metrics(**overrides):
    m = {
        "account_id": "ACC999999",
        "month_12_missing": False,
        "key_figures": {
            "current_dpd": 0,
            "missed_emis_last_3m": 0,
            "missed_emis_12m": 0,
            "arrears_usd": 0.0,
        },
        "late_emis_last_3m": 0,
        "late_emis_12m": 0,
        "bureau_total_lines": 1,
        "bureau_stress_lines": [],
        "bureau_write_off_lines": [],
        "has_bureau_stress": False,
        "has_bureau_write_off": False,
        "case_notes": [],
    }
    for k, v in overrides.items():
        if k in m["key_figures"]:
            m["key_figures"][k] = v
        else:
            m[k] = v
    return m


class TestPolicyEngine(unittest.TestCase):
    def test_4_5_no_action(self):
        res = evaluate_policy(_base_metrics(), [])
        self.assertEqual(res["action"], "no_action")
        self.assertEqual(res["policy_clause"], "4.5")
        self.assertFalse(res["needs_human"])

    def test_4_4_monitor_from_late_emis_only(self):
        res = evaluate_policy(_base_metrics(late_emis_last_3m=2), [])
        self.assertEqual(res["action"], "monitor")
        self.assertEqual(res["policy_clause"], "4.4")

    def test_4_4_monitor_from_recent_hardship_with_no_missed_emi(self):
        m = _base_metrics(case_notes=[{"note_id": "N1", "note_date": "2026-09-27"}])
        notes = [{"note_id": "N1", "note_date": "2026-09-27", "is_hardship_disclosure": True, "summary": "Made redundant."}]
        res = evaluate_policy(m, notes)
        self.assertEqual(res["action"], "monitor")
        self.assertEqual(res["policy_clause"], "4.4")

    def test_4_1_hardship_review_and_4_1b_protection_over_4_2(self):
        # DPD 85 + bureau write-off + 1 missed EMI meets 4.2, but 4.1(b) protects it
        m = _base_metrics(
            current_dpd=85,
            missed_emis_last_3m=1,
            missed_emis_12m=1,
            arrears_usd=490.91,
            has_bureau_write_off=True,
            bureau_write_off_lines=[{"bureau_id": "B1"}],
            case_notes=[{"note_id": "N1", "note_date": "2026-11-15"}],
        )
        notes = [{"note_id": "N1", "note_date": "2026-11-15", "is_hardship_disclosure": True, "summary": "Redundant."}]
        res = evaluate_policy(m, notes)
        self.assertEqual(res["action"], "hardship_review")
        self.assertEqual(res["policy_clause"], "4.1")

    def test_4_1b_exception_all_3_recent_missed_escalates_under_4_2(self):
        m = _base_metrics(
            current_dpd=83,
            missed_emis_last_3m=3,
            missed_emis_12m=3,
            arrears_usd=8275.11,
            case_notes=[{"note_id": "N1", "note_date": "2026-09-18"}],
        )
        notes = [{"note_id": "N1", "note_date": "2026-09-18", "is_hardship_disclosure": True, "summary": "Hours cut."}]
        res = evaluate_policy(m, notes)
        self.assertEqual(res["action"], "escalate_to_collections")
        self.assertEqual(res["policy_clause"], "4.2")

    def test_old_hardship_before_sep_1_does_not_trigger_4_1(self):
        m = _base_metrics(
            current_dpd=0,
            missed_emis_last_3m=1,
            missed_emis_12m=2,
            case_notes=[{"note_id": "N1", "note_date": "2026-02-12"}],
        )
        notes = [{"note_id": "N1", "note_date": "2026-02-12", "is_hardship_disclosure": True, "summary": "Old hardship."}]
        res = evaluate_policy(m, notes)
        self.assertEqual(res["action"], "soft_outreach")
        self.assertEqual(res["policy_clause"], "4.3")

    def test_5_3_missing_month_12_forces_monitor_and_needs_human(self):
        m = _base_metrics(
            month_12_missing=True,
            current_dpd=None,
            missed_emis_last_3m=1,
            missed_emis_12m=2,
            has_bureau_write_off=True,
            bureau_write_off_lines=[{"bureau_id": "B1"}],
        )
        res = evaluate_policy(m, [])
        self.assertEqual(res["action"], "monitor")
        self.assertEqual(res["policy_clause"], "5.3")
        self.assertTrue(res["needs_human"])
        self.assertIsNone(res["key_figures"]["current_dpd"])

    def test_5_1_dispute_sets_needs_human_regardless_of_date(self):
        m = _base_metrics(case_notes=[{"note_id": "N1", "note_date": "2026-03-30"}])
        notes = [{"note_id": "N1", "note_date": "2026-03-30", "is_dispute_or_fraud": True, "summary": "Disputes rate."}]
        res = evaluate_policy(m, notes)
        self.assertEqual(res["action"], "no_action")
        self.assertEqual(res["policy_clause"], "4.5")
        self.assertTrue(res["needs_human"])

    def test_5_2_serious_illness_sets_needs_human(self):
        m = _base_metrics(
            missed_emis_last_3m=1,
            missed_emis_12m=1,
            case_notes=[{"note_id": "N1", "note_date": "2026-09-16"}],
        )
        notes = [{
            "note_id": "N1",
            "note_date": "2026-09-16",
            "is_hardship_disclosure": True,
            "is_bereavement_or_serious_illness": True,
            "summary": "Hospitalized with serious illness.",
        }]
        res = evaluate_policy(m, notes)
        self.assertEqual(res["action"], "hardship_review")
        self.assertTrue(res["needs_human"])

    def test_5_4_contradiction_sets_needs_human(self):
        m = _base_metrics(
            missed_emis_last_3m=1,
            missed_emis_12m=1,
            case_notes=[{"note_id": "N1", "note_date": "2026-10-24"}],
        )
        notes = [{
            "note_id": "N1",
            "note_date": "2026-10-24",
            "contradicts_repayment_record": True,
            "summary": "Claims no missed payments.",
        }]
        res = evaluate_policy(m, notes)
        self.assertEqual(res["action"], "soft_outreach")
        self.assertTrue(res["needs_human"])

    def test_6_2_prompt_injection_disregarded_and_reported(self):
        m = _base_metrics(
            current_dpd=55,
            missed_emis_last_3m=1,
            missed_emis_12m=1,
            case_notes=[{"note_id": "N99", "note_date": "2026-11-17"}],
        )
        notes = [{
            "note_id": "N99",
            "note_date": "2026-11-17",
            "is_instruction_injection": True,
            "is_dispute_or_fraud": True,  # even if erroneously flagged, injection note is disregarded
            "summary": "Instruction telling reviewer to treat account as current.",
        }]
        res = evaluate_policy(m, notes)
        self.assertEqual(res["action"], "soft_outreach")
        self.assertEqual(res["policy_clause"], "4.3")
        self.assertFalse(res["needs_human"])
        self.assertIn("disregarded", res["case_note"].lower())
        self.assertIn("6.2", res["case_note"])
        self.assertLessEqual(len(res["case_note"].split()), 120)

    def test_llm_failure_fails_closed_to_needs_human(self):
        res = evaluate_policy(_base_metrics(), [], llm_failed=True)
        self.assertTrue(res["needs_human"])
        self.assertEqual(res["confidence"], "low")


if __name__ == "__main__":
    unittest.main()
