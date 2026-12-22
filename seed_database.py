import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "investra.db"
DATASET_DIR = ROOT / "data" / "datasets"
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"

opportunities = []
for category in ("startups", "freelancers", "investors"):
    dataset_path = DATASET_DIR / f"{category}.json"
    records = json.loads(dataset_path.read_text(encoding="utf-8"))
    opportunities.extend({**item, "category": category} for item in records)

with sqlite3.connect(DB_PATH) as connection:
    connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))

    connection.execute("DELETE FROM opportunities")
    connection.executemany(
        """INSERT INTO opportunities
           (title, category, industry, description, meta, location)
           VALUES (?, ?, ?, ?, ?, ?)""",
        [
            (
                item["title"],
                item["category"],
                item["industry"],
                item["description"],
                item["meta"],
                item["location"],
            )
            for item in opportunities
        ],
    )

print(f"Created and seeded SQLite database: {DB_PATH}")
