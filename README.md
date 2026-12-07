# Account Review Agent — Production-Hardened Implementation

Production-ready upgrade of the retail lending Early-Warning Account Review Agent implementing **Early-Warning Review Policy v3.1**.

## Architecture Summary

The agent uses a **hybrid neuro-symbolic architecture**:
1. **Deterministic Data & Metrics Engine (`prototype/agent/metrics.py`, `tools.py`)**: Preserves `On-Time` / `Late` / `Missed` repayment statuses (Policy 3.1), handles missing Month-12 records gracefully without raising retryable errors (Policy 5.3), handles `NaN` bureau DPD values safely, and computes exact `current_dpd`, `missed_emis_last_3m`, `missed_emis_12m`, `late_emis_last_3m`, and `arrears_usd` in Python.
2. **Guarded LLM Case-Note Classifier (`prototype/agent/prompts.py`, `loop.py`, `llm.py`)**: Invoked **only** when an account has unstructured `case_notes` (8.70% of the portfolio; 91.30% of accounts require zero LLM calls). Wraps untrusted notes in `<untrusted_case_notes>` delimiters, enforces Policy 6.1/6.2 prompt-injection resistance, runs at `temperature=0` with bounded retries and fail-closed error handling, and supports **DeepSeek**, **OpenAI**, and **Anthropic**.
3. **Deterministic Policy Decision Engine (`prototype/agent/policy_engine.py`)**: Enforces strict clause precedence (`5.3` -> `4.1` / `4.1(b)` -> `4.2` -> `4.3` -> `4.4` -> `4.5`), date cutoffs (`>= 2026-09-01` for recent hardship, Policy 3.7), all four mandatory human hand-off rules (`5.1`–`5.4`), traceable `evidence` (Policy 7.3), Policy 6.2 disregarded-note reporting, and the 120-word `case_note` cap (Policy 7.4).

## Quick Start

```bash
cd prototype
pip install -r requirements.txt
```

Set your API key (never commit keys to git):

```bash
# DeepSeek (auto-detected when DEEPSEEK_API_KEY is set)
export DEEPSEEK_API_KEY="your-key-here"
# Optional explicit overrides:
# export LLM_PROVIDER=deepseek
# export LLM_MODEL=deepseek-chat

# Or Anthropic:
# export LLM_PROVIDER=anthropic
# export ANTHROPIC_API_KEY="your-key-here"

# Or OpenAI:
# export LLM_PROVIDER=openai
# export OPENAI_API_KEY="your-key-here"
```

## Commands (Unchanged CLI & Output Schema)

```bash
# Review a single account (optionally save full audit trace)
python -m agent review --account ACC209437 --trace trace.json

# Batch review from a file of account IDs
python -m agent batch --file ids.txt --out results.jsonl

# Run full-scorecard evaluation on dev_cases.jsonl
python eval/run_eval.py --limit 10
python eval/run_eval.py
```

## Reproducible Verification & Before/After Benchmark

```bash
cd prototype

# 1. Offline unit & mocked end-to-end tests (27 tests, zero API cost, ~1s)
python -m unittest discover -s tests -v

# 2. Portfolio-wide data & risk audit across all 14,685 accounts (offline)
python eval/audit_portfolio.py

# 3. Full Before (original baseline prototype) vs After (fixed agent) benchmark on all 40 dev_cases
#    Saves traces to eval/results/ and auto-populates the live table in ../TWO_PAGE_NOTE.md
python eval/run_benchmark.py --workers 5 --update-note
```

## Reproducing the Demo Walkthrough Cases

After running `python eval/run_benchmark.py --workers 5 --update-note` (which writes baseline traces to `eval/results/before_traces/`), you can inspect the baseline failures and compare them directly against the fixed agent:

```bash
cd prototype

# Inspect baseline (before) failures
python -c "import json; d=json.load(open('eval/results/before_traces/ACC208244.json')); print(json.dumps(d['result'], indent=2)); print('Total trace entries:', len(d['trace']))"
python -c "import json; d=json.load(open('eval/results/before_traces/ACC206373.json')); print(json.dumps(d['result'], indent=2)); print('\n=== CASE NOTE ==='); [print(t['result']) for t in d['trace'] if t.get('tool')=='get_case_notes']"

# Re-run the fixed agent on the same accounts
python -m agent review --account ACC208244
python -m agent review --account ACC206373
