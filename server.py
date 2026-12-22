import hashlib
import hmac
import ipaddress
import json
import math
import os
import re
import secrets
import socket
import sqlite3
import time
from contextlib import closing
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "investra.db"
PASSWORD_ITERATIONS = 310_000
SESSION_SECONDS = 12 * 60 * 60
VALID_ROLES = {"investor", "startup founder", "freelancer"}
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
BUDGET_PATTERN = re.compile(r"([$£€₹])\s*([\d,]+(?:\.\d+)?)\s*([kKmM]?)")
PUBLIC_FILE_EXTENSIONS = {".html", ".css", ".js"}
ADMIN_EMAIL = os.environ.get("INVESTRA_ADMIN_EMAIL", "").strip().lower()


def connect_database():
    connection = sqlite3.connect(DB_PATH)
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def ensure_freelancer_profile_columns(connection):
    columns = {
        row[1] for row in connection.execute("PRAGMA table_info(freelancer_profiles)")
    }
    if "available_from" not in columns:
        connection.execute("ALTER TABLE freelancer_profiles ADD COLUMN available_from TEXT")
    if "hours_per_week" not in columns:
        connection.execute(
            """ALTER TABLE freelancer_profiles ADD COLUMN hours_per_week INTEGER
               CHECK (hours_per_week IS NULL OR hours_per_week BETWEEN 1 AND 80)"""
        )


def dict_rows(cursor, rows):
    columns = [column[0] for column in cursor.description]
    return [dict(zip(columns, row)) for row in rows]


def add_notification(connection, user_id, notification_type, message, link="dashboard.html"):
    connection.execute(
        """INSERT INTO notifications (user_id, notification_type, message, link)
           VALUES (?, ?, ?, ?)""",
        (user_id, notification_type, message, link),
    )


def has_accepted_connection(connection, first_user_id, second_user_id):
    return connection.execute(
        """SELECT 1 FROM connection_requests
           WHERE status = 'accepted'
             AND ((sender_id = ? AND recipient_id = ?)
                  OR (sender_id = ? AND recipient_id = ?))
           LIMIT 1""",
        (first_user_id, second_user_id, second_user_id, first_user_id),
    ).fetchone() is not None


def parse_budget(meta):
    match = BUDGET_PATTERN.search(meta)
    if not match:
        return None
    symbol, amount, multiplier = match.groups()
    currency = {"$": "USD", "£": "GBP", "€": "EUR", "₹": "INR"}[symbol]
    scale = {"": 1, "k": 1_000, "m": 1_000_000}[multiplier.lower()]
    return currency, float(amount.replace(",", "")) * scale


