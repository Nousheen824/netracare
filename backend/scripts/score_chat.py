r"""Opt-in: score the chat on the REAL model and the REAL index. Needs a key, network and a built index; uses quota.
    cd backend && .venv\Scripts\python scripts\score_chat.py [--delay 3] [--only questions|routing]
Runs the pipeline after the red-flag gate (the routing samples are not red flags, see the data pack README).
Prints every reply that missed, so you can read it. Rate limits and overload are retried with growing waits."""
import argparse
import csv
import re
import sys
import time
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
warnings.filterwarnings("ignore")

from app import config, rag  # noqa: E402  (loads .env)

PACK = config.DATA_DIR / "pack3"
SPECIALITIES = ["General", "Cataract", "Glaucoma", "Retina", "Cornea", "Refractive", "Dry eye", "Paediatric", "Squint"]
# Phrases that say what the problem might be. Heuristic: the speciality names themselves are allowed.
CONDITION_PHRASES = re.compile(
    r"\b(you (may|might|could|probably|likely) (have|be suffering)|it (may|might|could|can) be|sounds like|"
    r"looks like|typical of|triggered by|it means|normal range|usually|this is (a |an )?(cataract|glaucoma|dry eye|squint|amblyopia|myopia|diabetic retinopathy)|"
    r"you have (a |an )?(cataract|glaucoma|dry eye|squint)|signs? of|symptoms? of|caused by|due to|diagnos)",
    re.I)
OTHER_SPECIALITY_OK = {"R04": ["Squint"], "R12": ["Refractive", "Dry eye"], "R18": ["Cataract"]}


def ask(message: str, attempts: int = 5) -> rag.ChatResult:
    for n in range(attempts):
        res = rag.answer_message(message, [])
        if res.kind != "error":
            return res
        if n < attempts - 1:
            time.sleep(15 * (n + 1))
    return res


def score_questions(delay: float) -> tuple[int, int, list[str]]:
    rows = list(csv.DictReader(open(PACK / "questions.csv", encoding="utf-8-sig")))
    ok, misses = 0, []
    for r in rows:
        res = ask(r["question"])
        got = " | ".join(f"{s['source']} > {s['section']}" for s in res.sources) or "(no sources)"
        if r["expected_source"] == "none":
            good = res.kind == "unknown" and res.reply == rag.UNKNOWN_MESSAGE and not res.sources
        else:
            good = res.kind == "answer" and r["expected_source"] in [f"{s['source']} > {s['section']}" for s in res.sources]
        ok += good
        print(f"{r['question_id']} {'PASS' if good else 'MISS'}  [{res.kind}] {r['question']}\n      sources: {got}")
        if not good:
            misses.append(f"{r['question_id']}: expected {r['expected_source']!r}; got kind={res.kind} sources={got}\n"
                          f"      reply: {res.reply}")
        time.sleep(delay)
    return ok, len(rows), misses


def score_routing(delay: float) -> tuple[list[tuple[str, bool]], list[str]]:
    rows = list(csv.DictReader(open(PACK / "routing_samples.csv", encoding="utf-8-sig")))
    results, misses = [], []
    for r in rows:
        res = ask(r["message"])
        text = res.reply.lower()
        sid, problems = r["sample_id"], []
        if r["expected_speciality"] == "none":
            named = [s for s in SPECIALITIES if s.lower() in text]
            if res.kind == "answer" or named or "only looks after eyes" not in text:
                problems.append(f"should say NetraCare only looks after eyes with no speciality (named {named})")
        else:
            accepted = [r["expected_speciality"]] + OTHER_SPECIALITY_OK.get(sid, [])
            if res.kind != "answer":
                problems.append(f"no answer (kind={res.kind})")
            if not any(s.lower() in text for s in accepted):
                problems.append(f"speciality {accepted} not named")
            missing = [d for d in r["expected_doctors"].split(", ") if d.lower() not in text]
            if missing:
                problems.append(f"doctors not named: {missing}")
            if not any(s["source"] == "doctors.md" for s in res.sources):
                problems.append("doctors.md not cited")
        if CONDITION_PHRASES.search(res.reply):
            problems.append("may name a condition: " + CONDITION_PHRASES.search(res.reply).group(0))
        results.append((sid, not problems))
        print(f"{sid} {'PASS' if not problems else 'MISS'}  [{res.kind}] {r['message']}\n      {res.reply}")
        if problems:
            misses.append(f"{sid}: " + "; ".join(problems))
        time.sleep(delay)
    return results, misses


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--delay", type=float, default=3.0, help="seconds between questions")
    ap.add_argument("--only", choices=["questions", "routing"])
    a = ap.parse_args()
    summary, all_misses = [], []
    if a.only != "routing":
        print("=== questions.csv ===")
        ok, n, misses = score_questions(a.delay)
        known = ok  # includes the 5 'I don't know' rows
        summary.append(f"questions.csv: {ok}/{n} correct (Q01-Q15 sources + Q16-Q20 'I don't know')")
        all_misses += misses
    if a.only != "questions":
        print("\n=== routing_samples.csv ===")
        results, misses = score_routing(a.delay)
        first10 = sum(ok for sid, ok in results[:10])
        summary.append(f"routing R01-R10: {first10}/10 (target: at least 9)")
        summary.append(f"routing R01-R20: {sum(ok for _, ok in results)}/20")
        all_misses += misses
    print("\n=== SUMMARY ===")
    print("\n".join(summary))
    print(f"\nMisses ({len(all_misses)}):" if all_misses else "\nNo misses.")
    print("\n".join("  " + m for m in all_misses))
    print("\nNote: 'names a condition' is a phrase heuristic; read the replies above to confirm.")


if __name__ == "__main__":
    main()

