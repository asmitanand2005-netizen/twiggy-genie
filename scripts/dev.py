"""Run everything locally with one command: uv run python -m scripts.dev"""

import os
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

# A GEMINI_* variable set on this computer for another project would win over .env, so that
# project's key and quota would be used. Here, only .env counts.
ENV = {name: value for name, value in os.environ.items() if not name.startswith("GEMINI_")}

if __name__ == "__main__":
    for step in STEPS:
        subprocess.run(
            step, check=True, env=ENV, shell=step[0] == "npm" and sys.platform == "win32"
        )
