"""Additional expectations for the default session policy with its default 30-day setting."""
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from app import main, auth
from test_privacy import LocalCase


class HardenedPolicy(LocalCase):
    def test_api_report_and_error_cache_policy(self):
        entry = self.add_sample()
        for path in ["/", "/api/status", "/api/bootstrap", "/api/export.csv",
                     f"/api/export.pdf?kid_id={entry['kid_id']}"]:
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers.get("cache-control"), "no-store")
        self.client.post("/api/logout")
        response = self.client.get("/api/bootstrap")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.headers.get("cache-control"), "no-store")

    def test_html_policy(self):
        headers = self.client.get("/").headers
        csp = headers.get("content-security-policy", "")
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertIn("script-src 'self'", csp)
        self.assertEqual(headers.get("referrer-policy"), "no-referrer")
        self.assertEqual(headers.get("x-content-type-options"), "nosniff")

    def test_https_cookie_on_setup_login_pin_change_and_logout(self):
        def check(response):
            self.assertEqual(response.status_code, 200)
            self.assertIn("secure", [s.strip().lower() for s in response.headers["set-cookie"].split(";")])
        check(self.setup_pin())
        check(self.client.post("/api/logout"))
        check(self.client.post("/api/login", json={"pin": "246810"}))
        check(self.client.post("/api/pin", json={"old": "246810", "new": "864209"}))

    def test_explicit_proxy_cookie_setting(self):
        with patch.dict(os.environ, {"COOKIE_SECURE": "true"}), TestClient(main.app, base_url="http://testserver") as upstream:
            response = upstream.post("/api/setup", json={"pin":"246810"})
            self.assertEqual(response.status_code, 200)
            self.assertIn("secure", [s.strip().lower() for s in response.headers["set-cookie"].split(";")])

    def test_thirty_day_default(self):
        self.assertEqual(auth.COOKIE_MAX_AGE, 30 * 86400)
        self.assertIn("Max-Age=2592000", self.setup_pin().headers["set-cookie"])


if __name__ == "__main__":
    unittest.main()
