"""Regression tests. Each test uses a temporary database, never the configured data directory."""
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import db, fmt, pdf
from app.main import app


def timestamp(hours=0):
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


class RecordTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.multiple(db, DATA_DIR=tmp.name, DB_PATH=os.path.join(tmp.name, "test.db")))
        self.client = self.enterContext(TestClient(app))
        self.post("setup", pin="2468")
        self.kid = self.post("kids", name="माया", color="#257DE0")["id"]
        self.other = self.post("kids", name="Billie", color="#F47230")["id"]
        self.med = self.post("medicines", name="Example", unit="ml")
        self.trackers = {t["key"]: t["id"] for t in self.bootstrap()["trackers"]}

    def post(self, path, **data):
        res = self.client.post("/api/" + path, json=data)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def bootstrap(self):
        return self.client.get("/api/bootstrap").json()

    def history(self, kid=None):
        return self.client.get(f"/api/kids/{kid or self.kid}/medicine-history").json()

    def dose(self, amount=2.5):
        return dict(kid_id=self.kid, tracker_id=self.trackers["medicine"], ts=timestamp(-1),
                    data={"medicine": self.med["id"], "dose": amount},
                    history_revision=self.history()["revision"])

    def test_separate_children_and_stale_medicine_forms(self):
        old = self.dose()
        self.post("entries", **old)
        self.assertEqual(self.history(self.other)["events"], [])
        self.assertEqual(self.client.post("/api/entries", json=old).status_code, 409)
        self.assertEqual(len(self.history()["events"]), 1)
        data = self.dose()
        data["kid_id"] = self.other
        self.assertEqual(self.client.post("/api/entries", json=data).status_code, 409)

    def test_medicine_settings_change_requires_review(self):
        old = self.dose()
        path = f"/api/medicines/{self.med['id']}"
        self.assertEqual(self.client.put(path, json={**self.med, "min_interval_hours": 6}).status_code, 200)
        self.assertEqual(self.client.post("/api/entries", json=old).status_code, 409)

    def test_simultaneous_writes_only_one_wins(self):
        data = self.dose()
        with ThreadPoolExecutor(max_workers=2) as pool:
            codes = list(pool.map(lambda _: self.client.post("/api/entries", json=data).status_code, range(2)))
        self.assertEqual(sorted(codes), [200, 409])

    def test_stale_note_or_delete_cannot_replace_a_correction(self):
        entry = self.post("entries", **self.dose())
        path = f"/api/entries/{entry['id']}"
        changed = self.client.put(path, json={**self.dose(3), "revision": entry["revision"]})
        self.assertEqual(changed.status_code, 200)
        self.assertNotEqual(changed.json()["revision"], entry["revision"])
        stale = {**entry, "note": "from other device", "history_revision": self.history()["revision"]}
        self.assertEqual(self.client.put(path, json=stale).status_code, 409)
        self.assertEqual(self.client.delete(path, params={"revision": entry["revision"]}).status_code, 409)
        self.assertEqual(self.history()["events"][0]["dose"], 3)
        self.assertEqual(self.client.delete(path, params={"revision": changed.json()["revision"]}).status_code, 200)

    def test_used_medicine_keeps_its_unit(self):
        self.post("entries", **self.dose())
        self.assertTrue(self.bootstrap()["medicines"][0]["used"])
        path = f"/api/medicines/{self.med['id']}"
        self.assertEqual(self.client.put(path, json={**self.med, "unit": "mg"}).status_code, 409)
        self.assertEqual(self.client.put(path, json={**self.med, "hidden": True}).status_code, 200)
        self.assertIn("2,5 ml", self.client.get("/api/export.csv").text)

    def test_entry_future_rejected_but_report_end_accepted(self):
        future = timestamp(2)
        data = {**self.dose(), "ts": future}
        self.assertEqual(self.client.post("/api/entries", json=data).status_code, 400)
        self.assertEqual(self.client.get("/api/export.csv", params={"end": future}).status_code, 200)
        self.assertFalse(self.client.get(f"/api/kids/{self.kid}/summary").json()["medicines"])

    def test_used_field_keeps_its_type_and_legacy_text_exports(self):
        t = self.post("trackers", name="Nap", fields=[{"type": "text", "label": "Duration"}])
        f = t["fields"][0]
        entry = self.post("entries", kid_id=self.kid, tracker_id=t["id"], ts=timestamp(),
                          data={f["id"]: "Two hours"})
        retyped = {**t, "fields": [{**f, "type": "number"}]}
        self.assertEqual(self.client.put(f"/api/trackers/{t['id']}", json=retyped).status_code, 409)
        self.assertIn("Two hours", fmt.describe(entry, retyped, {}))
        self.assertIn("Two hours", self.client.get("/api/export.csv").text)

    def test_partial_total_unknown_amount_and_unicode_name(self):
        self.post("entries", **self.dose())
        unknown = self.dose(None)
        self.assertEqual(self.client.post("/api/entries", json=unknown).status_code, 400)
        self.post("entries", **unknown, amount_unknown=True)
        params = {"kid_id": self.kid}
        csv = self.client.get("/api/export.csv", params=params)
        self.assertIn("माया", csv.text)
        self.assertIn("amount unknown", csv.text)
        with patch.object(pdf, "Paragraph", wraps=pdf.Paragraph) as paragraph:
            res = self.client.get("/api/export.pdf", params=params)
            self.assertTrue(res.content.startswith(b"%PDF"))
            self.assertIn("Incomplete (1 unknown)", [call.args[0] for call in paragraph.call_args_list])
        for response in (csv, res):
            self.assertTrue(response.headers["content-disposition"].isascii())
