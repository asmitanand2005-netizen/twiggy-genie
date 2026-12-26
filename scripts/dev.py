"""Run everything locally with one command: uv run python -m scripts.dev"""

import subprocess
import sys

STEPS = [
    ["docker", "compose", "up", "-d", "--wait"],
    [sys.executable, "-m", "alembic", "upgrade", "head"],
    [sys.executable, "-m", "app.seed"],
    ["npm", "--prefix", "web", "ci"],
    ["npm", "--prefix", "web", "run", "build"],
    [sys.executable, "-m", "uvicorn", "app.main:app", "--reload", "--port", "8000"],
]

if __name__ == "__main__":
    for step in STEPS:
        subprocess.run(step, check=True, shell=step[0] == "npm" and sys.platform == "win32")
