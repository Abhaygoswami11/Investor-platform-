import hashlib
import json
import secrets
import sqlite3
from contextlib import closing
from pathlib import Path

from backend.server import ensure_freelancer_profile_columns

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "investra.db"
DATASET_PATH = ROOT / "data" / "datasets" / "dashboard.json"
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
DEMO_PASSWORD = "DemoPass123!"
PASSWORD_ITERATIONS = 310_000


def create_password_hash(password):
    salt = secrets.token_bytes(16)
    password_hash = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS
    )
    return (
        f"pbkdf2_sha256${PASSWORD_ITERATIONS}${salt.hex()}${password_hash.hex()}"
    )


def seed_dashboard_data(database_path=DB_PATH):
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    user_ids = {}

    with closing(sqlite3.connect(database_path)) as connection, connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        ensure_freelancer_profile_columns(connection)

        for user in dataset["users"]:
            connection.execute(
                """INSERT INTO users (email, password_hash, role)
                   VALUES (?, ?, ?)
                   ON CONFLICT(email) DO UPDATE SET
                     password_hash = excluded.password_hash,
                     role = excluded.role""",
                (user["email"], create_password_hash(DEMO_PASSWORD), user["role"]),
            )
            row = connection.execute(
                "SELECT id FROM users WHERE email = ?", (user["email"],)
            ).fetchone()
            user_ids[user["key"]] = row[0]

        for request in dataset["requests"]:
            sender_id = user_ids[request["sender"]]
            recipient_id = user_ids[request["recipient"]]
            connection.execute(
                """INSERT INTO connection_requests
                   (sender_id, recipient_id, title, message, status)
                   SELECT ?, ?, ?, ?, ?
                   WHERE NOT EXISTS (
                     SELECT 1 FROM connection_requests
                     WHERE sender_id = ? AND recipient_id = ? AND title = ?
                   )""",
                (
                    sender_id,
                    recipient_id,
                    request["title"],
                    request["message"],
                    request["status"],
                    sender_id,
                    recipient_id,
                    request["title"],
                ),
            )

        for meeting in dataset["meetings"]:
            organizer_id = user_ids[meeting["organizer"]]
            invitee_id = user_ids[meeting["invitee"]]
            connection.execute(
                """INSERT INTO meetings
                   (organizer_id, invitee_id, purpose, scheduled_at, status)
                   SELECT ?, ?, ?, ?, ?
                   WHERE NOT EXISTS (
                     SELECT 1 FROM meetings
                     WHERE organizer_id = ? AND invitee_id = ?
                       AND purpose = ? AND scheduled_at = ?
                   )""",
                (
                    organizer_id,
                    invitee_id,
                    meeting["purpose"],
                    meeting["scheduled_at"],
                    meeting["status"],
                    organizer_id,
                    invitee_id,
                    meeting["purpose"],
                    meeting["scheduled_at"],
                ),
            )

        for demand in dataset["investor_demands"]:
            connection.execute(
                """INSERT INTO investor_demands
                   (user_id, industries, funding_stage, min_ticket, max_ticket)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(user_id) DO UPDATE SET
                     industries = excluded.industries,
                     funding_stage = excluded.funding_stage,
                     min_ticket = excluded.min_ticket,
                     max_ticket = excluded.max_ticket,
                     updated_at = CURRENT_TIMESTAMP""",
                (
                    user_ids[demand["user"]],
                    demand["industries"],
                    demand["funding_stage"],
                    demand["min_ticket"],
                    demand["max_ticket"],
                ),
            )

        for profile in dataset["freelancer_profiles"]:
            connection.execute(
                """INSERT INTO freelancer_profiles
                   (user_id, work_status, skills, available_from, hours_per_week)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(user_id) DO UPDATE SET
                     work_status = excluded.work_status,
                     skills = excluded.skills,
                     available_from = excluded.available_from,
                     hours_per_week = excluded.hours_per_week,
                     updated_at = CURRENT_TIMESTAMP""",
                (
                    user_ids[profile["user"]],
                    profile["work_status"],
                    profile["skills"],
                    profile.get("available_from"),
                    profile.get("hours_per_week"),
                ),
            )

    return {
        "users": len(dataset["users"]),
        "requests": len(dataset["requests"]),
        "meetings": len(dataset["meetings"]),
        "investor_demands": len(dataset["investor_demands"]),
        "freelancer_profiles": len(dataset["freelancer_profiles"]),
    }


if __name__ == "__main__":
    counts = seed_dashboard_data()
    print(f"Seeded dashboard demo data in {DB_PATH}: {counts}")
    print(f"Demo password for all demo accounts: {DEMO_PASSWORD}")
