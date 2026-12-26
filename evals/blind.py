"""Run the blind tasks through Genie: uv run python -m evals.blind URL NAME [ids]

A separate AI agent wrote evals/blind_tasks.json from the competition brief and the dataset only.
The expected results are sentences, so a person reads the printed chats and judges them.
"""

import json
import sys
import time

import httpx

from evals.run import RESULTS, OutOfQuota, _say, load

TASKS = "evals/blind_tasks.json"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    url, name, *ids = sys.argv[1:]
    path = RESULTS / f"{name}.jsonl"
    finished = {record["id"] for record in load(path)} if path.exists() else set()
    with open(TASKS, encoding="utf-8") as file:
        tasks = json.load(file)
    for task in tasks:
        if task["id"] in finished or (ids and str(task["id"]) not in ids):
            continue
        record = run_task(url, task)
        with path.open("a", encoding="utf-8", newline="\n") as file:
            file.write(json.dumps(record, ensure_ascii=False) + "\n")
        show(task, record)


def run_task(url: str, task: dict) -> dict:
    with httpx.Client(base_url=url, timeout=180) as http:
        token = http.post("/api/eval/token", json=task["profile"]).raise_for_status().json()
        http.headers["Authorization"] = f"Bearer {token['token']}"
        conversation, turns = None, []
        for message in task["turns"]:
            for _ in range(4):
                try:
                    turn, conversation = _say(http, conversation, message)
                    break
                except OutOfQuota:
                    time.sleep(45)
            else:
                sys.exit(f"The model is out of quota at task {task['id']}. Run again later.")
            turns.append(turn)
            time.sleep(5)
        return {"id": task["id"], "turns": turns, "orders": http.get("/api/orders").json()}


def show(task: dict, record: dict) -> None:
    print(f"\n# {task['id']} {task['title']} {task['profile']}\nEXPECT: {task['expect']}")
    for turn in record["turns"]:
        print(f"USER: {turn['user']} ({turn['seconds']}s)")
        for step in turn["trace"]:
            arguments = json.dumps(step["arguments"], ensure_ascii=False)
            print(f"   {step['name']} {arguments} -> {step['summary']}")
        print(f"GENIE: {turn['reply']}")
        cart = [(i["dish_id"], i["quantity"]) for i in turn["cart"]["items"]]
        print(f"   cart {cart}, orders {turn['order_count']}", flush=True)
    orders = [(o["total"], o["status"], o["address"]) for o in record["orders"]]
    print(f"ORDERS: {orders}", flush=True)


if __name__ == "__main__":
    main()
