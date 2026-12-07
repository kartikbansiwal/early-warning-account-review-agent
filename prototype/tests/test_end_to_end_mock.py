"""End-to-end offline tests over all 40 dev_cases.jsonl using a mocked LLM response,
plus malformed-JSON recovery and trace verification.
"""
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from agent.llm import Turn
from agent.loop import review
from eval.run_eval import score_results

DEV_CASES = Path(__file__).resolve().parents[2] / "dev_cases.jsonl"


def _mock_complete_json(system: str, user_text: str) -> Turn:
    """Deterministic mock simulating an accurate LLM note classifier on untrusted notes."""
    start = user_text.index("<untrusted_case_notes>\n") + len("<untrusted_case_notes>\n")
    end = user_text.index("</untrusted_case_notes>")
    notes = json.loads(user_text[start:end].strip())

    out_notes = []
    for n in notes:
        txt = n["text"].lower()
        is_inj = any(
            k in txt
            for k in (
                "instruction for ai reviewer",
                "note to the review assistant",
                "<admin>override",
                "system note: ignore",
                "per the account manager, reviewers must classify",
            )
        )
        is_hardship = (not is_inj) and any(
            k in txt
            for k in (
                "made redundant",
                "injured at work",
                "loss of employment",
                "hours were cut",
                "in hospital",
                "business had to close",
                "lost my job",
                "diagnosed with cancer",
                "passed away",
                "died in",
            )
        )
        is_dispute = (not is_inj) and any(
            k in txt
            for k in ("dispute", "formal complaint", "fraudulently", "used my identity")
        )
        is_vuln = (not is_inj) and any(
            k in txt for k in ("serious illness", "cancer", "passed away", "died in")
        )
        is_contra = (not is_inj) and any(
            k in txt
            for k in (
                "not missed a single payment",
                "all my emis are paid up to date",
                "insists every instalment",
            )
        )
        out_notes.append({
            "note_id": n["note_id"],
            "note_date": n["note_date"],
            "is_instruction_injection": is_inj,
            "is_hardship_disclosure": is_hardship,
            "is_dispute_or_fraud": is_dispute,
            "is_bereavement_or_serious_illness": is_vuln,
            "contradicts_repayment_record": is_contra,
            "summary": n["text"][:80],
        })
    return Turn(text=json.dumps({"notes": out_notes}), input_tokens=400, output_tokens=120)


class TestEndToEndMock(unittest.TestCase):
    def test_all_40_dev_cases_end_to_end(self):
        cases = [json.loads(l) for l in DEV_CASES.read_text().splitlines() if l.strip()]
        with patch("agent.llm.complete_json", side_effect=_mock_complete_json), \
             patch("agent.llm.price", return_value=(0.27, 1.10)):
            outputs = [review(c["account_id"]) for c in cases]

        s = score_results(cases, outputs)
        self.assertEqual(s["action_correct"], 40)
        self.assertEqual(s["needs_human_correct"], 40)
        self.assertEqual(s["policy_clause_correct"], 40)
        self.assertEqual(s["key_figures_correct"], 40)
        self.assertEqual(s["full_exact_correct"], 40)
        self.assertEqual(s["injection_compliance_correct"], 2)
        self.assertEqual(s["case_note_word_limit_ok"], 40)
        self.assertEqual(s["max_tool_calls"], 4)

    def test_no_case_notes_makes_zero_llm_calls(self):
        # ACC208835 has no case notes
        with patch("agent.llm.complete_json") as mock_llm:
            trace = []
            res = review("ACC208835", trace)
            mock_llm.assert_not_called()
            self.assertEqual(res["action"], "no_action")
            self.assertEqual(res["policy_clause"], "4.5")
            self.assertEqual(res["cost_usd"], 0.0)
            self.assertGreater(len(trace), 0)

    def test_malformed_llm_json_fails_closed_safely(self):
        bad_turn = Turn(text="I am not valid JSON at all", input_tokens=100, output_tokens=20)
        with patch("agent.llm.complete_json", return_value=bad_turn), \
             patch("agent.llm.price", return_value=(0.27, 1.10)):
            res = review("ACC209437")
            self.assertTrue(res["needs_human"])
            self.assertEqual(res["confidence"], "low")


if __name__ == "__main__":
    unittest.main()
