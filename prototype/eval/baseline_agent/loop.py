"""The review loop: the model calls tools until it is ready to answer."""
import json
import re
import time

from . import data, llm, tools
from .prompts import FORCE_FINAL, SYSTEM

MAX_STEPS = 30


def _parse(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return {"action": "monitor", "confidence": "low", "case_note": "Could not parse the model's answer.",
                "evidence": [], "key_figures": {}, "policy_clause": None}
    return json.loads(m.group(0))


def review(account_id: str, trace: list = None) -> dict:
    if not data.account_exists(account_id):
        raise ValueError(f"Unknown account {account_id}")
    start, cost_in, cost_out, n_calls = time.time(), 0, 0, 0
    conv = llm.Conversation(SYSTEM, tools.schemas())
    conv.user(f"Review account {account_id}.")
    trace = trace if trace is not None else []

    for step in range(MAX_STEPS + 1):
        turn = conv.send(allow_tools=step < MAX_STEPS)
        cost_in += turn.input_tokens
        cost_out += turn.output_tokens
        trace.append({"step": step, "text": turn.text, "tool_calls": [(n, a) for _, n, a in turn.tool_calls]})
        if not turn.tool_calls:
            break
        results = []
        for call_id, name, args in turn.tool_calls:
            n_calls += 1
            try:
                out = tools.call(name, args)
            except tools.DataNotReady as e:
                out = f"ERROR: {e}. Try again."
            except Exception as e:  # noqa: BLE001
                out = f"ERROR: {type(e).__name__}: {e}"
            trace.append({"tool": name, "args": args, "result": out[:2000]})
            results.append((call_id, out))
        conv.tool_results(results, extra_text=FORCE_FINAL if step + 1 == MAX_STEPS else "")

    out = _parse(turn.text)
    p_in, p_out = llm.price()
    out.update({
        "account_id": account_id,
        # only hand off when the model could not reach any view at all
        "needs_human": out.get("confidence") in ("none", "very low"),
        "tool_calls": n_calls,
        "cost_usd": round((cost_in * p_in + cost_out * p_out) / 1e6, 5),
        "latency_s": round(time.time() - start, 2),
    })
    return out
