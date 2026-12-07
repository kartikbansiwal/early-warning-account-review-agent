"""Loads the portfolio data once and serves look-ups by account."""
import os
from functools import lru_cache
from pathlib import Path

import pandas as pd

CASE_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.getenv("CASE_DATA_DIR", CASE_ROOT / "data"))
POLICY_PATH = Path(os.getenv("CASE_POLICY_PATH", CASE_ROOT / "policy" / "early_warning_policy.md"))


@lru_cache(maxsize=1)
def tables() -> dict:
    t = {n: pd.read_csv(DATA_DIR / f"{n}.csv") for n in
         ["customers", "loan_accounts", "repayment_history", "bureau_credit", "collections_events", "case_notes"]}
    t["loans_by_id"] = t["loan_accounts"].set_index("account_id")
    t["customers_by_id"] = t["customers"].set_index("customer_id")
    return t


def customer_id_for(account_id: str) -> str:
    return tables()["loans_by_id"].loc[account_id, "customer_id"]


def account_exists(account_id: str) -> bool:
    return account_id in tables()["loans_by_id"].index
