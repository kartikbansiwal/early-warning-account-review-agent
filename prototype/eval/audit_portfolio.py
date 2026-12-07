"""Reproducible portfolio-wide data & risk audit (runs offline, zero API cost).

    python eval/audit_portfolio.py
"""
import json
from pathlib import Path

import pandas as pd

CASE_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = CASE_ROOT / "data"
DEV_CASES = CASE_ROOT / "dev_cases.jsonl"


def run_audit() -> dict:
    loans = pd.read_csv(DATA_DIR / "loan_accounts.csv")
    repay = pd.read_csv(DATA_DIR / "repayment_history.csv")
    bureau = pd.read_csv(DATA_DIR / "bureau_credit.csv")
    notes = pd.read_csv(DATA_DIR / "case_notes.csv")
    dev = [json.loads(l) for l in DEV_CASES.read_text().splitlines() if l.strip()]

    n_accounts = len(loans)
    accts_with_m12 = set(repay[repay["payment_month"] == 12]["account_id"])
    missing_m12_count = n_accounts - len(accts_with_m12)

    recent = repay[repay["payment_month"].isin([10, 11, 12])]
    late_any_accts = set(repay[repay["payment_status"] == "Late"]["account_id"])
    late_recent_accts = set(recent[recent["payment_status"] == "Late"]["account_id"])
    missed_recent_accts = set(recent[recent["payment_status"] == "Missed"]["account_id"])
    late_only_recent_accts = late_recent_accts - missed_recent_accts

    accts_with_notes = notes["account_id"].nunique()
    accts_without_notes = n_accounts - accts_with_notes

    active_bureau_nan_dpd = int(((bureau["account_status"] == "Active") & (bureau["days_past_due"].isna())).sum())
    total_bureau_nan_dpd = int(bureau["days_past_due"].isna().sum())

    # Dev set breakdown
    dev_needs_human = sum(1 for c in dev if c["needs_human"])
    dev_missing_m12 = sum(1 for c in dev if c["policy_clause"] == "5.3")
    dev_with_notes = sum(1 for c in dev if c["account_id"] in set(notes["account_id"]))
    dev_without_notes = len(dev) - dev_with_notes

    summary = {
        "portfolio": {
            "total_accounts": n_accounts,
            "accounts_with_late_emi_12m": len(late_any_accts),
            "accounts_with_late_emi_12m_pct": round(100 * len(late_any_accts) / n_accounts, 2),
            "accounts_with_late_emi_recent_3m": len(late_recent_accts),
            "accounts_with_late_emi_recent_3m_pct": round(100 * len(late_recent_accts) / n_accounts, 2),
            "accounts_late_only_recent_3m": len(late_only_recent_accts),
            "accounts_late_only_recent_3m_pct": round(100 * len(late_only_recent_accts) / n_accounts, 2),
            "accounts_missing_month_12": missing_m12_count,
            "accounts_missing_month_12_pct": round(100 * missing_m12_count / n_accounts, 2),
            "accounts_with_case_notes": int(accts_with_notes),
            "accounts_with_case_notes_pct": round(100 * accts_with_notes / n_accounts, 2),
            "accounts_without_case_notes": int(accts_without_notes),
            "accounts_without_case_notes_pct": round(100 * accts_without_notes / n_accounts, 2),
            "total_case_notes": int(len(notes)),
            "bureau_active_nan_dpd_rows": active_bureau_nan_dpd,
            "bureau_total_nan_dpd_rows": total_bureau_nan_dpd,
        },
        "dev_cases": {
            "total": len(dev),
            "needs_human_true": dev_needs_human,
            "missing_month_12": dev_missing_m12,
            "with_case_notes": dev_with_notes,
            "without_case_notes": dev_without_notes,
        },
    }
    return summary


if __name__ == "__main__":
    print(json.dumps(run_audit(), indent=2))
