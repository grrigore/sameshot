"""Offline evaluation of the prompt rules.

The prompts in cases.json are hand-written to imitate what the rewriter produces,
including the ways it has actually gone wrong. Each variant declares the rule it is
meant to trip, so the run measures the checker itself: does it catch the planted
failures, and does it leave the clean prompts alone?

    python3 eval/run.py            # summary
    python3 eval/run.py --verbose  # every case
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sameshot.promptcheck import check  # noqa: E402

ROOT = Path(__file__).resolve().parent


def matches(expected: str, problems: list) -> bool:
    return any(expected.lower() in problem.lower() for problem in problems)


def main() -> int:
    verbose = "--verbose" in sys.argv
    data = json.loads((ROOT / "cases.json").read_text(encoding="utf-8"))
    caught = missed = false_alarm = clean = 0
    rows = []

    for scenario in data["scenarios"]:
        for variant in scenario["variants"]:
            problems = check(
                variant["prompt"], variant.get("negative", ""), scenario["base"],
                variant["change"], duration=scenario["duration"],
            )
            expected = variant.get("expect", [])
            hits = [e for e in expected if matches(e, problems)]
            misses = [e for e in expected if not matches(e, problems)]
            extra = len(problems) - len(hits)

            caught += len(hits)
            missed += len(misses)
            if not expected:
                if problems:
                    false_alarm += 1
                else:
                    clean += 1
            rows.append((scenario["id"], variant["change"], expected, problems, misses, extra))

    print("{0:16} {1:26} {2}".format("scenario", "edit", "verdict"))
    print("-" * 92)
    for scenario_id, change, expected, problems, misses, extra in rows:
        if misses:
            verdict = "MISSED: " + "; ".join(misses)
        elif not expected and problems:
            verdict = "FALSE ALARM: " + "; ".join(problems)
        elif expected:
            verdict = "caught: " + "; ".join(expected)
        else:
            verdict = "clean"
        print("{0:16} {1:26} {2}".format(scenario_id[:16], change[:26], verdict[:110]))
        if verbose and problems:
            for problem in problems:
                print(" " * 44 + "· " + problem)

    total_planted = caught + missed
    print("-" * 92)
    print("planted failures caught : {0}/{1}".format(caught, total_planted))
    print("clean prompts passed    : {0}/{1}".format(clean, clean + false_alarm))
    return 1 if missed or false_alarm else 0


if __name__ == "__main__":
    sys.exit(main())
