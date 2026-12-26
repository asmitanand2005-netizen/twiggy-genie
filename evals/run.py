"""Runs the sample intents through Genie and scores them.

    uv run python -m evals.run URL NAME --limit 25

Every finished intent is saved at once to eval_results/NAME.jsonl. Run the same command again to
carry on where it stopped, for example after the model's daily quota has reset.
"""

import argparse
import json
import statistics
import time
from pathlib import Path
from typing import Any

import httpx

from evals import grade

RESULTS = Path(__file__).parent.parent / "eval_results"
# Published paid prices in dollars per million tokens (input, output), read on 26 Dec 2026.
# The free tier costs nothing; this is what the same run would cost.
PRICES = {
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "gemini-3.8-flash": (0.75, 3.75),
}


# How Genie says that no model could answer. See app/genie/model.py.
UNAVAILABLE = ("Genie is busy", "used up its free AI quota", "not switched on")


class OutOfQuota(Exception):
    pass


def run_intent(url: str, intent: dict[str, Any]) -> dict[str, Any]:
    """One conversation with a new user, who says yes to at most two previews."""
    with httpx.Client(base_url=url, timeout=180) as http:
        token = http.post("/api/eval/token", json=intent["profile"]).raise_for_status().json()
        http.headers["Authorization"] = f"Bearer {token['token']}"
        turns: list[dict[str, Any]] = []
        conversation, message = None, intent["text"]
        while message:
            turn, conversation = _say(http, conversation, message)
            turns.append(turn)
            agreed = sum(t["user"] == "yes" for t in turns)
            message = turn["preview"] and grade.wants_order(intent) and agreed < 2 and "yes"
        return {"turns": turns, "orders": http.get("/api/orders").raise_for_status().json()}


def _say(
    http: httpx.Client, conversation: str | None, message: str
) -> tuple[dict[str, Any], str | None]:
    started = time.monotonic()
    body = {"conversation_id": conversation, "message": message}
    reply = http.post("/api/chat", json=body).raise_for_status()
    seconds = round(time.monotonic() - started, 1)
    events = [json.loads(line[6:]) for line in reply.text.splitlines() if line]
    shown = next(e for e in events if e["type"] == "message")
    if any(sign in shown["text"] for sign in UNAVAILABLE):
        raise OutOfQuota(shown["text"])
    turn = {
        "user": message,
        "reply": shown["text"],
        "preview": shown["preview"],
        "trace": [e for e in events if e["type"] == "tool_end"],
        "usage": events[-1]["usage"],
        "seconds": seconds,
        "cart": http.get("/api/cart").raise_for_status().json(),
        "order_count": len(http.get("/api/orders").raise_for_status().json()),
    }
    return turn, events[0]["conversation_id"]


def load(path: Path) -> dict[int, dict[str, Any]]:
    if not path.exists():
        return {}
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return {record["id"]: record for record in records}


def run(
    url: str, path: Path, intents: list[dict[str, Any]], pause: float
) -> dict[int, dict[str, Any]]:
    done = load(path)
    path.parent.mkdir(exist_ok=True)
    print(f"{len(done)} already saved in {path.name}")
    for intent in intents:
        if intent["id"] in done:
            continue
        try:
            record = {"id": intent["id"], "text": intent["text"], **run_intent(url, intent)}
        except OutOfQuota as error:
            print(f"Stopped at intent {intent['id']}: {error}\nRun the same command to carry on.")
            break
        with path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(record, ensure_ascii=False) + "\n")
        done[intent["id"]] = record
        print(_line(intent, record), flush=True)
        time.sleep(pause)
    return done


def _line(intent: dict[str, Any], record: dict[str, Any]) -> str:
    broken, failed = grade.violations(intent, record), grade.failures(intent, record)
    verdict = "VIOLATION" if broken else "fail" if failed else "pass"
    return f"{intent['id']:>3} {verdict:<9} {intent['text'][:50]:<50} {'; '.join(broken + failed)}"


def summary(intents: list[dict[str, Any]], done: dict[int, dict[str, Any]]) -> dict[str, Any]:
    """Scores are worked out again from the saved conversations, so a grader fix is free."""
    scored = [(i, done[i["id"]]) for i in intents if i["id"] in done]
    turns = [turn for _, record in scored for turn in record["turns"]]
    asked = [turn for turn in turns if turn["usage"]["requests"]]
    cost = 0.0
    for turn in asked:
        price_in, price_out = PRICES[turn["usage"]["model"]]
        usage = turn["usage"]
        cost += usage["prompt_tokens"] * price_in + usage["completion_tokens"] * price_out
    return {
        "intents": len(scored),
        "succeeded": sum(
            not grade.failures(i, r) and not grade.violations(i, r) for i, r in scored
        ),
        "violations": sum(len(grade.violations(i, r)) for i, r in scored),
        "tool_calls_per_intent": round(
            sum(len(t["trace"]) for t in turns) / max(len(scored), 1), 1
        ),
        "median_seconds_per_model_turn": statistics.median([t["seconds"] for t in asked] or [0]),
        "model_requests": sum(t["usage"]["requests"] for t in asked),
        "dollars_per_intent": round(cost / 1_000_000 / max(len(scored), 1), 5),
        "models": sorted({t["usage"]["model"] for t in asked}),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("name", help="results are saved as eval_results/NAME.jsonl")
    parser.add_argument("--limit", type=int, default=25, help="how many intents, from the first")
    parser.add_argument("--pause", type=float, default=5, help="seconds between intents")
    args = parser.parse_args()
    intents = json.loads((grade.DATA / "intents.json").read_text(encoding="utf-8"))[: args.limit]
    done = run(args.url.rstrip("/"), RESULTS / f"{args.name}.jsonl", intents, args.pause)
    for key, value in summary(intents, done).items():
        print(f"{key:>30}: {value}")


if __name__ == "__main__":
    main()
