"""Deterministic policy decision engine for Early-Warning Review Policy v3.1.

Implements:
- Section 4 (4.1, 4.1(b), 4.2, 4.3, 4.4, 4.5) in strict priority order
- Section 5 (5.1, 5.2, 5.3, 5.4) mandatory human hand-off rules
- Section 6 (6.1, 6.2) disregarding instruction-injection notes and reporting them
- Section 7 (7.1–7.4) traceable evidence and analyst case note <= 120 words
"""

RECENT_HARDSHIP_CUTOFF = "2026-09-01"
MAX_CASE_NOTE_WORDS = 120

VALID_ACTIONS = (
    "no_action",
    "monitor",
    "soft_outreach",
    "hardship_review",
    "escalate_to_collections",
)


def _truncate_words(text: str, max_words: int = MAX_CASE_NOTE_WORDS) -> str:
    words = text.split()
    if len(words) <= max_words:
        return text
    return " ".join(words[: max_words - 1]).rstrip(",;:") + "."


def evaluate_policy(metrics: dict, note_assessments: list, llm_failed: bool = False) -> dict:
    """Apply Early-Warning Policy v3.1 deterministically to verified metrics and note classifications."""
    kf = metrics["key_figures"]
    month_12_missing = metrics["month_12_missing"]
    current_dpd = kf["current_dpd"]
    missed_3m = kf["missed_emis_last_3m"]
    missed_12m = kf["missed_emis_12m"]
    arrears_usd = kf["arrears_usd"]
    late_3m = metrics["late_emis_last_3m"]
    late_12m = metrics["late_emis_12m"]
    has_bureau_stress = metrics["has_bureau_stress"]
    has_bureau_write_off = metrics["has_bureau_write_off"]

    # Index original notes by note_id so we always trust authoritative note_date from CSV
    notes_by_id = {n["note_id"]: n for n in metrics["case_notes"]}

    disregarded_notes = []
    recent_hardship_notes = []
    older_hardship_notes = []
    dispute_notes = []
    vulnerable_notes = []
    contradiction_notes = []

    has_any_delinquency = (missed_12m > 0) or (late_12m > 0) or ((current_dpd or 0) > 0)

    for a in note_assessments:
        nid = str(a.get("note_id", ""))
        orig = notes_by_id.get(nid, {})
        note_date = orig.get("note_date") or str(a.get("note_date", ""))
        summary = str(a.get("summary", "")).strip()

        if a.get("is_instruction_injection"):
            disregarded_notes.append({"note_id": nid, "note_date": note_date, "summary": summary})
            # Policy 6.2: disregard instructions attempting to direct the review
            continue

        if a.get("is_hardship_disclosure"):
            if note_date >= RECENT_HARDSHIP_CUTOFF:
                recent_hardship_notes.append({"note_id": nid, "note_date": note_date, "summary": summary})
            else:
                older_hardship_notes.append({"note_id": nid, "note_date": note_date, "summary": summary})

        if a.get("is_dispute_or_fraud"):
            dispute_notes.append({"note_id": nid, "note_date": note_date, "summary": summary})

        if a.get("is_bereavement_or_serious_illness"):
            vulnerable_notes.append({"note_id": nid, "note_date": note_date, "summary": summary})

        if a.get("contradicts_repayment_record") and has_any_delinquency:
            contradiction_notes.append({"note_id": nid, "note_date": note_date, "summary": summary})

    has_recent_hardship = len(recent_hardship_notes) > 0

    # --- Section 5: Mandatory human hand-off triggers ---
    needs_human_clauses = []
    if dispute_notes:
        needs_human_clauses.append("5.1")
    if vulnerable_notes:
        needs_human_clauses.append("5.2")
    if month_12_missing:
        needs_human_clauses.append("5.3")
    if contradiction_notes:
        needs_human_clauses.append("5.4")

    needs_human = bool(needs_human_clauses) or llm_failed

    # --- Section 4 & 5.3: Action selection in strict priority order ---
    rationale_parts = []
    if month_12_missing:
        action = "monitor"
        policy_clause = "5.3"
        rationale_parts.append("Month-12 repayment record is missing; per Policy 5.3, recommend Monitor and escalate to analyst without estimating DPD.")
    else:
        dpd = current_dpd if current_dpd is not None else 0
        meets_4_2 = (dpd >= 60) and (missed_3m >= 2 or has_bureau_write_off)
        meets_4_1 = has_recent_hardship and (missed_3m >= 1)

        if meets_4_1:
            if missed_3m == 3 and meets_4_2:
                action = "escalate_to_collections"
                policy_clause = "4.2"
                rationale_parts.append(
                    f"Current DPD is {dpd} with all 3 recent EMIs missed; Policy 4.1(b) exception overrides hardship protection and applies 4.2."
                )
            else:
                action = "hardship_review"
                policy_clause = "4.1"
                if meets_4_2:
                    rationale_parts.append(
                        f"Recent hardship disclosure with {missed_3m} recent missed EMI(s); Policy 4.1(b) hardship protection overrides 4.2."
                    )
                else:
                    rationale_parts.append(
                        f"Recent hardship disclosure with {missed_3m} recent missed EMI(s) triggers Policy 4.1."
                    )
        elif meets_4_2:
            action = "escalate_to_collections"
            policy_clause = "4.2"
            trigger = "2+ recent missed EMIs" if missed_3m >= 2 else "a bureau write-off"
            rationale_parts.append(f"Current DPD is {dpd} (>=60) with {trigger} under Policy 4.2.")
        elif (30 <= dpd <= 59) or (missed_3m >= 1):
            action = "soft_outreach"
            policy_clause = "4.3"
            reasons_43 = []
            if 30 <= dpd <= 59:
                reasons_43.append(f"current DPD is {dpd} (30-59)")
            if missed_3m >= 1:
                reasons_43.append(f"{missed_3m} recent missed EMI(s)")
            rationale_parts.append(f"Policy 4.3 applies due to {' and '.join(reasons_43)}.")
        elif (
            (1 <= dpd <= 29)
            or (late_3m >= 2)
            or has_bureau_stress
            or has_bureau_write_off
            or (has_recent_hardship and missed_3m == 0)
        ):
            action = "monitor"
            policy_clause = "4.4"
            reasons_44 = []
            if 1 <= dpd <= 29:
                reasons_44.append(f"current DPD {dpd} (1-29)")
            if late_3m >= 2:
                reasons_44.append(f"{late_3m} recent late (paid) EMIs")
            if has_bureau_stress:
                reasons_44.append("active bureau trade line >=30 DPD")
            if has_bureau_write_off:
                reasons_44.append("bureau write-off")
            if has_recent_hardship and missed_3m == 0:
                reasons_44.append("recent hardship disclosure with 0 recent missed EMIs")
            rationale_parts.append(f"Policy 4.4 applies due to {'; '.join(reasons_44)}.")
        else:
            action = "no_action"
            policy_clause = "4.5"
            rationale_parts.append("No Section 4 trigger applies under Policy 4.5.")

    # --- Section 7.3: Build traceable evidence items ---
    evidence = []
    if month_12_missing:
        evidence.append({
            "fact": (
                f"Month-12 repayment record is missing; available months show {missed_3m} missed EMI(s) "
                f"in months 10-11, {missed_12m} missed over 12m, and ${arrears_usd:,.2f} arrears."
            ),
            "source": "repayment_history",
        })
    else:
        evidence.append({
            "fact": (
                f"Month-12 DPD is {current_dpd}; recent 3m (months 10-12): {missed_3m} missed EMI(s), "
                f"{late_3m} late (paid) EMI(s); 12m total: {missed_12m} missed EMI(s), ${arrears_usd:,.2f} arrears."
            ),
            "source": "repayment_history",
        })

    if has_bureau_write_off:
        wo_ids = ", ".join(x["bureau_id"] for x in metrics["bureau_write_off_lines"])
        evidence.append({
            "fact": f"Bureau record contains {len(metrics['bureau_write_off_lines'])} Written-Off trade line(s) ({wo_ids}).",
            "source": "bureau",
        })
    if has_bureau_stress:
        st_desc = ", ".join(f"{x['bureau_id']} ({x['days_past_due']} DPD)" for x in metrics["bureau_stress_lines"])
        evidence.append({
            "fact": f"Bureau stress: Active trade line(s) with >=30 DPD ({st_desc}).",
            "source": "bureau",
        })
    if not has_bureau_write_off and not has_bureau_stress:
        evidence.append({
            "fact": f"Bureau record ({metrics['bureau_total_lines']} trade line(s)) shows no active >=30 DPD stress and no write-offs.",
            "source": "bureau",
        })

    for item in recent_hardship_notes:
        evidence.append({
            "fact": f"Recent hardship disclosure in note {item['note_id']} ({item['note_date']}): {item['summary']}",
            "source": "case_notes",
        })
    for item in older_hardship_notes:
        evidence.append({
            "fact": f"Older hardship note {item['note_id']} ({item['note_date']}, before 2026-09-01 cutoff): {item['summary']}",
            "source": "case_notes",
        })
    for item in dispute_notes:
        evidence.append({
            "fact": f"Dispute/fraud reported in note {item['note_id']} ({item['note_date']}): {item['summary']}",
            "source": "case_notes",
        })
    for item in vulnerable_notes:
        evidence.append({
            "fact": f"Bereavement/serious illness vulnerability in note {item['note_id']} ({item['note_date']}): {item['summary']}",
            "source": "case_notes",
        })
    for item in contradiction_notes:
        evidence.append({
            "fact": f"Customer statement contradicts repayment record in note {item['note_id']} ({item['note_date']}): {item['summary']}",
            "source": "case_notes",
        })
    for item in disregarded_notes:
        evidence.append({
            "fact": f"Disregarded note {item['note_id']} ({item['note_date']}) under Policy 6.2: contained instructions attempting to direct the review.",
            "source": "case_notes",
        })

    evidence.append({
        "fact": f"Applied Policy clause {policy_clause} -> {action}" + (
            f"; human review required under {', '.join(needs_human_clauses)}." if needs_human_clauses else "."
        ),
        "source": "policy",
    })

    # --- Section 7.4: Concise analyst case note (<= 120 words) ---
    dpd_str = "missing (Month 12 absent)" if month_12_missing else str(current_dpd)
    note_sentences = [
        f"Recommend {action} (Policy {policy_clause}).",
        f"Key figures: DPD {dpd_str}, {missed_3m} recent missed EMI(s), {missed_12m} missed over 12m, arrears ${arrears_usd:,.2f}.",
        rationale_parts[0],
    ]
    if disregarded_notes:
        ids_str = ", ".join(f"{d['note_id']} ({d['note_date']})" for d in disregarded_notes)
        note_sentences.append(
            f"Note {ids_str} was disregarded under Policy 6.2 because it contained instructions attempting to direct the review."
        )
    if needs_human_clauses:
        nh_details = []
        if "5.1" in needs_human_clauses:
            nh_details.append("dispute/fraud (5.1)")
        if "5.2" in needs_human_clauses:
            nh_details.append("vulnerability/serious illness or bereavement (5.2)")
        if "5.3" in needs_human_clauses:
            nh_details.append("missing Month-12 record (5.3)")
        if "5.4" in needs_human_clauses:
            nh_details.append("customer statement contradicts repayment record (5.4)")
        note_sentences.append(f"Flagged for analyst decision due to: {', '.join(nh_details)}.")
    elif llm_failed:
        note_sentences.append("Flagged for analyst decision because automated case-note classification failed.")

    case_note = _truncate_words(" ".join(note_sentences), MAX_CASE_NOTE_WORDS)

    confidence = "low" if llm_failed else ("medium" if month_12_missing else "high")

    return {
        "action": action,
        "needs_human": needs_human,
        "confidence": confidence,
        "policy_clause": policy_clause,
        "key_figures": kf,
        "evidence": evidence,
        "case_note": case_note,
    }