class InvestraHandler(BaseHTTPRequestHandler):
    def send_json(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def get_session_token(self):
        cookie = SimpleCookie()
        cookie.load(self.headers.get("Cookie", ""))
        morsel = cookie.get("investra_session")
        return morsel.value if morsel else None

    def create_session(self, user_id):
        token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        expires_at = int(time.time()) + SESSION_SECONDS
        with closing(connect_database()) as connection, connection:
            connection.execute(
                "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
                (token_hash, user_id, expires_at),
            )
        self.send_header(
            "Set-Cookie",
            f"investra_session={token}; HttpOnly; SameSite=Lax; Path=/; Max-Age={SESSION_SECONDS}",
        )

    def get_authenticated_user(self):
        token = self.get_session_token()
        if not token:
            return None
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        with closing(connect_database()) as connection, connection:
            return connection.execute(
                """SELECT users.id, users.email, users.role
                   FROM sessions
                   JOIN users ON users.id = sessions.user_id
                   WHERE sessions.token_hash = ? AND sessions.expires_at > ?""",
                (token_hash, int(time.time())),
            ).fetchone()

    def do_GET(self):
        parsed = urlparse(self.path)

        if parsed.path == "/api/me":
            user = self.get_authenticated_user()
            if user is None:
                self.send_json(401, {"error": "Not logged in"})
            else:
                self.send_json(
                    200,
                    {
                        "user": {
                            "id": user[0],
                            "email": user[1],
                            "role": user[2],
                            "is_admin": bool(ADMIN_EMAIL and user[1].lower() == ADMIN_EMAIL),
                        }
                    },
                )
            return

        if parsed.path in {
            "/api/profile",
            "/api/profiles",
            "/api/recommendations",
            "/api/saved-opportunities",
            "/api/notifications",
            "/api/messages",
            "/api/deal-rooms",
            "/api/admin/moderation",
        }:
            user = self.get_authenticated_user()
            if user is None:
                self.send_json(401, {"error": "Log in to use this feature"})
                return

            user_id = user[0]
            query = parse_qs(parsed.query)
            with closing(connect_database()) as connection, connection:
                if parsed.path == "/api/profile":
                    profile = connection.execute(
                        """SELECT display_name, organization, bio, location, website,
                                  linkedin, skills, industries, verification_status
                           FROM user_profiles WHERE user_id = ?""",
                        (user_id,),
                    ).fetchone()
                    fields = (
                        "display_name", "organization", "bio", "location",
                        "website", "linkedin", "skills", "industries",
                        "verification_status",
                    )
                    self.send_json(
                        200,
                        {
                            "profile": dict(zip(fields, profile))
                            if profile
                            else {
                                "display_name": "",
                                "organization": "",
                                "bio": "",
                                "location": "",
                                "website": "",
                                "linkedin": "",
                                "skills": "",
                                "industries": "",
                                "verification_status": "unverified",
                            }
                        },
                    )
                    return

                if parsed.path == "/api/profiles":
                    role = query.get("role", ["all"])[0]
                    keyword = query.get("q", [""])[0].strip().lower()
                    if role not in {"all", *VALID_ROLES} or len(keyword) > 100:
                        self.send_json(400, {"error": "Choose a valid role and search term"})
                        return
                    sql = """SELECT users.id AS user_id, users.email, users.role,
                                    COALESCE(profiles.display_name, '') AS display_name,
                                    COALESCE(profiles.organization, '') AS organization,
                                    COALESCE(profiles.bio, '') AS bio,
                                    COALESCE(profiles.location, '') AS location,
                                    COALESCE(profiles.website, '') AS website,
                                    COALESCE(profiles.linkedin, '') AS linkedin,
                                    COALESCE(profiles.skills, freelancer_profiles.skills, '') AS skills,
                                    COALESCE(profiles.industries, investor_demands.industries, '') AS industries,
                                    COALESCE(profiles.verification_status, 'unverified') AS verification_status,
                                    freelancer_profiles.work_status,
                                    freelancer_profiles.available_from,
                                    freelancer_profiles.hours_per_week
                             FROM users
                             LEFT JOIN user_profiles AS profiles ON profiles.user_id = users.id
                             LEFT JOIN freelancer_profiles ON freelancer_profiles.user_id = users.id
                             LEFT JOIN investor_demands ON investor_demands.user_id = users.id
                             WHERE users.id != ?"""
                    parameters = [user_id]
                    if role != "all":
                        sql += " AND users.role = ?"
                        parameters.append(role)
                    if keyword:
                        sql += """ AND (lower(users.email) LIKE ? OR
                                  lower(profiles.display_name) LIKE ? OR
                                  lower(profiles.organization) LIKE ? OR
                                  lower(profiles.bio) LIKE ? OR
                                  lower(profiles.location) LIKE ? OR
                                  lower(profiles.skills) LIKE ? OR
                                  lower(profiles.industries) LIKE ?)"""
                        pattern = f"%{keyword}%"
                        parameters.extend([pattern] * 7)
                    sql += " ORDER BY profiles.updated_at DESC, users.email LIMIT 60"
                    cursor = connection.execute(sql, parameters)
                    self.send_json(200, dict_rows(cursor, cursor.fetchall()))
                    return

                if parsed.path == "/api/recommendations":
                    profile = connection.execute(
                        """SELECT industries, skills FROM user_profiles
                           WHERE user_id = ?""",
                        (user_id,),
                    ).fetchone()
                    demand = connection.execute(
                        """SELECT industries, funding_stage, min_ticket, max_ticket
                           FROM investor_demands WHERE user_id = ?""",
                        (user_id,),
                    ).fetchone()
                    freelancer = connection.execute(
                        "SELECT skills FROM freelancer_profiles WHERE user_id = ?",
                        (user_id,),
                    ).fetchone()
                    interest_parts = (
                        list(profile or ("", ""))
                        + list(demand or ("", "", None, None))
                        + list(freelancer or ("",))
                    )
                    interests = " ".join(
                        value.strip()
                        for value in interest_parts
                        if isinstance(value, str) and value.strip()
                    ).lower()
                    terms = [
                        term for term in re.split(r"[\s,;/]+", interests)
                        if len(term) > 2
                    ][:30]
                    role_categories = {
                        "investor": {"startups"},
                        "startup founder": {"investors", "freelancers"},
                        "freelancer": {"startups", "freelancers"},
                    }.get(user[2], set())
                    cursor = connection.execute(
                        """SELECT id, title, category, industry, description, meta, location
                           FROM opportunities"""
                    )
                    recommendations = []
                    for item in dict_rows(cursor, cursor.fetchall()):
                        searchable = " ".join(
                            str(item[field]).lower()
                            for field in ("title", "industry", "description", "meta", "location")
                        )
                        score = 2 if item["category"] in role_categories else 0
                        matching_terms = [term for term in terms if term in searchable]
                        score += len(matching_terms) * 3
                        if profile and profile[0] and profile[0].lower() in item["industry"].lower():
                            score += 5
                        if demand and demand[0] and any(
                            industry.strip().lower() in item["industry"].lower()
                            for industry in demand[0].split(",")
                            if industry.strip()
                        ):
                            score += 5
                        if demand and demand[1] and demand[1].lower() in item["meta"].lower():
                            score += 5
                        item["match_score"] = score
                        item["match_reason"] = (
                            f"Matches your interests: {', '.join(matching_terms[:3])}"
                            if matching_terms
                            else "Selected for your account type"
                        )
                        recommendations.append(item)
                    recommendations.sort(
                        key=lambda item: (-item["match_score"], item["title"].lower())
                    )
                    self.send_json(200, recommendations[:8])
                    return

                if parsed.path == "/api/saved-opportunities":
                    cursor = connection.execute(
                        """SELECT opportunities.id, opportunities.title,
                                  opportunities.category, opportunities.industry,
                                  opportunities.description, opportunities.meta,
                                  opportunities.location, saved_opportunities.created_at
                           FROM saved_opportunities
                           JOIN opportunities ON opportunities.id = saved_opportunities.opportunity_id
                           WHERE saved_opportunities.user_id = ?
                           ORDER BY saved_opportunities.created_at DESC""",
                        (user_id,),
                    )
                    self.send_json(200, dict_rows(cursor, cursor.fetchall()))
                    return

                if parsed.path == "/api/notifications":
                    cursor = connection.execute(
                        """SELECT id, notification_type, message, link, read_at, created_at
                           FROM notifications WHERE user_id = ?
                           ORDER BY created_at DESC, id DESC LIMIT 50""",
                        (user_id,),
                    )
                    notifications = dict_rows(cursor, cursor.fetchall())
                    unread_count = sum(item["read_at"] is None for item in notifications)
                    self.send_json(
                        200,
                        {"notifications": notifications, "unread_count": unread_count},
                    )
                    return

                if parsed.path == "/api/messages":
                    partner_id = query.get("with", [""])[0]
                    if not partner_id:
                        cursor = connection.execute(
                            """SELECT users.id AS user_id, users.email,
                                      COALESCE(user_profiles.display_name, '') AS display_name,
                                      MAX(messages.created_at) AS last_message_at,
                                      (SELECT message FROM messages AS latest
                                       WHERE (latest.sender_id = users.id AND latest.recipient_id = ?)
                                          OR (latest.sender_id = ? AND latest.recipient_id = users.id)
                                       ORDER BY latest.created_at DESC, latest.id DESC LIMIT 1) AS last_message,
                                      (SELECT COUNT(*) FROM messages AS unread
                                       WHERE unread.sender_id = users.id
                                         AND unread.recipient_id = ? AND unread.read_at IS NULL) AS unread_count
                               FROM users
                               LEFT JOIN user_profiles ON user_profiles.user_id = users.id
                               JOIN connection_requests AS requests
                                 ON requests.status = 'accepted'
                                AND ((requests.sender_id = users.id AND requests.recipient_id = ?)
                                  OR (requests.sender_id = ? AND requests.recipient_id = users.id))
                               LEFT JOIN messages
                                 ON (messages.sender_id = users.id AND messages.recipient_id = ?)
                                 OR (messages.sender_id = ? AND messages.recipient_id = users.id)
                               WHERE users.id != ?
                               GROUP BY users.id
                               ORDER BY last_message_at DESC, display_name, users.email""",
                            (user_id, user_id, user_id, user_id, user_id, user_id, user_id, user_id),
                        )
                        self.send_json(200, dict_rows(cursor, cursor.fetchall()))
                        return
                    try:
                        partner_id = int(partner_id)
                    except ValueError:
                        self.send_json(400, {"error": "Choose a valid conversation"})
                        return
                    if partner_id == user_id or not has_accepted_connection(
                        connection, user_id, partner_id
                    ):
                        self.send_json(403, {"error": "Messages are available after a connection is accepted"})
                        return
                    connection.execute(
                        """UPDATE messages SET read_at = CURRENT_TIMESTAMP
                           WHERE sender_id = ? AND recipient_id = ? AND read_at IS NULL""",
                        (partner_id, user_id),
                    )
                    cursor = connection.execute(
                        """SELECT id, sender_id, recipient_id, message, created_at, read_at
                           FROM messages
                           WHERE (sender_id = ? AND recipient_id = ?)
                              OR (sender_id = ? AND recipient_id = ?)
                           ORDER BY created_at, id""",
                        (user_id, partner_id, partner_id, user_id),
                    )
                    self.send_json(200, dict_rows(cursor, cursor.fetchall()))
                    return

                if parsed.path == "/api/deal-rooms":
                    cursor = connection.execute(
                        """SELECT rooms.user_id, users.email,
                                  COALESCE(profiles.display_name, '') AS display_name,
                                  rooms.public_summary, rooms.business_model,
                                  rooms.traction, rooms.funding_stage, rooms.funding_goal,
                                  rooms.updated_at
                           FROM startup_deal_rooms AS rooms
                           JOIN users ON users.id = rooms.user_id
                           LEFT JOIN user_profiles AS profiles ON profiles.user_id = users.id
                           WHERE users.role = 'startup founder'
                           ORDER BY rooms.updated_at DESC"""
                    )
                    rooms = []
                    for room in dict_rows(cursor, cursor.fetchall()):
                        can_view_details = room["user_id"] == user_id or has_accepted_connection(
                            connection, user_id, room["user_id"]
                        )
                        if not can_view_details:
                            room.pop("business_model")
                            room.pop("traction")
                            room.pop("funding_stage")
                            room.pop("funding_goal")
                        room["can_view_details"] = can_view_details
                        rooms.append(room)
                    self.send_json(200, rooms)
                    return

                if parsed.path == "/api/admin/moderation":
                    if not ADMIN_EMAIL or user[1].lower() != ADMIN_EMAIL:
                        self.send_json(403, {"error": "Moderator access is not enabled for this account"})
                        return
                    verifications = connection.execute(
                        """SELECT requests.id, requests.user_id, users.email,
                                  requests.note, requests.created_at
                           FROM verification_requests AS requests
                           JOIN users ON users.id = requests.user_id
                           WHERE requests.status = 'pending'
                           ORDER BY requests.created_at"""
                    ).fetchall()
                    reports = connection.execute(
                        """SELECT reports.id, reports.reporter_id, reporter.email AS reporter_email,
                                  reports.reported_user_id, reported.email AS reported_email,
                                  reports.reason, reports.created_at
                           FROM profile_reports AS reports
                           JOIN users AS reporter ON reporter.id = reports.reporter_id
                           JOIN users AS reported ON reported.id = reports.reported_user_id
                           WHERE reports.status = 'pending'
                           ORDER BY reports.created_at"""
                    ).fetchall()
                    self.send_json(
                        200,
                        {
                            "verifications": [
                                dict(zip(("id", "user_id", "email", "note", "created_at"), row))
                                for row in verifications
                            ],
                            "reports": [
                                dict(zip(
                                    ("id", "reporter_id", "reporter_email", "reported_user_id",
                                     "reported_email", "reason", "created_at"),
                                    row,
                                ))
                                for row in reports
                            ],
                        },
                    )
                    return

        if parsed.path == "/api/dashboard":
            user = self.get_authenticated_user()
            if user is None:
                self.send_json(401, {"error": "Not logged in"})
                return

            user_id = user[0]
            with closing(connect_database()) as connection, connection:
                cursor = connection.execute(
                    """SELECT requests.id, requests.title, requests.message,
                              requests.status, requests.created_at,
                              requests.sender_id, requests.recipient_id,
                              sender.email, sender.role,
                              recipient.email, recipient.role
                       FROM connection_requests AS requests
                       JOIN users AS sender ON sender.id = requests.sender_id
                       JOIN users AS recipient ON recipient.id = requests.recipient_id
                       WHERE requests.sender_id = ? OR requests.recipient_id = ?
                       ORDER BY requests.created_at DESC, requests.id DESC""",
                    (user_id, user_id),
                )
                requests = [
                    {
                        "id": row[0],
                        "title": row[1],
                        "message": row[2],
                        "status": row[3],
                        "created_at": row[4],
                        "sender_id": row[5],
                        "recipient_id": row[6],
                        "sender_email": row[7],
                        "sender_role": row[8],
                        "recipient_email": row[9],
                        "recipient_role": row[10],
                        "is_sender": row[5] == user_id,
                    }
                    for row in cursor.fetchall()
                ]

                cursor = connection.execute(
                    """SELECT meetings.id, meetings.purpose, meetings.scheduled_at,
                              meetings.status, meetings.created_at,
                              meetings.organizer_id, meetings.invitee_id,
                              organizer.email, organizer.role,
                              invitee.email, invitee.role
                       FROM meetings
                       JOIN users AS organizer ON organizer.id = meetings.organizer_id
                       JOIN users AS invitee ON invitee.id = meetings.invitee_id
                       WHERE meetings.organizer_id = ? OR meetings.invitee_id = ?
                       ORDER BY meetings.scheduled_at, meetings.id""",
                    (user_id, user_id),
                )
                meetings = [
                    {
                        "id": row[0],
                        "purpose": row[1],
                        "scheduled_at": row[2],
                        "status": row[3],
                        "created_at": row[4],
                        "organizer_id": row[5],
                        "invitee_id": row[6],
                        "organizer_email": row[7],
                        "organizer_role": row[8],
                        "invitee_email": row[9],
                        "invitee_role": row[10],
                        "is_organizer": row[5] == user_id,
                    }
                    for row in cursor.fetchall()
                ]

                cursor = connection.execute(
                    """SELECT users.id AS user_id, users.email, users.role,
                              demands.industries, demands.funding_stage,
                              demands.min_ticket, demands.max_ticket,
                              demands.updated_at
                       FROM investor_demands AS demands
                       JOIN users ON users.id = demands.user_id
                       ORDER BY demands.updated_at DESC"""
                )
                investor_demands = dict_rows(cursor, cursor.fetchall())
                cursor = connection.execute(
                    """SELECT users.id AS user_id, users.email, users.role,
                              profiles.work_status, profiles.skills,
                              profiles.available_from, profiles.hours_per_week,
                              profiles.updated_at
                       FROM freelancer_profiles AS profiles
                       JOIN users ON users.id = profiles.user_id
                       ORDER BY profiles.updated_at DESC"""
                )
                freelancer_profiles = dict_rows(cursor, cursor.fetchall())

                user_data = {
                    "id": user_id,
                    "email": user[1],
                    "role": user[2],
                }
                demand = connection.execute(
                    """SELECT industries, funding_stage, min_ticket, max_ticket
                       FROM investor_demands WHERE user_id = ?""",
                    (user_id,),
                ).fetchone()
                freelancer_profile = connection.execute(
                    """SELECT work_status, skills, available_from, hours_per_week
                       FROM freelancer_profiles WHERE user_id = ?""",
                    (user_id,),
                ).fetchone()

            self.send_json(
                200,
                {
                    "user": user_data,
                    "requests": requests,
                    "meetings": meetings,
                    "investor_demands": investor_demands,
                    "freelancer_profiles": freelancer_profiles,
                    "my_investor_demand": (
                        {
                            "industries": demand[0],
                            "funding_stage": demand[1],
                            "min_ticket": demand[2],
                            "max_ticket": demand[3],
                        }
                        if demand
                        else None
                    ),
                    "my_freelancer_profile": (
                        {
                            "work_status": freelancer_profile[0],
                            "skills": freelancer_profile[1],
                            "available_from": freelancer_profile[2],
                            "hours_per_week": freelancer_profile[3],
                        }
                        if freelancer_profile
                        else None
                    ),
                },
            )
            return

        if parsed.path == "/api/opportunities":
            query = parse_qs(parsed.query)
            category = query.get("category", [None])[0]
            industry = query.get("industry", ["all"])[0]
            search = query.get("q", [""])[0].strip()
            location = query.get("location", [""])[0].strip()
            stage = query.get("stage", [""])[0].strip()
            currency = query.get("currency", ["all"])[0]
            budget_values = []
            try:
                for field in ("min_budget", "max_budget"):
                    raw_value = query.get(field, [""])[0]
                    budget = float(raw_value) if raw_value else None
                    if budget is not None and (
                        not math.isfinite(budget) or budget < 0 or budget > 1_000_000_000_000
                    ):
                        raise ValueError
                    budget_values.append(budget)
            except ValueError:
                self.send_json(400, {"error": "Budget filters must be non-negative numbers"})
                return
            minimum_budget, maximum_budget = budget_values
            if (
                category not in {None, "startups", "freelancers", "investors"}
                or industry == ""
                or len(search) > 100
                or len(location) > 100
                or len(stage) > 80
                or currency not in {"all", "USD", "GBP", "EUR", "INR"}
                or (
                    minimum_budget is not None
                    and maximum_budget is not None
                    and minimum_budget > maximum_budget
                )
            ):
                self.send_json(400, {"error": "Choose valid opportunity search filters"})
                return

            with closing(connect_database()) as connection, connection:
                cursor = connection.cursor()
                current_user = self.get_authenticated_user()
                user_id = current_user[0] if current_user else 0
                sql = """SELECT opportunities.id, title, category, industry,
                                description, meta, location,
                                EXISTS (
                                    SELECT 1 FROM saved_opportunities
                                    WHERE saved_opportunities.user_id = ?
                                      AND saved_opportunities.opportunity_id = opportunities.id
                                ) AS is_saved
                         FROM opportunities WHERE 1=1"""
                parameters = [user_id]
                if category:
                    sql += " AND category = ?"
                    parameters.append(category)
                if industry != "all":
                    sql += " AND industry = ?"
                    parameters.append(industry)
                if search:
                    sql += """ AND (lower(title) LIKE ? OR lower(description) LIKE ?
                              OR lower(meta) LIKE ? OR lower(industry) LIKE ?)"""
                    search_term = f"%{search.lower()}%"
                    parameters.extend([search_term] * 4)
                if location:
                    sql += " AND lower(location) LIKE ?"
                    parameters.append(f"%{location.lower()}%")
                if stage:
                    sql += " AND lower(meta) LIKE ?"
                    parameters.append(f"%{stage.lower()}%")
                sql += " ORDER BY opportunities.created_at DESC, opportunities.id"
                rows = cursor.execute(sql, parameters).fetchall()
                if (
                    minimum_budget is not None
                    or maximum_budget is not None
                    or currency != "all"
                ):
                    filtered_rows = []
                    for row in rows:
                        budget = parse_budget(row[5])
                        if budget is None:
                            continue
                        row_currency, amount = budget
                        if currency != "all" and row_currency != currency:
                            continue
                        if minimum_budget is not None and amount < minimum_budget:
                            continue
                        if maximum_budget is not None and amount > maximum_budget:
                            continue
                        filtered_rows.append(row)
                    rows = filtered_rows
                self.send_json(200, dict_rows(cursor, rows))
            return

        if parsed.path == "/api/freelancers":
            user = self.get_authenticated_user()
            if user is None:
                self.send_json(401, {"error": "Log in to browse freelancer profiles"})
                return

            query = parse_qs(parsed.query)
            keyword = query.get("keyword", [""])[0].strip().lower()
            status = query.get("status", ["all"])[0]
            available_by = query.get("available_by", [""])[0]
            min_hours = query.get("min_hours", [""])[0]
            if len(keyword) > 100:
                self.send_json(400, {"error": "Skill search must be 100 characters or fewer"})
                return
            if status not in {"all", "available", "busy", "unavailable"}:
                self.send_json(400, {"error": "Choose a valid availability filter"})
                return
            if available_by:
                try:
                    if date.fromisoformat(available_by).isoformat() != available_by:
                        raise ValueError
                except ValueError:
                    self.send_json(400, {"error": "Choose a valid available-by date"})
                    return
            if min_hours:
                try:
                    min_hours = int(min_hours)
                except ValueError:
                    self.send_json(400, {"error": "Minimum weekly hours must be a whole number"})
                    return
                if min_hours < 1 or min_hours > 80:
                    self.send_json(400, {"error": "Minimum weekly hours must be between 1 and 80"})
                    return
            else:
                min_hours = None

            terms = [term for term in re.split(r"[\s,]+", keyword) if term]
            sql = """SELECT users.id AS user_id, users.email, profiles.skills,
                            profiles.work_status, profiles.available_from,
                            profiles.hours_per_week
                     FROM freelancer_profiles AS profiles
                     JOIN users ON users.id = profiles.user_id
                     WHERE users.role = 'freelancer' AND users.id != ?"""
            parameters = [user[0]]
            if status != "all":
                sql += " AND profiles.work_status = ?"
                parameters.append(status)
            if available_by:
                sql += """ AND (
                    (profiles.work_status = 'available' AND
                     (profiles.available_from IS NULL OR profiles.available_from <= ?))
                    OR (profiles.work_status = 'busy' AND
                        profiles.available_from IS NOT NULL AND profiles.available_from <= ?)
                )"""
                parameters.extend((available_by, available_by))
            if min_hours is not None:
                sql += " AND profiles.hours_per_week >= ?"
                parameters.append(min_hours)
            for term in terms:
                sql += " AND instr(lower(profiles.skills), ?) > 0"
                parameters.append(term)
            sql += """ ORDER BY
                       CASE profiles.work_status
                         WHEN 'available' THEN 0
                         WHEN 'busy' THEN 1
                         ELSE 2
                       END,
                       profiles.updated_at DESC, users.email"""

            with closing(connect_database()) as connection, connection:
                cursor = connection.execute(sql, parameters)
                self.send_json(200, dict_rows(cursor, cursor.fetchall()))
            return

        relative = parsed.path.lstrip("/") or "h1.html"
        requested = (ROOT / relative).resolve()
        if ROOT not in requested.parents and requested != ROOT:
            self.send_error(403)
            return
        if requested.suffix not in PUBLIC_FILE_EXTENSIONS or not requested.is_file():
            self.send_error(404)
            return

        content_types = {
            ".html": "text/html",
            ".css": "text/css",
            ".js": "application/javascript",
        }
        body = requested.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_types.get(requested.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length", "0"))
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except json.JSONDecodeError:
            self.send_json(400, {"error": "Invalid JSON"})
            return

        if not isinstance(payload, dict):
            self.send_json(400, {"error": "Request body must be a JSON object"})
            return

        feature_paths = {
            "/api/profile",
            "/api/saved-opportunities",
            "/api/saved-opportunities/remove",
            "/api/messages",
            "/api/notifications/read",
            "/api/verification",
            "/api/reports",
            "/api/deal-rooms",
            "/api/admin/moderation",
        }
        if parsed.path in feature_paths:
            user = self.get_authenticated_user()
            if user is None:
                self.send_json(401, {"error": "Log in to use this feature"})
                return

            user_id = user[0]
            with closing(connect_database()) as connection, connection:
                if parsed.path == "/api/profile":
                    fields = {
                        "display_name": 80,
                        "organization": 120,
                        "bio": 1200,
                        "location": 120,
                        "website": 250,
                        "linkedin": 250,
                        "skills": 1000,
                        "industries": 250,
                    }
                    values = {}
                    for field, maximum in fields.items():
                        value = payload.get(field, "")
                        if not isinstance(value, str) or len(value.strip()) > maximum:
                            self.send_json(400, {"error": f"{field.replace('_', ' ').capitalize()} must be {maximum} characters or fewer"})
                            return
                        values[field] = value.strip()
                    for field in ("website", "linkedin"):
                        if values[field]:
                            parsed_url = urlparse(values[field])
                            if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
                                self.send_json(400, {"error": f"Enter a valid {field} URL starting with http:// or https://"})
                                return
                    connection.execute(
                        """INSERT INTO user_profiles
                           (user_id, display_name, organization, bio, location,
                            website, linkedin, skills, industries)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                           ON CONFLICT(user_id) DO UPDATE SET
                             display_name = excluded.display_name,
                             organization = excluded.organization,
                             bio = excluded.bio,
                             location = excluded.location,
                             website = excluded.website,
                             linkedin = excluded.linkedin,
                             skills = excluded.skills,
                             industries = excluded.industries,
                             updated_at = CURRENT_TIMESTAMP""",
                        (
                            user_id,
                            values["display_name"],
                            values["organization"],
                            values["bio"],
                            values["location"],
                            values["website"],
                            values["linkedin"],
                            values["skills"],
                            values["industries"],
                        ),
                    )
                    self.send_json(200, {"message": "Profile saved"})
                    return

                if parsed.path in {
                    "/api/saved-opportunities",
                    "/api/saved-opportunities/remove",
                }:
                    opportunity_id = payload.get("opportunity_id")
                    if not isinstance(opportunity_id, int) or isinstance(opportunity_id, bool):
                        self.send_json(400, {"error": "A valid opportunity ID is required"})
                        return
                    exists = connection.execute(
                        "SELECT 1 FROM opportunities WHERE id = ?",
                        (opportunity_id,),
                    ).fetchone()
                    if exists is None:
                        self.send_json(404, {"error": "Opportunity not found"})
                        return
                    if parsed.path.endswith("/remove"):
                        connection.execute(
                            """DELETE FROM saved_opportunities
                               WHERE user_id = ? AND opportunity_id = ?""",
                            (user_id, opportunity_id),
                        )
                        self.send_json(200, {"saved": False})
                    else:
                        connection.execute(
                            """INSERT OR IGNORE INTO saved_opportunities
                               (user_id, opportunity_id) VALUES (?, ?)""",
                            (user_id, opportunity_id),
                        )
                        self.send_json(200, {"saved": True})
                    return

                if parsed.path == "/api/messages":
                    recipient_id = payload.get("recipient_id")
                    message = payload.get("message")
                    if not isinstance(recipient_id, int) or isinstance(recipient_id, bool):
                        self.send_json(400, {"error": "A valid recipient is required"})
                        return
                    if not isinstance(message, str) or not message.strip() or len(message.strip()) > 4000:
                        self.send_json(400, {"error": "Message must contain 1 to 4000 characters"})
                        return
                    if recipient_id == user_id or not has_accepted_connection(
                        connection, user_id, recipient_id
                    ):
                        self.send_json(403, {"error": "You can message someone after your connection request is accepted"})
                        return
                    cursor = connection.execute(
                        """INSERT INTO messages (sender_id, recipient_id, message)
                           VALUES (?, ?, ?)""",
                        (user_id, recipient_id, message.strip()),
                    )
                    add_notification(
                        connection,
                        recipient_id,
                        "message",
                        f"New message from {user[1]}",
                    )
                    self.send_json(201, {"id": cursor.lastrowid})
                    return

                if parsed.path == "/api/notifications/read":
                    notification_id = payload.get("notification_id")
                    if notification_id is None:
                        connection.execute(
                            """UPDATE notifications SET read_at = CURRENT_TIMESTAMP
                               WHERE user_id = ? AND read_at IS NULL""",
                            (user_id,),
                        )
                    elif isinstance(notification_id, int) and not isinstance(notification_id, bool):
                        cursor = connection.execute(
                            """UPDATE notifications SET read_at = CURRENT_TIMESTAMP
                               WHERE id = ? AND user_id = ? AND read_at IS NULL""",
                            (notification_id, user_id),
                        )
                        if cursor.rowcount == 0:
                            self.send_json(404, {"error": "Notification not found"})
                            return
                    else:
                        self.send_json(400, {"error": "A valid notification ID is required"})
                        return
                    self.send_json(200, {"message": "Notifications marked as read"})
                    return

                if parsed.path == "/api/verification":
                    note = payload.get("note", "")
                    if not isinstance(note, str) or len(note.strip()) > 1000:
                        self.send_json(400, {"error": "Verification note must be 1000 characters or fewer"})
                        return
                    pending = connection.execute(
                        """SELECT id FROM verification_requests
                           WHERE user_id = ? AND status = 'pending'""",
                        (user_id,),
                    ).fetchone()
                    if pending:
                        self.send_json(409, {"error": "You already have a pending verification request"})
                        return
                    status = connection.execute(
                        "SELECT verification_status FROM user_profiles WHERE user_id = ?",
                        (user_id,),
                    ).fetchone()
                    if status and status[0] == "verified":
                        self.send_json(409, {"error": "This profile is already verified"})
                        return
                    connection.execute(
                        """INSERT INTO user_profiles (user_id, verification_status)
                           VALUES (?, 'pending')
                           ON CONFLICT(user_id) DO UPDATE SET
                             verification_status = 'pending',
                             updated_at = CURRENT_TIMESTAMP""",
                        (user_id,),
                    )
                    cursor = connection.execute(
                        "INSERT INTO verification_requests (user_id, note) VALUES (?, ?)",
                        (user_id, note.strip()),
                    )
                    self.send_json(201, {"id": cursor.lastrowid, "status": "pending"})
                    return

                if parsed.path == "/api/reports":
                    reported_user_id = payload.get("reported_user_id")
                    reason = payload.get("reason")
                    if not isinstance(reported_user_id, int) or isinstance(reported_user_id, bool):
                        self.send_json(400, {"error": "A valid profile is required"})
                        return
                    if not isinstance(reason, str) or not 5 <= len(reason.strip()) <= 1000:
                        self.send_json(400, {"error": "Explain the concern in 5 to 1000 characters"})
                        return
                    if reported_user_id == user_id:
                        self.send_json(400, {"error": "You cannot report your own profile"})
                        return
                    exists = connection.execute(
                        "SELECT 1 FROM users WHERE id = ?",
                        (reported_user_id,),
                    ).fetchone()
                    if exists is None:
                        self.send_json(404, {"error": "Profile not found"})
                        return
                    cursor = connection.execute(
                        """INSERT INTO profile_reports
                           (reporter_id, reported_user_id, reason)
                           VALUES (?, ?, ?)""",
                        (user_id, reported_user_id, reason.strip()),
                    )
                    self.send_json(201, {"id": cursor.lastrowid})
                    return

                if parsed.path == "/api/deal-rooms":
                    if user[2] != "startup founder":
                        self.send_json(403, {"error": "Startup founder accounts only"})
                        return
                    fields = {
                        "public_summary": 1000,
                        "business_model": 1500,
                        "traction": 1500,
                        "funding_stage": 80,
                        "funding_goal": 120,
                    }
                    values = {}
                    for field, maximum in fields.items():
                        value = payload.get(field, "")
                        if not isinstance(value, str) or len(value.strip()) > maximum:
                            self.send_json(400, {"error": f"{field.replace('_', ' ').capitalize()} must be {maximum} characters or fewer"})
                            return
                        values[field] = value.strip()
                    if not values["public_summary"]:
                        self.send_json(400, {"error": "Add a short public summary"})
                        return
                    connection.execute(
                        """INSERT INTO startup_deal_rooms
                           (user_id, public_summary, business_model, traction,
                            funding_stage, funding_goal)
                           VALUES (?, ?, ?, ?, ?, ?)
                           ON CONFLICT(user_id) DO UPDATE SET
                             public_summary = excluded.public_summary,
                             business_model = excluded.business_model,
                             traction = excluded.traction,
                             funding_stage = excluded.funding_stage,
                             funding_goal = excluded.funding_goal,
                             updated_at = CURRENT_TIMESTAMP""",
                        (
                            user_id,
                            values["public_summary"],
                            values["business_model"],
                            values["traction"],
                            values["funding_stage"],
                            values["funding_goal"],
                        ),
                    )
                    self.send_json(200, {"message": "Deal room saved"})
                    return

                if parsed.path == "/api/admin/moderation":
                    if not ADMIN_EMAIL or user[1].lower() != ADMIN_EMAIL:
                        self.send_json(403, {"error": "Moderator access is not enabled for this account"})
                        return
                    kind = payload.get("kind")
                    decision = payload.get("decision")
                    if kind == "verification":
                        request_id = payload.get("request_id")
                        if (
                            not isinstance(request_id, int)
                            or isinstance(request_id, bool)
                            or not isinstance(decision, str)
                            or decision not in {"approved", "rejected"}
                        ):
                            self.send_json(400, {"error": "Choose a verification request and decision"})
                            return
                        request = connection.execute(
                            """SELECT user_id FROM verification_requests
                               WHERE id = ? AND status = 'pending'""",
                            (request_id,),
                        ).fetchone()
                        if request is None:
                            self.send_json(404, {"error": "Pending verification request not found"})
                            return
                        connection.execute(
                            """UPDATE verification_requests
                               SET status = ?, reviewed_at = CURRENT_TIMESTAMP WHERE id = ?""",
                            (decision, request_id),
                        )
                        verification_status = "verified" if decision == "approved" else "rejected"
                        connection.execute(
                            """INSERT INTO user_profiles (user_id, verification_status)
                               VALUES (?, ?)
                               ON CONFLICT(user_id) DO UPDATE SET
                                 verification_status = excluded.verification_status,
                                 updated_at = CURRENT_TIMESTAMP""",
                            (request[0], verification_status),
                        )
                        add_notification(
                            connection,
                            request[0],
                            "verification",
                            f"Your profile verification request was {decision}.",
                        )
                        self.send_json(200, {"status": decision})
                        return
                    if kind == "report":
                        report_id = payload.get("report_id")
                        if (
                            not isinstance(report_id, int)
                            or isinstance(report_id, bool)
                            or not isinstance(decision, str)
                            or decision not in {"resolved", "dismissed"}
                        ):
                            self.send_json(400, {"error": "Choose a report and moderation decision"})
                            return
                        cursor = connection.execute(
                            """UPDATE profile_reports
                               SET status = ?, reviewed_at = CURRENT_TIMESTAMP
                               WHERE id = ? AND status = 'pending'""",
                            (decision, report_id),
                        )
                        if cursor.rowcount != 1:
                            self.send_json(404, {"error": "Pending report not found"})
                            return
                        self.send_json(200, {"status": decision})
                        return
                    self.send_json(400, {"error": "Choose verification or report moderation"})
                    return

        if parsed.path in {
            "/api/requests",
            "/api/requests/status",
            "/api/meetings",
            "/api/meetings/status",
            "/api/investor-demand",
            "/api/freelancer-status",
        }:
            user = self.get_authenticated_user()
            if user is None:
                self.send_json(401, {"error": "Not logged in"})
                return

            user_id = user[0]
            if parsed.path == "/api/requests":
                email = str(payload.get("email", "")).strip().lower()
                title = str(payload.get("title", "")).strip()
                message = str(payload.get("message", "")).strip()
                if not EMAIL_PATTERN.fullmatch(email):
                    self.send_json(400, {"error": "Enter a valid recipient email"})
                    return
                if not title or len(title) > 120 or len(message) > 2000:
                    self.send_json(400, {"error": "Add a title (up to 120 characters) and a message up to 2000 characters"})
                    return

                with closing(connect_database()) as connection, connection:
                    recipient = connection.execute(
                        "SELECT id FROM users WHERE email = ?", (email,)
                    ).fetchone()
                    if recipient is None:
                        self.send_json(404, {"error": "No account found for that email"})
                        return
                    if recipient[0] == user_id:
                        self.send_json(400, {"error": "You cannot send a request to yourself"})
                        return
                    cursor = connection.execute(
                        """INSERT INTO connection_requests
                           (sender_id, recipient_id, title, message)
                           VALUES (?, ?, ?, ?)""",
                        (user_id, recipient[0], title, message),
                    )
                    add_notification(
                        connection,
                        recipient[0],
                        "connection_request",
                        f"New connection request: {title}",
                    )
                self.send_json(201, {"id": cursor.lastrowid, "status": "pending"})
                return

            if parsed.path == "/api/requests/status":
                request_id = payload.get("request_id")
                status = payload.get("status")
                if not isinstance(request_id, int) or isinstance(request_id, bool):
                    self.send_json(400, {"error": "A valid request ID is required"})
                    return
                if not isinstance(status, str) or status not in {"accepted", "declined"}:
                    self.send_json(400, {"error": "Choose accepted or declined"})
                    return
                with closing(connect_database()) as connection, connection:
                    request = connection.execute(
                        """SELECT sender_id FROM connection_requests
                           WHERE id = ? AND recipient_id = ? AND status = 'pending'""",
                        (request_id, user_id),
                    ).fetchone()
                    cursor = connection.execute(
                        """UPDATE connection_requests
                           SET status = ?, updated_at = CURRENT_TIMESTAMP
                           WHERE id = ? AND recipient_id = ? AND status = 'pending'""",
                        (status, request_id, user_id),
                    )
                    if cursor.rowcount != 1:
                        self.send_json(404, {"error": "Request not found or no longer pending"})
                        return
                    add_notification(
                        connection,
                        request[0],
                        "connection_request",
                        f"Your connection request was {status}.",
                    )
                self.send_json(200, {"status": status})
                return

            if parsed.path == "/api/meetings":
                email = str(payload.get("email", "")).strip().lower()
                purpose = str(payload.get("purpose", "")).strip()
                scheduled_at = str(payload.get("scheduled_at", "")).strip()
                if not EMAIL_PATTERN.fullmatch(email):
                    self.send_json(400, {"error": "Enter a valid invitee email"})
                    return
                if not purpose or len(purpose) > 200:
                    self.send_json(400, {"error": "Meeting purpose is required (up to 200 characters)"})
                    return
                try:
                    datetime.fromisoformat(scheduled_at)
                except ValueError:
                    self.send_json(400, {"error": "Choose a valid meeting date and time"})
                    return

                with closing(connect_database()) as connection, connection:
                    invitee = connection.execute(
                        "SELECT id FROM users WHERE email = ?", (email,)
                    ).fetchone()
                    if invitee is None:
                        self.send_json(404, {"error": "No account found for that email"})
                        return
                    if invitee[0] == user_id:
                        self.send_json(400, {"error": "You cannot schedule a meeting with yourself"})
                        return
                    cursor = connection.execute(
                        """INSERT INTO meetings
                           (organizer_id, invitee_id, purpose, scheduled_at)
                           VALUES (?, ?, ?, ?)""",
                        (user_id, invitee[0], purpose, scheduled_at),
                    )
                    add_notification(
                        connection,
                        invitee[0],
                        "meeting",
                        f"New meeting proposal: {purpose}",
                    )
                self.send_json(201, {"id": cursor.lastrowid, "status": "pending"})
                return

            if parsed.path == "/api/meetings/status":
                meeting_id = payload.get("meeting_id")
                status = payload.get("status")
                if not isinstance(meeting_id, int) or isinstance(meeting_id, bool):
                    self.send_json(400, {"error": "A valid meeting ID is required"})
                    return
                if not isinstance(status, str) or status not in {"accepted", "declined"}:
                    self.send_json(400, {"error": "Choose accepted or declined"})
                    return
                with closing(connect_database()) as connection, connection:
                    meeting = connection.execute(
                        """SELECT organizer_id FROM meetings
                           WHERE id = ? AND invitee_id = ? AND status = 'pending'""",
                        (meeting_id, user_id),
                    ).fetchone()
                    cursor = connection.execute(
                        """UPDATE meetings
                           SET status = ?, updated_at = CURRENT_TIMESTAMP
                           WHERE id = ? AND invitee_id = ? AND status = 'pending'""",
                        (status, meeting_id, user_id),
                    )
                    if cursor.rowcount != 1:
                        self.send_json(404, {"error": "Meeting not found or no longer pending"})
                        return
                    add_notification(
                        connection,
                        meeting[0],
                        "meeting",
                        f"Your meeting proposal was {status}.",
                    )
                self.send_json(200, {"status": status})
                return

            if parsed.path == "/api/investor-demand":
                if user[2] != "investor":
                    self.send_json(403, {"error": "Investor accounts only"})
                    return
                industries = str(payload.get("industries", "")).strip()
                funding_stage = str(payload.get("funding_stage", "")).strip()
                if len(industries) > 250 or len(funding_stage) > 80:
                    self.send_json(400, {"error": "Industry or stage is too long"})
                    return

                amounts = []
                for field in ("min_ticket", "max_ticket"):
                    value = payload.get(field)
                    if value in (None, ""):
                        amounts.append(None)
                    elif isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                        amounts.append(value)
                    else:
                        self.send_json(400, {"error": "Investment amounts must be non-negative whole numbers"})
                        return
                minimum, maximum = amounts
                if minimum is not None and maximum is not None and minimum > maximum:
                    self.send_json(400, {"error": "Minimum investment cannot exceed maximum investment"})
                    return
                with closing(connect_database()) as connection, connection:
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
                        (user_id, industries, funding_stage, minimum, maximum),
                    )
                self.send_json(200, {"message": "Investor demand updated"})
                return

            if parsed.path == "/api/freelancer-status":
                if user[2] != "freelancer":
                    self.send_json(403, {"error": "Freelancer accounts only"})
                    return
                work_status = payload.get("work_status")
                skills = str(payload.get("skills", "")).strip()
                if not isinstance(work_status, str) or work_status not in {"available", "busy", "unavailable"}:
                    self.send_json(400, {"error": "Choose available, busy, or unavailable"})
                    return
                if len(skills) > 1000:
                    self.send_json(400, {"error": "Skills must be 1000 characters or fewer"})
                    return
                available_from = payload.get("available_from")
                if available_from in ("", None):
                    available_from = None
                elif not isinstance(available_from, str):
                    self.send_json(400, {"error": "Choose a valid available-from date"})
                    return
                else:
                    try:
                        if date.fromisoformat(available_from).isoformat() != available_from:
                            raise ValueError
                    except ValueError:
                        self.send_json(400, {"error": "Choose a valid available-from date"})
                        return
                hours_per_week = payload.get("hours_per_week")
                if hours_per_week in ("", None):
                    hours_per_week = None
                elif (
                    not isinstance(hours_per_week, int)
                    or isinstance(hours_per_week, bool)
                    or hours_per_week < 1
                    or hours_per_week > 80
                ):
                    self.send_json(400, {"error": "Weekly hours must be a whole number from 1 to 80"})
                    return
                with closing(connect_database()) as connection, connection:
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
                        (user_id, work_status, skills, available_from, hours_per_week),
                    )
                self.send_json(200, {"message": "Freelancer work status updated"})
                return

        if parsed.path == "/api/login":
            email = str(payload.get("email", "")).strip().lower()
            password = payload.get("password", "")
            if not EMAIL_PATTERN.fullmatch(email) or not isinstance(password, str):
                self.send_json(400, {"error": "Enter a valid email and password"})
                return

            with closing(connect_database()) as connection, connection:
                user = connection.execute(
                    "SELECT id, email, role, password_hash FROM users WHERE email = ?",
                    (email,),
                ).fetchone()
            if user is None:
                self.send_json(401, {"error": "Email or password is incorrect"})
                return

            try:
                scheme, iterations, salt_hex, expected_hash = user[3].split("$")
                if scheme != "pbkdf2_sha256":
                    raise ValueError("Unsupported password hash")
                actual_hash = hashlib.pbkdf2_hmac(
                    "sha256",
                    password.encode("utf-8"),
                    bytes.fromhex(salt_hex),
                    int(iterations),
                ).hex()
            except (ValueError, TypeError):
                self.send_json(500, {"error": "Could not verify account credentials"})
                return

            if not hmac.compare_digest(actual_hash, expected_hash):
                self.send_json(401, {"error": "Email or password is incorrect"})
                return

            self.send_response(200)
            self.create_session(user[0])
            body = json.dumps(
                {
                    "message": "Login successful",
                    "user": {"id": user[0], "email": user[1], "role": user[2]},
                }
            ).encode("utf-8")
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if parsed.path == "/api/logout":
            token = self.get_session_token()
            if token:
                token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
                with closing(connect_database()) as connection, connection:
                    connection.execute(
                        "DELETE FROM sessions WHERE token_hash = ?", (token_hash,)
                    )
            self.send_response(200)
            self.send_header(
                "Set-Cookie",
                "investra_session=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0",
            )
            body = json.dumps({"message": "Logged out"}).encode("utf-8")
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if parsed.path == "/api/register":
            role = str(payload.get("role", "")).strip().lower()
            email = str(payload.get("email", "")).strip().lower()
            password = payload.get("password", "")

            if not isinstance(password, str):
                self.send_json(400, {"error": "Password must be a string"})
                return
            if role not in VALID_ROLES:
                self.send_json(400, {"error": "Choose a valid account type"})
                return
            if not EMAIL_PATTERN.fullmatch(email):
                self.send_json(400, {"error": "Enter a valid email address"})
                return
            if len(password) < 8:
                self.send_json(400, {"error": "Password must be at least 8 characters"})
                return

            salt = secrets.token_bytes(16)
            password_hash = hashlib.pbkdf2_hmac(
                "sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS
            )
            stored_hash = (
                f"pbkdf2_sha256${PASSWORD_ITERATIONS}${salt.hex()}${password_hash.hex()}"
            )
            try:
                with closing(connect_database()) as connection, connection:
                    cursor = connection.execute(
                        "INSERT INTO users (email, password_hash, role) VALUES (?, ?, ?)",
                        (email, stored_hash, role),
                    )
                    user_id = cursor.lastrowid
            except sqlite3.IntegrityError:
                self.send_json(409, {"error": "An account with this email already exists"})
                return

            self.send_json(
                201,
                {"message": "Account created. You can now log in.", "user_id": user_id},
            )
            return

        if parsed.path == "/api/invitations":
            role = str(payload.get("role", "")).strip()
            email = str(payload.get("email", "")).strip()
            if not role or not email:
                self.send_json(400, {"error": "Role and email are required"})
                return
            with closing(connect_database()) as connection, connection:
                connection.execute("INSERT INTO invitations (role, email) VALUES (?, ?)", (role, email))
            self.send_json(201, {"message": "Invitation request saved"})
            return

        self.send_json(404, {"error": "Endpoint not found"})

    def log_message(self, format, *args):
        print("%s - %s" % (self.address_string(), format % args))


