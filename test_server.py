import hashlib
import http.client
import json
import sqlite3
import threading
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from backend import seed_dashboard, server


class DatabaseConnectionTests(unittest.TestCase):
    def test_existing_freelancer_profiles_get_new_availability_fields(self):
        connection = sqlite3.connect(":memory:")
        try:
            connection.execute(
                """CREATE TABLE freelancer_profiles (
                       user_id INTEGER PRIMARY KEY,
                       work_status TEXT NOT NULL,
                       skills TEXT NOT NULL
                   )"""
            )
            server.ensure_freelancer_profile_columns(connection)
            columns = {
                row[1]
                for row in connection.execute(
                    "PRAGMA table_info(freelancer_profiles)"
                )
            }
            self.assertIn("available_from", columns)
            self.assertIn("hours_per_week", columns)
        finally:
            connection.close()

    def test_connections_enforce_session_user_foreign_key(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            database_path = Path(temporary_directory) / "investra.sqlite3"
            schema_path = Path(__file__).resolve().parent / "schema.sql"
            with patch.object(server, "DB_PATH", database_path):
                with closing(server.connect_database()) as connection, connection:
                    connection.executescript(
                        schema_path.read_text(encoding="utf-8")
                    )

                with closing(server.connect_database()) as connection, connection:
                    self.assertEqual(
                        connection.execute("PRAGMA foreign_keys").fetchone()[0],
                        1,
                    )
                    with self.assertRaises(sqlite3.IntegrityError):
                        connection.execute(
                            """INSERT INTO sessions (token_hash, user_id, expires_at)
                               VALUES ('orphan', 999, 1)"""
                        )

                    cursor = connection.execute(
                        """INSERT INTO users (email, password_hash, role)
                           VALUES ('user@example.com', 'hash', 'freelancer')"""
                    )
                    connection.execute(
                        """INSERT INTO sessions (token_hash, user_id, expires_at)
                           VALUES ('valid-session', ?, 9999999999)""",
                        (cursor.lastrowid,),
                    )
                    connection.execute(
                        "DELETE FROM users WHERE id = ?", (cursor.lastrowid,)
                    )
                    self.assertEqual(
                        connection.execute(
                            "SELECT COUNT(*) FROM sessions"
                        ).fetchone()[0],
                        0,
                    )


class DashboardSeedTests(unittest.TestCase):
    def test_dashboard_seed_is_idempotent_and_creates_login_ready_accounts(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            database_path = Path(temporary_directory) / "dashboard.sqlite3"
            first = seed_dashboard.seed_dashboard_data(database_path)
            second = seed_dashboard.seed_dashboard_data(database_path)

            self.assertEqual(first, second)
            self.assertEqual(first["users"], 4)
            with closing(sqlite3.connect(database_path)) as connection, connection:
                self.assertEqual(
                    connection.execute("SELECT COUNT(*) FROM users").fetchone()[0],
                    4,
                )
                self.assertEqual(
                    connection.execute(
                        "SELECT COUNT(*) FROM connection_requests"
                    ).fetchone()[0],
                    4,
                )
                self.assertEqual(
                    connection.execute("SELECT COUNT(*) FROM meetings").fetchone()[0],
                    4,
                )
                self.assertEqual(
                    connection.execute(
                        """SELECT available_from, hours_per_week
                           FROM freelancer_profiles
                           JOIN users ON users.id = freelancer_profiles.user_id
                           WHERE users.email = ?""",
                        ("demo-freelancer-2@example.test",),
                    ).fetchone(),
                    ("2026-12-15", 10),
                )
                password_hash = connection.execute(
                    "SELECT password_hash FROM users WHERE email = ?",
                    ("demo-investor@example.test",),
                ).fetchone()[0]

            scheme, iterations, salt_hex, expected_hash = password_hash.split("$")
            actual_hash = hashlib.pbkdf2_hmac(
                "sha256",
                seed_dashboard.DEMO_PASSWORD.encode("utf-8"),
                bytes.fromhex(salt_hex),
                int(iterations),
            ).hex()
            self.assertEqual(scheme, "pbkdf2_sha256")
            self.assertEqual(actual_hash, expected_hash)


class DashboardApiTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temporary_directory.name) / "investra.sqlite3"
        self.database_patch = patch.object(server, "DB_PATH", self.database_path)
        self.database_patch.start()
        with closing(server.connect_database()) as connection, connection:
            connection.executescript(
                (Path(__file__).resolve().parent / "schema.sql").read_text(
                    encoding="utf-8"
                )
            )
            self.freelancer_id = self._create_user(
                connection, "freelancer@example.com", "freelancer", "freelancer-token"
            )
            self.investor_id = self._create_user(
                connection, "investor@example.com", "investor", "investor-token"
            )
            self.freelancer_two_id = self._create_user(
                connection,
                "freelancer-two@example.com",
                "freelancer",
                "freelancer-two-token",
            )
            self.startup_id = self._create_user(
                connection,
                "startup@example.com",
                "startup founder",
                "startup-token",
            )
            self.opportunity_id = connection.execute(
                """INSERT INTO opportunities
                   (title, category, industry, description, meta, location)
                   VALUES ('Climate startup', 'startups', 'Climate',
                           'Circular materials for cities', 'Seed · $100k', 'London')"""
            ).lastrowid
            connection.execute(
                """INSERT INTO freelancer_profiles
                   (user_id, work_status, skills, available_from, hours_per_week)
                   VALUES (?, 'available', 'Product design, user research', NULL, 25)""",
                (self.freelancer_id,),
            )
            connection.execute(
                """INSERT INTO freelancer_profiles
                   (user_id, work_status, skills, available_from, hours_per_week)
                   VALUES (?, 'busy', 'Full-stack engineering', '2030-01-15', 15)""",
                (self.freelancer_two_id,),
            )

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.InvestraHandler)
        self.server_thread = threading.Thread(target=self.httpd.serve_forever)
        self.server_thread.start()
        self.port = self.httpd.server_address[1]

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.server_thread.join()
        self.database_patch.stop()
        self.temporary_directory.cleanup()

    @staticmethod
    def _create_user(connection, email, role, token):
        cursor = connection.execute(
            "INSERT INTO users (email, password_hash, role) VALUES (?, 'hash', ?)",
            (email, role),
        )
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        connection.execute(
            """INSERT INTO sessions (token_hash, user_id, expires_at)
               VALUES (?, ?, ?)""",
            (token_hash, cursor.lastrowid, int(time.time()) + 3600),
        )
        return cursor.lastrowid

    def request(self, method, path, payload=None, token=None):
        headers = {}
        body = None
        if payload is not None:
            body = json.dumps(payload)
            headers["Content-Type"] = "application/json"
        if token:
            headers["Cookie"] = f"investra_session={token}"
        connection = http.client.HTTPConnection("127.0.0.1", self.port)
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        result = json.loads(response.read().decode("utf-8"))
        status = response.status
        connection.close()
        return status, result

    def test_account_registration_and_login_succeed(self):
        credentials = {
            "role": "freelancer",
            "email": "new-user@example.com",
            "password": "correct-horse-battery",
        }
        status, result = self.request("POST", "/api/register", credentials)
        self.assertEqual(status, 201)
        self.assertIn("user_id", result)

        status, result = self.request(
            "POST",
            "/api/login",
            {"email": credentials["email"], "password": credentials["password"]},
        )
        self.assertEqual(status, 200)
        self.assertEqual(result["user"]["email"], credentials["email"])

    def test_static_server_does_not_expose_backend_or_database_files(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.port)
        connection.request("GET", "/login.html")
        response = connection.getresponse()
        self.assertEqual(response.status, 200)
        self.assertIn("text/html", response.getheader("Content-Type"))
        response.read()

        for path in ("/investra.db", "/backend/server.py", "/backend/schema.sql"):
            with self.subTest(path=path):
                connection.request("GET", path)
                response = connection.getresponse()
                self.assertEqual(response.status, 404)
                response.read()
        connection.close()

    def test_profiles_can_be_saved_and_discovered(self):
        status, result = self.request(
            "POST",
            "/api/profile",
            {
                "display_name": "Avery Designer",
                "organization": "Studio North",
                "bio": "Designing useful climate products.",
                "location": "London",
                "website": "https://example.com",
                "linkedin": "",
                "skills": "Product design, research",
                "industries": "Climate",
            },
            "freelancer-token",
        )
        self.assertEqual(status, 200)

        status, result = self.request("GET", "/api/profile", token="freelancer-token")
        self.assertEqual(status, 200)
        self.assertEqual(result["profile"]["display_name"], "Avery Designer")

        status, profiles = self.request(
            "GET", "/api/profiles?role=freelancer&q=climate", token="investor-token"
        )
        self.assertEqual(status, 200)
        self.assertEqual([profile["user_id"] for profile in profiles], [self.freelancer_id])
        self.assertEqual(profiles[0]["verification_status"], "unverified")

        status, recommendations = self.request(
            "GET", "/api/recommendations", token="freelancer-token"
        )
        self.assertEqual(status, 200)
        self.assertEqual(recommendations[0]["id"], self.opportunity_id)
        self.assertIn("climate", recommendations[0]["match_reason"].lower())

    def test_saved_opportunities_are_private_and_can_be_removed(self):
        status, result = self.request(
            "POST",
            "/api/saved-opportunities",
            {"opportunity_id": self.opportunity_id},
            "investor-token",
        )
        self.assertEqual(status, 200)
        self.assertTrue(result["saved"])

        status, saved = self.request(
            "GET", "/api/saved-opportunities", token="investor-token"
        )
        self.assertEqual(status, 200)
        self.assertEqual([item["id"] for item in saved], [self.opportunity_id])

        status, other_saved = self.request(
            "GET", "/api/saved-opportunities", token="freelancer-token"
        )
        self.assertEqual(status, 200)
        self.assertEqual(other_saved, [])

        status, opportunities = self.request(
            "GET", "/api/opportunities", token="investor-token"
        )
        self.assertEqual(status, 200)
        self.assertTrue(opportunities[0]["is_saved"])

        status, result = self.request(
            "POST",
            "/api/saved-opportunities/remove",
            {"opportunity_id": self.opportunity_id},
            "investor-token",
        )
        self.assertEqual(status, 200)
        self.assertFalse(result["saved"])

    def test_opportunities_support_search_location_and_stage_filters(self):
        status, results = self.request(
            "GET",
            "/api/opportunities?category=startups&q=circular&location=London&stage=seed",
        )
        self.assertEqual(status, 200)
        self.assertEqual([item["id"] for item in results], [self.opportunity_id])

        status, results = self.request(
            "GET", "/api/opportunities?category=startups&location=Tokyo"
        )
        self.assertEqual(status, 200)
        self.assertEqual(results, [])

        status, results = self.request(
            "GET",
            "/api/opportunities?category=startups&min_budget=100000&currency=USD",
        )
        self.assertEqual(status, 200)
        self.assertEqual([item["id"] for item in results], [self.opportunity_id])

        status, results = self.request(
            "GET",
            "/api/opportunities?category=startups&min_budget=100001&currency=USD",
        )
        self.assertEqual(status, 200)
        self.assertEqual(results, [])

    def test_messages_are_limited_to_accepted_connections(self):
        status, result = self.request(
            "POST",
            "/api/messages",
            {"recipient_id": self.investor_id, "message": "Hello"},
            "freelancer-token",
        )
        self.assertEqual(status, 403)

        status, created = self.request(
            "POST",
            "/api/requests",
            {
                "email": "investor@example.com",
                "title": "Connect",
                "message": "Let’s talk.",
            },
            "freelancer-token",
        )
        self.assertEqual(status, 201)
        status, _ = self.request(
            "POST",
            "/api/requests/status",
            {"request_id": created["id"], "status": "accepted"},
            "investor-token",
        )
        self.assertEqual(status, 200)

        status, created = self.request(
            "POST",
            "/api/messages",
            {"recipient_id": self.investor_id, "message": "Hello"},
            "freelancer-token",
        )
        self.assertEqual(status, 201)

        status, messages = self.request(
            "GET",
            f"/api/messages?with={self.investor_id}",
            token="freelancer-token",
        )
        self.assertEqual(status, 200)
        self.assertEqual(messages[0]["id"], created["id"])
        self.assertEqual(messages[0]["message"], "Hello")

        status, notifications = self.request(
            "GET", "/api/notifications", token="investor-token"
        )
        self.assertEqual(status, 200)
        self.assertGreaterEqual(notifications["unread_count"], 2)

        status, messages = self.request(
            "GET",
            f"/api/messages?with={self.freelancer_id}",
            token="investor-token",
        )
        self.assertEqual(status, 200)
        self.assertIsNotNone(messages[0]["read_at"])

    def test_verification_reports_and_moderation_require_moderator(self):
        status, result = self.request(
            "POST",
            "/api/verification",
            {"note": "I run the listed design practice."},
            "freelancer-token",
        )
        self.assertEqual(status, 201)
        request_id = result["id"]

        status, result = self.request(
            "GET", "/api/admin/moderation", token="investor-token"
        )
        self.assertEqual(status, 403)

        with patch.object(server, "ADMIN_EMAIL", "investor@example.com"):
            status, queue = self.request(
                "GET", "/api/admin/moderation", token="investor-token"
            )
            self.assertEqual(status, 200)
            self.assertEqual(queue["verifications"][0]["id"], request_id)

            status, result = self.request(
                "POST",
                "/api/admin/moderation",
                {
                    "kind": "verification",
                    "request_id": request_id,
                    "decision": [],
                },
                "investor-token",
            )
            self.assertEqual(status, 400)

            status, result = self.request(
                "POST",
                "/api/admin/moderation",
                {
                    "kind": "verification",
                    "request_id": request_id,
                    "decision": "approved",
                },
                "investor-token",
            )
            self.assertEqual(status, 200)

            status, result = self.request(
                "POST",
                "/api/reports",
                {
                    "reported_user_id": self.investor_id,
                    "reason": "This profile appears to contain misleading information.",
                },
                "freelancer-token",
            )
            self.assertEqual(status, 201)
            report_id = result["id"]
            status, queue = self.request(
                "GET", "/api/admin/moderation", token="investor-token"
            )
            self.assertEqual(queue["reports"][0]["id"], report_id)
            status, result = self.request(
                "POST",
                "/api/admin/moderation",
                {
                    "kind": "report",
                    "report_id": report_id,
                    "decision": "dismissed",
                },
                "investor-token",
            )
            self.assertEqual(status, 200)

        status, profile = self.request(
            "GET", "/api/profile", token="freelancer-token"
        )
        self.assertEqual(profile["profile"]["verification_status"], "verified")

    def test_startup_deal_room_details_require_an_accepted_connection(self):
        status, result = self.request(
            "POST",
            "/api/deal-rooms",
            {
                "public_summary": "Building lower-carbon building materials.",
                "business_model": "B2B materials contracts.",
                "traction": "Three pilot customers.",
                "funding_stage": "Seed",
                "funding_goal": "$500k",
            },
            "startup-token",
        )
        self.assertEqual(status, 200)

        status, rooms = self.request("GET", "/api/deal-rooms", token="investor-token")
        self.assertEqual(status, 200)
        self.assertNotIn("business_model", rooms[0])

        status, created = self.request(
            "POST",
            "/api/requests",
            {
                "email": "startup@example.com",
                "title": "Startup introduction",
                "message": "I would like to learn about your business.",
            },
            "investor-token",
        )
        self.assertEqual(status, 201)
        status, _ = self.request(
            "POST",
            "/api/requests/status",
            {"request_id": created["id"], "status": "accepted"},
            "startup-token",
        )
        self.assertEqual(status, 200)

        status, rooms = self.request("GET", "/api/deal-rooms", token="investor-token")
        self.assertEqual(status, 200)
        self.assertEqual(rooms[0]["business_model"], "B2B materials contracts.")

    def test_dashboard_requires_an_authenticated_session(self):
        status, result = self.request("GET", "/api/dashboard")
        self.assertEqual(status, 401)
        self.assertEqual(result["error"], "Not logged in")

    def test_freelancer_directory_filters_skills_and_availability(self):
        status, profiles = self.request(
            "GET",
            "/api/freelancers?keyword=product%2Cresearch&status=available",
            token="investor-token",
        )
        self.assertEqual(status, 200)
        self.assertEqual(len(profiles), 1)
        self.assertEqual(profiles[0]["email"], "freelancer@example.com")
        self.assertEqual(profiles[0]["work_status"], "available")

        status, profiles = self.request(
            "GET", "/api/freelancers?status=busy", token="investor-token"
        )
        self.assertEqual(status, 200)
        self.assertEqual([profile["email"] for profile in profiles], ["freelancer-two@example.com"])

    def test_freelancer_directory_rejects_invalid_availability(self):
        status, result = self.request(
            "GET", "/api/freelancers?status=unknown", token="investor-token"
        )
        self.assertEqual(status, 400)
        self.assertIn("availability", result["error"])

    def test_freelancer_directory_filters_start_date_and_weekly_capacity(self):
        status, profiles = self.request(
            "GET",
            "/api/freelancers?available_by=2030-01-10&min_hours=20",
            token="investor-token",
        )
        self.assertEqual(status, 200)
        self.assertEqual([profile["email"] for profile in profiles], ["freelancer@example.com"])
        self.assertEqual(profiles[0]["hours_per_week"], 25)

        status, profiles = self.request(
            "GET",
            "/api/freelancers?available_by=2030-01-20&min_hours=10",
            token="investor-token",
        )
        self.assertEqual(status, 200)
        self.assertEqual(len(profiles), 2)
        self.assertEqual(profiles[1]["available_from"], "2030-01-15")

    def test_freelancer_directory_rejects_invalid_capacity_or_date(self):
        for query in (
            "min_hours=0",
            "min_hours=81",
            "min_hours=lots",
            "available_by=not-a-date",
            "available_by=2030-1-2",
        ):
            with self.subTest(query=query):
                status, result = self.request(
                    "GET", f"/api/freelancers?{query}", token="investor-token"
                )
                self.assertEqual(status, 400)
                self.assertIn("error", result)

    def test_freelancer_directory_requires_login(self):
        status, result = self.request("GET", "/api/freelancers")
        self.assertEqual(status, 401)
        self.assertIn("Log in", result["error"])

    def test_freelancers_do_not_see_their_own_directory_card(self):
        status, profiles = self.request(
            "GET", "/api/freelancers", token="freelancer-token"
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            [profile["email"] for profile in profiles],
            ["freelancer-two@example.com"],
        )

    def test_request_status_can_only_be_changed_by_recipient(self):
        status, created = self.request(
            "POST",
            "/api/requests",
            {
                "email": "investor@example.com",
                "title": "Explore a seed investment",
                "message": "Would love to share our deck.",
            },
            "freelancer-token",
        )
        self.assertEqual(status, 201)

        status, result = self.request(
            "POST",
            "/api/requests/status",
            {"request_id": created["id"], "status": "accepted"},
            "freelancer-token",
        )
        self.assertEqual(status, 404)

        status, result = self.request(
            "POST",
            "/api/requests/status",
            {"request_id": created["id"], "status": "accepted"},
            "investor-token",
        )
        self.assertEqual(status, 200)
        self.assertEqual(result["status"], "accepted")

    def test_meeting_proposals_are_visible_to_both_accounts(self):
        status, created = self.request(
            "POST",
            "/api/meetings",
            {
                "email": "investor@example.com",
                "purpose": "Introductory call",
                "scheduled_at": "2030-01-02T10:30",
            },
            "freelancer-token",
        )
        self.assertEqual(status, 201)

        status, dashboard = self.request(
            "GET", "/api/dashboard", token="investor-token"
        )
        self.assertEqual(status, 200)
        self.assertEqual(dashboard["meetings"][0]["id"], created["id"])
        self.assertEqual(dashboard["meetings"][0]["status"], "pending")

        status, _ = self.request(
            "POST",
            "/api/meetings/status",
            {"meeting_id": created["id"], "status": "accepted"},
            "freelancer-token",
        )
        self.assertEqual(status, 404)
        status, result = self.request(
            "POST",
            "/api/meetings/status",
            {"meeting_id": created["id"], "status": "accepted"},
            "investor-token",
        )
        self.assertEqual(status, 200)
        self.assertEqual(result["status"], "accepted")

    def test_role_profiles_are_restricted_to_matching_accounts(self):
        status, _ = self.request(
            "POST",
            "/api/investor-demand",
            {
                "industries": "Climate",
                "funding_stage": "Seed",
                "min_ticket": 10000,
                "max_ticket": 50000,
            },
            "investor-token",
        )
        self.assertEqual(status, 200)

        status, result = self.request(
            "POST",
            "/api/freelancer-status",
            {
                "work_status": "available",
                "available_from": "2030-02-01",
                "hours_per_week": 32,
                "skills": "Product design",
            },
            "freelancer-token",
        )
        self.assertEqual(status, 200)

        status, dashboard = self.request(
            "GET", "/api/dashboard", token="freelancer-token"
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            dashboard["my_freelancer_profile"]["available_from"], "2030-02-01"
        )
        self.assertEqual(dashboard["my_freelancer_profile"]["hours_per_week"], 32)

        for invalid_profile in (
            {"work_status": "available", "available_from": "next week"},
            {"work_status": "available", "hours_per_week": 0},
            {"work_status": "available", "hours_per_week": 81},
        ):
            with self.subTest(profile=invalid_profile):
                status, result = self.request(
                    "POST",
                    "/api/freelancer-status",
                    invalid_profile,
                    "freelancer-token",
                )
                self.assertEqual(status, 400)
                self.assertIn("error", result)

        status, result = self.request(
            "POST",
            "/api/investor-demand",
            {"industries": "Health"},
            "freelancer-token",
        )
        self.assertEqual(status, 403)

        status, result = self.request(
            "POST",
            "/api/freelancer-status",
            {"work_status": "available", "skills": "Product design"},
            "freelancer-token",
        )
        self.assertEqual(status, 200)


if __name__ == "__main__":
    unittest.main()
