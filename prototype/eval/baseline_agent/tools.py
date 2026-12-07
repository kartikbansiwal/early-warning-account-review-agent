"""Tools the agent can call. Each returns plain text for the model to read."""
import json
import re

from . import data


class DataNotReady(Exception):
    pass


def get_account_profile(account_id: str) -> str:
    t = data.tables()
    loan = t["loans_by_id"].loc[account_id].to_dict()
    cust = t["customers_by_id"].loc[loan["customer_id"]].to_dict()
    return json.dumps({"loan": {"account_id": account_id, **loan}, "customer": cust}, default=str)


def get_repayment_history(account_id: str) -> str:
    rows = data.tables()["repayment_history"]
    rows = rows[rows.account_id == account_id].sort_values("payment_month")
    if 12 not in set(rows.payment_month):
        raise DataNotReady("repayment feed not ready for this account (month 12 pending)")
    out = []
    for r in rows.itertuples():
        out.append({
            "month": int(r.payment_month),
            "emi_due": float(r.emi_due),
            "emi_paid": float(r.emi_paid),
            "days_past_due": int(r.days_past_due),
            # simplify the three source statuses into paid / missed for the reviewer
            "status": "paid" if r.payment_status == "On-Time" else "missed",
            "outstanding_balance": float(r.outstanding_balance),
        })
    return json.dumps(out)


def get_bureau_record(account_id: str) -> str:
    b = data.tables()["bureau_credit"]
    lines = b[b.customer_id == data.customer_id_for(account_id)]
    if lines.empty:
        return "No bureau trade lines on file for this customer."
    cols = ["credit_type", "lender_category", "sanctioned_amount", "outstanding_amount",
            "account_status", "days_past_due", "date_opened", "date_closed"]
    return lines[cols].to_json(orient="records")


def get_case_notes(account_id: str) -> str:
    n = data.tables()["case_notes"]
    notes = n[n.account_id == account_id].sort_values("note_date")
    if notes.empty:
        return "No case notes."
    return "\n".join(f"[{r.note_date}] {r.author}: {r.text}" for r in notes.itertuples())


def get_collections_history(account_id: str) -> str:
    c = data.tables()["collections_events"]
    ev = c[c.account_id == account_id]
    return "No collections events." if ev.empty else ev.drop(columns=["account_id"]).to_json(orient="records")


def _policy_sections() -> list:
    """Split the policy into paragraphs and tidy the markdown for the model."""
    text = data.POLICY_PATH.read_text()
    paras = []
    for block in re.split(r"\n\s*\n", text):
        lines = []
        for line in block.splitlines():
            if line.startswith("#"):
                continue
            line = re.sub(r"^\s*>?\s*\d+(\.\d+)*(\([a-z]\))?\s*", "", line)   # strip list numbering
            line = line.replace("**", "")
            if line.strip():
                lines.append(line.strip())
        if lines:
            paras.append(" ".join(lines))
    return paras


def search_policy(query: str) -> str:
    words = [w for w in re.findall(r"[a-z]+", query.lower()) if len(w) > 2]
    scored = sorted(_policy_sections(), key=lambda p: -sum(p.lower().count(w) for w in words))
    return "\n\n".join(scored[:3])


TOOLS = {
    "get_account_profile": (get_account_profile, "Loan and customer details for an account.",
                            {"account_id": "The account ID, e.g. ACC200001"}),
    "get_repayment_history": (get_repayment_history, "The last 12 months of EMI payments for an account.",
                              {"account_id": "The account ID"}),
    "get_bureau_record": (get_bureau_record, "The customer's credit-bureau trade lines with other lenders.",
                          {"account_id": "The account ID"}),
    "get_case_notes": (get_case_notes, "Notes recorded on the account by the customer and by staff.",
                       {"account_id": "The account ID"}),
    "get_collections_history": (get_collections_history, "Past collections events on the account.",
                                {"account_id": "The account ID"}),
    "search_policy": (search_policy, "Search the early-warning review policy. Returns the most relevant passages.",
                      {"query": "What to look up in the policy"}),
}


def schemas() -> list:
    return [{"name": n, "description": d,
             "input_schema": {"type": "object",
                              "properties": {k: {"type": "string", "description": v} for k, v in p.items()},
                              "required": list(p)}}
            for n, (_, d, p) in TOOLS.items()]


def call(name: str, args: dict) -> str:
    fn = TOOLS[name][0]
    return fn(**args)