def get_lan_addresses():
    try:
        addresses = socket.gethostbyname_ex(socket.gethostname())[2]
    except socket.gaierror:
        return []
    lan_addresses = []
    for address in set(addresses):
        parsed_address = ipaddress.ip_address(address)
        if (
            parsed_address.is_private
            and not parsed_address.is_loopback
            and not parsed_address.is_link_local
        ):
            lan_addresses.append(address)
    return sorted(lan_addresses)


if __name__ == "__main__":
    with closing(connect_database()) as connection, connection:
        connection.executescript(
            (Path(__file__).resolve().parent / "schema.sql").read_text(
                encoding="utf-8"
            )
        )
        ensure_freelancer_profile_columns(connection)
    server = ThreadingHTTPServer(("0.0.0.0", 8000), InvestraHandler)
    print("Investra is running at http://127.0.0.1:8000")
    if ADMIN_EMAIL:
        print(f"Moderator tools are enabled for {ADMIN_EMAIL}")
    else:
        print(
            "Moderator tools are disabled. Set INVESTRA_ADMIN_EMAIL before starting "
            "the server to enable manual verification and report reviews."
        )
    addresses = get_lan_addresses()
    if addresses:
        for address in addresses:
            print(f"On your local network: http://{address}:8000")
    else:
        print("Find this computer's IPv4 address to connect from another device.")
    print("Use only on a trusted local network; this development server uses HTTP.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()
