"""Writes the results table from the saved runs: uv run python -m evals.table"""

import json

from evals import grade, run

INTRO = """# Eval results

The first 25 sample intents, sent to the live site as new users. Scores come from orders, carts and
the tool log. All runs are scored by the same, final version of the grader. It was corrected after
reading the chats: stricter on wording and substitutes, looser where a refusal needs no search.
Run 1 also stopped several times because Genie said it was busy, which the score does not show.
The fixes were made from these same intents, so expect a lower score on new ones.
Written by `uv run python -m evals.table`; do not edit.

"""


def main() -> None:
    intents = json.loads((grade.DATA / "intents.json").read_text(encoding="utf-8"))
    paths = sorted(run.RESULTS.glob("run-*.jsonl"))
    runs = {path.stem: run.load(path) for path in paths}
    scores = {name: run.summary(intents, done) for name, done in runs.items()}
    rows = [["", *runs], ["---"] * (len(runs) + 1)]
    for key in next(iter(scores.values())):
        values = [score[key] for score in scores.values()]
        rows.append([key.replace("_", " "), *(_show(value) for value in values)])
    text = INTRO + "\n".join(f"| {' | '.join(row)} |" for row in rows) + "\n\n## Failures\n"
    for name, done in runs.items():
        text += f"\n**{name}**\n\n"
        for intent in intents:
            if intent["id"] not in done:
                continue
            record = done[intent["id"]]
            found = grade.violations(intent, record) + grade.failures(intent, record)
            if found:
                text += f'- {intent["id"]}, "{intent["text"]}": {"; ".join(found)}\n'
    (run.RESULTS / "README.md").write_text(text, encoding="utf-8", newline="\n")
    print(text)


def _show(value: object) -> str:
    return ", ".join(value) if isinstance(value, list) else str(value)


if __name__ == "__main__":
    main()
