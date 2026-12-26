"""Load the dataset. Safe to run again: existing rows are updated, never duplicated.

Run with: uv run python -m app.seed
"""

import asyncio
import json
from pathlib import Path

from sqlalchemy.dialects.postgresql import insert

from app.db import engine, transaction
from app.models import Base, Dish, Restaurant

DATA = Path(__file__).parent.parent / "data"


async def load(model: type[Base], filename: str) -> int:
    rows = json.loads((DATA / filename).read_text(encoding="utf-8"))
    statement = insert(model)
    updates = {name: statement.excluded[name] for name in rows[0] if name != "id"}
    statement = statement.on_conflict_do_update(index_elements=["id"], set_=updates)
    async with transaction() as db:
        await db.execute(statement, rows)
    return len(rows)


async def main() -> None:
    restaurants = await load(Restaurant, "restaurants.json")
    dishes = await load(Dish, "dishes.json")
    print(f"Seeded {restaurants} restaurants and {dishes} dishes")
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
