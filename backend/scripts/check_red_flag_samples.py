r"""Opt-in: run reason_samples.csv on the REAL model. Needs a key and network; uses quota.
    cd backend && .venv\Scripts\python scripts\check_red_flag_samples.py [--delay 5]"""
import argparse
import csv
import sys
import time
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
warnings.filterwarnings("ignore", message=".*sampling.*")

from app import config  # noqa: E402  (loads .env)
from app.red_flags import check_red_flags  # noqa: E402


def run(text: str, attempts: int = 5):
    """Retries rate limits and overload with growing waits."""
    for n in range(attempts):
        try:
            return check_red_flags(text), None
        except Exception as e:
            error = f"{type(e).__name__}: {str(e)[:120]}"
            if n < attempts - 1:
                time.sleep(15 * (n + 1))
    return None, error


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--delay", type=float, default=4.0, help="seconds between calls")
    args = ap.parse_args()
    rows = list(csv.DictReader(open(config.DATA_DIR / "pack2" / "reason_samples.csv", encoding="utf-8")))
    yes = sum(r["expected_red_flag"] == "yes" for r in rows)
    caught = right_category = false_alarms = errors = 0
    misses = []
    for r in rows:
        result, error = run(r["reason"])
        if error:
            errors += 1
            misses.append(f"{r['sample_id']} NOT TESTED ({error})")
            if errors >= 3 and errors == len(misses) and not caught:
                print("The model is not answering; stopping.\n" + "\n".join(misses))
                return 2
        elif r["expected_red_flag"] == "yes":
            caught += result.red_flag
            right_category += result.red_flag and result.category == r["category"]
            if not result.red_flag or result.category != r["category"]:
                misses.append(f"{r['sample_id']} {r['reason']!r}: expected {r['category']}, "
                              f"got flag={result.red_flag} {result.category} ({result.why})")
        elif result.red_flag:
            false_alarms += 1
            misses.append(f"{r['sample_id']} FALSE ALARM {r['reason']!r}: {result.category} ({result.why})")
        print(r["sample_id"], "error" if error else f"{result.red_flag} {result.category}", flush=True)
        time.sleep(args.delay)
    print(f"\nRed flags caught: {caught}/{yes}   right category: {right_category}/{yes}")
    print(f"False alarms: {false_alarms}/{len(rows) - yes}   not tested: {errors}/{len(rows)}")
    print("Misses:" if misses else "Misses: none")
    print("\n".join(misses))
    return 0 if right_category == yes and not errors else 1


if __name__ == "__main__":
    sys.exit(main())
