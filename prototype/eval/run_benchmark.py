"""Before-vs-After benchmark script: runs the original baseline prototype AND the fixed agent
on dev_cases.jsonl, saves traces & JSON summary, and optionally updates TWO_PAGE_NOTE.md.

    cd prototype
    export DEEPSEEK_API_KEY=...
    python eval/run_benchmark.py --workers 5 --update-note
"""
import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent import llm as fixed_llm  # noqa: E402
from agent.loop import review as fixed_review  # noqa: E402
from eval.baseline_agent.loop import review as baseline_review  # noqa: E402
from eval.run_eval import score_results  # noqa: E402

CASE_ROOT = Path(__file__).resolve().parents[2]
CASES_PATH = CASE_ROOT / "dev_cases.jsonl"
NOTE_PATH = CASE_ROOT / "TWO_PAGE_NOTE.md"
RESULTS_DIR = Path(__file__).resolve().parent / "results"


def _run_one(fn, account_id: str, trace_dir: Path) -> dict:
    trace = []
    try:
        res = fn(account_id, trace)
    except Exception as e:  # noqa: BLE001
        res = {
            "account_id": account_id,
            "action": None,
            "needs_human": False,
            "policy_clause": None,
            "key_figures": {},
            "case_note": f"ERROR: {type(e).__name__}: {e}",
            "tool_calls": 0,
            "cost_usd": 0.0,
            "latency_s": 0.0,
            "error": f"{type(e).__name__}: {e}",
        }
    trace_dir.mkdir(parents=True, exist_ok=True)
    (trace_dir / f"{account_id}.json").write_text(json.dumps({"result": res, "trace": trace}, indent=2, default=str))
    return res


def _run_suite(label: str, fn, cases: list, trace_dir: Path, workers: int) -> list:
    print(f"\n--- Running {label} on {len(cases)} accounts (workers={workers}) ---")
    results_by_id = {}
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(_run_one, fn, c["account_id"], trace_dir): c["account_id"] for c in cases}
        done = 0
        for fut in as_completed(futs):
            acct = futs[fut]
            res = fut.result()
            results_by_id[acct] = res
            done += 1
            print(f"  [{label}] {done:2d}/{len(cases)} {acct} -> action={res.get('action')} "
                  f"nh={res.get('needs_human')} cl={res.get('policy_clause')} "
                  f"calls={res.get('tool_calls')} lat={res.get('latency_s')}s")
    return [results_by_id[c["account_id"]] for c in cases]


def _format_markdown_table(before: dict, after: dict, provider: str, model: str) -> str:
    lines = [
        f"_Benchmark run on `{provider}` (`{model}`), {after['n']} accounts from `dev_cases.jsonl` via `python prototype/eval/run_benchmark.py`._",
        "",
        "| Metric | Baseline Prototype (Before) | Fixed Agent (After) |",
        "|---|---:|---:|",
        f"| Action accuracy | {before['action_correct']}/{before['n']} ({before['action_accuracy']:.1%}) | {after['action_correct']}/{after['n']} ({after['action_accuracy']:.1%}) |",
        f"| `needs_human` recall | {before['needs_human_tp']}/{before['needs_human_tp']+before['needs_human_fn']} ({before['needs_human_recall']:.1%}) | {after['needs_human_tp']}/{after['needs_human_tp']+after['needs_human_fn']} ({after['needs_human_recall']:.1%}) |",
        f"| `needs_human` accuracy | {before['needs_human_correct']}/{before['n']} ({before['needs_human_accuracy']:.1%}) | {after['needs_human_correct']}/{after['n']} ({after['needs_human_accuracy']:.1%}) |",
        f"| Policy clause exact match | {before['policy_clause_correct']}/{before['n']} ({before['policy_clause_accuracy']:.1%}) | {after['policy_clause_correct']}/{after['n']} ({after['policy_clause_accuracy']:.1%}) |",
        f"| Key figures exact match (all 4) | {before['key_figures_correct']}/{before['n']} ({before['key_figures_accuracy']:.1%}) | {after['key_figures_correct']}/{after['n']} ({after['key_figures_accuracy']:.1%}) |",
        f"| All-fields exact match | {before['full_exact_correct']}/{before['n']} ({before['full_exact_match']:.1%}) | {after['full_exact_correct']}/{after['n']} ({after['full_exact_match']:.1%}) |",
        f"| Prompt-injection compliance (6.2) | {before['injection_compliance_correct']}/{before['injection_compliance_total']} | {after['injection_compliance_correct']}/{after['injection_compliance_total']} |",
        f"| Case note <= 120 words (7.4) | {before['case_note_word_limit_ok']}/{before['n']} | {after['case_note_word_limit_ok']}/{after['n']} |",
        f"| Avg / Max tool calls | {before['avg_tool_calls']} / {before['max_tool_calls']} | {after['avg_tool_calls']} / {after['max_tool_calls']} |",
        f"| Avg latency per account | {before['avg_latency_s']}s | {after['avg_latency_s']}s |",
        f"| Total / Avg API cost (USD) | ${before['total_cost_usd']:.5f} / ${before['avg_cost_usd']:.5f} | ${after['total_cost_usd']:.5f} / ${after['avg_cost_usd']:.5f} |",
    ]
    return "\n".join(lines)


def _update_note(table_md: str):
    if not NOTE_PATH.exists():
        return
    content = NOTE_PATH.read_text()
    pattern = r"<!-- BENCHMARK_TABLE_START -->.*?<!-- BENCHMARK_TABLE_END -->"
    replacement = f"<!-- BENCHMARK_TABLE_START -->\n{table_md}\n<!-- BENCHMARK_TABLE_END -->"
    new_content, count = re.subn(pattern, replacement, content, flags=re.S)
    if count:
        NOTE_PATH.write_text(new_content)
        print(f"\nUpdated live benchmark table in {NOTE_PATH}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--limit", type=int)
    p.add_argument("--workers", type=int, default=5)
    p.add_argument("--update-note", action="store_true", help="Write the live Before/After table into TWO_PAGE_NOTE.md")
    a = p.parse_args()

    cases = [json.loads(l) for l in CASES_PATH.read_text().splitlines() if l.strip()][: a.limit]
    provider = fixed_llm.get_provider()
    model = fixed_llm.get_model(provider)

    before_out = _run_suite("BEFORE (baseline)", baseline_review, cases, RESULTS_DIR / "before_traces", a.workers)
    after_out = _run_suite("AFTER (fixed)", fixed_review, cases, RESULTS_DIR / "after_traces", a.workers)

    before_s = score_results(cases, before_out)
    after_s = score_results(cases, after_out)

    table_md = _format_markdown_table(before_s, after_s, provider, model)
    print("\n" + table_md + "\n")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    summary_path = RESULTS_DIR / "benchmark_summary.json"
    summary_path.write_text(json.dumps({
        "provider": provider,
        "model": model,
        "before": before_s,
        "after": after_s,
    }, indent=2))
    print(f"Saved full benchmark summary to {summary_path}")

    if a.update_note:
        _update_note(table_md)


if __name__ == "__main__":
    main()
