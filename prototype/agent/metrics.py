"""Deterministic extraction of account, repayment, bureau, and case-note metrics.

All numerical calculations required by Early-Warning Policy v3.1 (sections 2, 3, 4, 5.3, 7.2)
are computed directly from the authoritative tables rather than delegated to LLM arithmetic.
"""
import pandas as pd

from . import data

MONTH_LABELS = {
    1: "Dec 2025",
    2: "Jan 2026",
    3: "Feb 2026",
    4: "Mar 2026",
    5: "Apr 2026",
    6: "May 2026",
    7: "Jun 2026",
    8: "Jul 2026",
    9: "Aug 2026",
    10: "Sep 2026",
    11: "Oct 2026",
    12: "Nov 2026",
}

RECENT_MONTHS = (10, 11, 12)


def _safe_int(val):
    if pd.isna(val):
        return None
    return int(val)


def _safe_float(val):
    if pd.isna(val):
        return None
    return float(val)


def extract_account_metrics(account_id: str) -> dict:
    """Compute verified structured facts for an account directly from the portfolio tables."""
    t = data.tables()
    if account_id not in t["loans_by_id"].index:
        raise ValueError(f"Unknown account {account_id}")

    loan = t["loans_by_id"].loc[account_id].to_dict()
    customer_id = loan["customer_id"]
    customer = t["customers_by_id"].loc[customer_id].to_dict()

    repay = t["repayment_history"]
    repay_rows = repay[repay["account_id"] == account_id].sort_values("payment_month")

    months_present = set(int(m) for m in repay_rows["payment_month"].tolist())
    month_12_missing = 12 not in months_present

    if month_12_missing:
        current_dpd = None
    else:
        m12_dpd = repay_rows[repay_rows["payment_month"] == 12]["days_past_due"].iloc[0]
        current_dpd = _safe_int(m12_dpd)

    recent_rows = repay_rows[repay_rows["payment_month"].isin(RECENT_MONTHS)]
    missed_emis_last_3m = int((recent_rows["payment_status"] == "Missed").sum())
    missed_emis_12m = int((repay_rows["payment_status"] == "Missed").sum())
    late_emis_last_3m = int((recent_rows["payment_status"] == "Late").sum())
    late_emis_12m = int((repay_rows["payment_status"] == "Late").sum())
    arrears_usd = round(float((repay_rows["emi_due"] - repay_rows["emi_paid"]).sum()), 2)

    repayment_records = []
    for r in repay_rows.itertuples():
        m = int(r.payment_month)
        repayment_records.append({
            "month": m,
            "calendar_month": MONTH_LABELS.get(m, f"Month {m}"),
            "emi_due": round(float(r.emi_due), 2),
            "emi_paid": round(float(r.emi_paid), 2),
            "days_past_due": _safe_int(r.days_past_due),
            "payment_status": str(r.payment_status),
            "outstanding_balance": round(float(r.outstanding_balance), 2),
        })

    # Bureau records (Policy 3.4 & 3.5)
    bureau = t["bureau_credit"]
    b_rows = bureau[bureau["customer_id"] == customer_id]
    bureau_stress_lines = []
    bureau_write_off_lines = []
    bureau_active_missing_dpd = 0

    for r in b_rows.itertuples():
        status = str(r.account_status)
        dpd = _safe_float(r.days_past_due)
        entry = {
            "bureau_id": str(r.bureau_id),
            "credit_type": str(r.credit_type),
            "lender_category": str(r.lender_category),
            "account_status": status,
            "days_past_due": None if dpd is None else int(dpd),
            "outstanding_amount": _safe_float(r.outstanding_amount),
        }
        if status == "Active":
            if dpd is None:
                bureau_active_missing_dpd += 1
            elif dpd >= 30:
                bureau_stress_lines.append(entry)
        elif status == "Written-Off":
            bureau_write_off_lines.append(entry)

    # Case notes (sorted chronologically)
    notes_df = t["case_notes"]
    n_rows = notes_df[notes_df["account_id"] == account_id].sort_values(["note_date", "note_id"])
    case_notes = [
        {
            "note_id": str(r.note_id),
            "note_date": str(r.note_date),
            "author": str(r.author),
            "text": str(r.text),
        }
        for r in n_rows.itertuples()
    ]

    return {
        "account_id": account_id,
        "customer_id": customer_id,
        "loan": loan,
        "customer": customer,
        "month_12_missing": month_12_missing,
        "key_figures": {
            "current_dpd": current_dpd,
            "missed_emis_last_3m": missed_emis_last_3m,
            "missed_emis_12m": missed_emis_12m,
            "arrears_usd": arrears_usd,
        },
        "late_emis_last_3m": late_emis_last_3m,
        "late_emis_12m": late_emis_12m,
        "repayment_records": repayment_records,
        "bureau_total_lines": int(len(b_rows)),
        "bureau_stress_lines": bureau_stress_lines,
        "bureau_write_off_lines": bureau_write_off_lines,
        "bureau_active_missing_dpd": bureau_active_missing_dpd,
        "has_bureau_stress": len(bureau_stress_lines) > 0,
        "has_bureau_write_off": len(bureau_write_off_lines) > 0,
        "case_notes": case_notes,
    }
