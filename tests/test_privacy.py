"""Kids Health Log privacy. In-process regression tests with temporary data only."""
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import auth, db, main


class LocalCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, {"RESET_PIN": "false"}))
        self.enterContext(patch.multiple(db, DATA_DIR=tmp.name, DB_PATH=str(self.directory / "fixture.db")))
        self.client = self.enterContext(TestClient(main.app, base_url="https://testserver"))

    def setup_pin(self):
        response = self.client.post("/api/setup", json={"pin": "246810"})
        self.assertEqual(response.status_code, 200)
        return response

    def add_sample(self):
        self.setup_pin()
        response = self.client.post("/api/kids", json={"name": "Example", "color": "#257DE0"})
        self.assertEqual(response.status_code, 200)
        child = response.json()["id"]
        tracker = next(t["id"] for t in self.client.get("/api/bootstrap").json()["trackers"]
                       if t["key"] == "temperature")
        entry = dict(kid_id=child, tracker_id=tracker, ts=datetime.now(timezone.utc).isoformat(),
                     data={"temp": 37.2}, note="Synthetic fixture")
        self.assertEqual(self.client.post("/api/entries", json=entry).status_code, 200)
        return entry


class ReleaseTests(LocalCase):
    def test_api_access_contract(self):
        public = {("GET", "/api/status"), ("POST", "/api/setup"),
                  ("POST", "/api/login"), ("POST", "/api/logout")}
        declared = set()
        for route in main.app.routes:
            if route.path.startswith("/api/"):
                if not any(d.call is main.require_auth for d in route.dependant.dependencies):
                    declared.update((method, route.path) for method in route.methods)
        self.assertEqual(declared, public)

    def test_public_status_reports_state_only(self):
        self.add_sample()
        with TestClient(main.app) as guest:
            self.assertEqual(guest.get("/healthz").json(), {"ok": True})
            self.assertEqual(guest.get("/api/status").json(), {
                "authed": False, "setup_needed": False, "version": main.APP_VERSION})

    def test_private_views_and_exports_require_login(self):
        entry = self.add_sample()
        kid = entry["kid_id"]
        with TestClient(main.app) as guest:
            for path in ["/api/bootstrap", f"/api/entries?kid_id={kid}", f"/api/kids/{kid}/summary",
                         f"/api/kids/{kid}/medicine-history", "/api/export.csv", f"/api/export.pdf?kid_id={kid}"]:
                with self.subTest(path=path):
                    response = guest.get(path)
                    self.assertEqual(response.status_code, 401)
                    self.assertEqual(response.json(), {"error": "Not logged in"})

    def test_setup_once(self):
        self.setup_pin()
        self.assertEqual(self.client.post("/api/setup", json={"pin": "246810"}).status_code, 409)

    def test_salted_pin_storage(self):
        self.setup_pin()
        with closing(db.connect()) as conn:
            self.assertEqual(len(bytes.fromhex(db.get_setting(conn, "pin_salt"))), 16)
            self.assertNotEqual(db.get_setting(conn, "pin_hash"), "246810")
            self.assertTrue(auth.check_pin(conn, "246810"))

    def test_cookie_limited_to_host_and_http_api(self):
        response = self.setup_pin()
        value = response.headers["set-cookie"].lower()
        self.assertIn("httponly", value)
        self.assertIn("samesite=lax", value)
        self.assertNotIn("domain=", value)

    def test_logout_clears_client(self):
        self.setup_pin()
        self.assertEqual(self.client.post("/api/logout").status_code, 200)
        self.assertNotIn(auth.COOKIE_NAME, self.client.cookies)
        self.assertFalse(self.client.get("/api/status").json()["authed"])

    def test_pin_rotation_signs_out_second_client(self):
        self.setup_pin()
        with TestClient(main.app, base_url="https://testserver") as other:
            self.assertEqual(other.post("/api/login", json={"pin": "246810"}).status_code, 200)
            self.assertEqual(other.get("/api/bootstrap").status_code, 200)
            self.assertEqual(self.client.post("/api/pin", json={"old":"246810", "new":"135790"}).status_code, 200)
            self.assertEqual(other.get("/api/bootstrap").status_code, 401)
            self.assertTrue(self.client.get("/api/status").json()["authed"])

    def test_expiry_boundary(self):
        self.setup_pin()
        with closing(db.connect()) as conn, patch.object(auth, "time") as clock:
            clock.time.return_value = 1000000000
            token = auth.make_token(conn)
            clock.time.return_value += auth.COOKIE_MAX_AGE - 1
            self.assertTrue(auth.token_valid(conn, token))
            clock.time.return_value += 1
            self.assertFalse(auth.token_valid(conn, token))

    def test_invalid_measurement_does_not_change_log(self):
        entry = self.add_sample()
        for value in ["not recorded", 45]:
            self.assertEqual(self.client.post("/api/entries", json={**entry, "data": {"temp": value}}).status_code, 400)
        self.assertEqual(len(self.client.get("/api/entries", params={"kid_id": entry["kid_id"]}).json()), 1)

    def test_profile_validation(self):
        self.setup_pin()
        for name in [" ", "X" * 41]:
            self.assertEqual(self.client.post("/api/kids", json={"name": name, "color": "#257DE0"}).status_code, 400)
        self.assertEqual(self.client.get("/api/bootstrap").json()["kids"], [])

    def test_snapshot_restores_data_and_pin(self):
        self.add_sample()
        target = self.directory / "copy.db"
        with closing(db.connect()) as live, closing(sqlite3.connect(target)) as backup:
            self.assertEqual(live.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            live.backup(backup)
        with patch.object(db, "DB_PATH", str(target)), closing(db.connect()) as restored:
            self.assertEqual(restored.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(restored.execute("SELECT note FROM entries").fetchone()[0], "Synthetic fixture")
            self.assertTrue(auth.check_pin(restored, "246810"))


if __name__ == "__main__":
    unittest.main()
