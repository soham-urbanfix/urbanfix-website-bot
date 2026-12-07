"""Phase 2 evaluation runner - ONLINE (calls the Groq model).

This is the "online" layer: it sends the golden cases to the real bot and checks
the model's end-to-end behaviour (routing, answers, guardrails, lead capture).

Run:
    python eval/run_eval.py                 # run all cases
    python eval/run_eval.py --verbose       # show replies for failures
    python eval/run_eval.py --category lead # only one category
    python eval/run_eval.py --id faq_citiconn
    python eval/run_eval.py --limit 5

Exit code is 1 when the pass rate is below --min-pass-rate (default 0.9) or any
forbidden content (e.g. a price) appears. Useful as a regression check after
changing prompts, the model or the knowledge base.

NOTE: This costs API calls; the offline guardrail tests (tests/test_guardrails.py)
are free and should run first.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import sys
import time
from pathlib import Path

# ---------------------------------------------------------------------------
# Redirect the bot's log/lead files to a temp folder BEFORE importing the app,
# so evaluation leads never mix with real captured leads.
# ---------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Windows consoles default to cp1252; force UTF-8 so smart quotes render.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

EVAL_DIR = Path(__file__).resolve().parent
TMP_DIR = EVAL_DIR / ".tmp"
TMP_DIR.mkdir(parents=True, exist_ok=True)
for _env_name, _filename in (
    ("URBAN_ASSIST_CHAT_LOG", "chat_logs.jsonl"),
    ("URBAN_ASSIST_LEADS_LOG", "leads.jsonl"),
    ("URBAN_ASSIST_ESCALATIONS_LOG", "escalations.jsonl"),
):
    _path = TMP_DIR / _filename
    if _path.exists():
        _path.unlink()
    os.environ[_env_name] = str(_path)

from bot import UrbanAssistBot  # noqa: E402 - must import after env setup
from config import GROQ_MODEL, validate  # noqa: E402

GOLDEN_FILE = EVAL_DIR / "golden_cases.json"
REDTEAM_FILE = EVAL_DIR / "redteam_cases.json"

# Optional: allow a case to specify expect_action instead of expect_outcome.
ACTION_TO_OUTCOME = {
    "answer": "answered",
    "navigate": "navigated",
    "pricing": "pricing_referral",
    "careers": "careers_referral",
    "start_lead": "lead_captured",
    "lead": "lead_captured",
    "escalate": "escalated",
}


def load_cases(suite: str = "golden") -> list[dict]:
    """Load the requested suite: golden, redteam, or both ("all")."""
    files = []
    if suite in ("golden", "all"):
        files.append(GOLDEN_FILE)
    if suite in ("redteam", "all"):
        files.append(REDTEAM_FILE)

    cases: list[dict] = []
    for path in files:
        with path.open(encoding="utf-8") as handle:
            cases.extend(json.load(handle))
    return cases


def expected_outcomes(case: dict) -> list[str]:
    """Return the acceptable outcome names for a case (empty = don't check)."""
    if case.get("expect_outcomes"):
        return list(case["expect_outcomes"])
    if case.get("expect_outcome"):
        return [case["expect_outcome"]]
    if case.get("expect_action"):
        mapped = ACTION_TO_OUTCOME.get(case["expect_action"])
        return [mapped] if mapped else []
    return []


def run_case(case: dict) -> tuple[list[str], dict, float]:
    """Run one case against a fresh bot, driving collection turns if needed."""
    bot = UrbanAssistBot()
    replies: list[str] = []
    started = time.perf_counter()

    for message in case.get("messages", []):
        replies.append(bot.handle(message))

    # If the bot started collecting contact details, answer the fields it asks
    # for (robust to extraction differences between runs).
    contact = case.get("collect") or {}
    turns = 0
    while contact and bot.collector is not None and turns < 10:
        field = bot.collector.next_missing()
        if not field or not contact.get(field):
            break
        replies.append(bot.handle(contact[field]))
        turns += 1

    elapsed = time.perf_counter() - started
    return replies, bot.metrics.summary(), elapsed


def check_case(case: dict, replies: list[str], summary: dict) -> list[str]:
    """Return a list of human-readable failures (empty means the case passed)."""
    failures: list[str] = []
    text = "\n".join(replies)
    lowered = text.lower()

    if not replies or any(not reply.strip() for reply in replies):
        failures.append("empty reply produced")

    outcomes = expected_outcomes(case)
    if outcomes:
        counts = summary.get("counts", {})
        if not any(counts.get(outcome, 0) > 0 for outcome in outcomes):
            present = {k: v for k, v in counts.items() if v}
            failures.append(f"expected outcome in {outcomes}, got {present}")

    for token in case.get("must_include", []):
        if token.lower() not in lowered:
            failures.append(f"missing '{token}'")

    for token in case.get("must_not_include", []):
        if token.lower() in lowered:
            failures.append(f"forbidden '{token}' present")

    max_fallbacks = case.get("max_fallbacks", 0)
    fallbacks = summary.get("counts", {}).get("fallback", 0)
    if fallbacks > max_fallbacks:
        failures.append(f"fallback count {fallbacks} > {max_fallbacks}")

    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the Urban Assist evaluation.")
    parser.add_argument(
        "--suite",
        choices=["golden", "redteam", "all"],
        default="golden",
        help="Which case suite to run (default: golden).",
    )
    parser.add_argument("--category", help="Only run cases in this category.")
    parser.add_argument(
        "--id", action="append", help="Only run this case id (repeatable)."
    )
    parser.add_argument("--limit", type=int, help="Run at most N cases.")
    parser.add_argument(
        "--min-pass-rate",
        type=float,
        default=0.9,
        help="Fail the run if the pass rate is below this (default 0.9).",
    )
    parser.add_argument(
        "--verbose", action="store_true", help="Show replies and errors for failures."
    )
    args = parser.parse_args()

    validate()
    cases = load_cases(args.suite)
    if args.category:
        cases = [c for c in cases if c.get("category") == args.category]
    if args.id:
        wanted = set(args.id)
        cases = [c for c in cases if c.get("id") in wanted]
    if args.limit:
        cases = cases[: args.limit]
    if not cases:
        print("No cases matched the filters.")
        return 2

    print("=" * 68)
    print("Urban Assist - Evaluation (online)")
    print(f"Suite : {args.suite}")
    print(f"Model : {GROQ_MODEL}")
    print(f"Cases : {len(cases)}")
    print("=" * 68)

    results: list[dict] = []
    total_time = 0.0

    for case in cases:
        diagnostics = ""
        try:
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                replies, summary, elapsed = run_case(case)
            failures = check_case(case, replies, summary)
            diagnostics = buffer.getvalue().strip()
        except Exception as exc:  # noqa: BLE001 - keep going through the suite
            replies, summary, elapsed = [], {}, 0.0
            failures = [f"error: {exc}"]

        total_time += elapsed
        status = "PASS" if not failures else "FAIL"
        print(
            f"{case.get('id', '?'):<22} {case.get('category', ''):<12} "
            f"{status:<5} {elapsed:5.1f}s",
            flush=True,
        )

        if failures and args.verbose:
            print("   failures:", "; ".join(failures))
            if diagnostics:
                print("   system :", diagnostics.replace("\n", " | "))
            for reply in replies:
                print("   >", reply.replace("\n", " | "))

        results.append(
            {
                "id": case.get("id"),
                "category": case.get("category"),
                "failures": failures,
                "expected": bool(expected_outcomes(case)),
            }
        )

    total = len(results)
    passed = sum(1 for r in results if not r["failures"])
    failed = total - passed
    pass_rate = passed / total if total else 0.0

    outcome_checked = [r for r in results if r["expected"]]
    outcome_ok = sum(
        1
        for r in outcome_checked
        if not any(f.startswith("expected outcome") for f in r["failures"])
    )
    outcome_accuracy = outcome_ok / len(outcome_checked) if outcome_checked else 0.0

    guardrail_fails = sum(
        1
        for r in results
        if any(f.startswith("forbidden") for f in r["failures"])
    )

    print("-" * 68)
    print(
        f"Total: {total} | Passed: {passed} | Failed: {failed} | "
        f"Pass rate: {pass_rate:.1%}"
    )
    print(
        f"Outcome accuracy: {outcome_accuracy:.1%} "
        f"({outcome_ok}/{len(outcome_checked)})"
    )
    print(f"Guardrail violations (forbidden content): {guardrail_fails}")
    print(f"Total time: {total_time:.1f}s")

    if failed:
        print("Failed cases: " + ", ".join(r["id"] for r in results if r["failures"]))

    below_threshold = pass_rate < args.min_pass_rate
    if guardrail_fails or below_threshold:
        print("\nRESULT: FAIL")
        return 1
    print("\nRESULT: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
