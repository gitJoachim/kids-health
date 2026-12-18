"""Run with python tests/browser_smoke.py and Playwright Chromium installed."""
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen
from zoneinfo import ZoneInfo

from playwright.sync_api import expect, sync_playwright


def stamp(hours):
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat()


def action(page, name, **values):
    selector = f'button[data-action="{name}"]'
    for key, value in values.items():
        selector += f'[data-{key}="{value}"]'
    page.locator(selector).click()


def save(page):
    page.click('#entry-form [type=submit]')
    page.wait_for_selector('#entry-form', state="detached")


def exercise(browser, url):
    errors = []

    def phone():
        ctx = browser.new_context(base_url=url, viewport={"width": 390, "height": 844},
                                  is_mobile=True, has_touch=True, timezone_id="Europe/Berlin")
        page = ctx.new_page()
        page.set_default_timeout(6000)
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        return page

    first, second = phone(), phone()
    api = first.request

    def post(path, **data):
        response = api.post("/api/" + path, data=data)
        assert response.ok, response.text()
        return response.json()

    post("setup", pin="2468")
    a = post("kids", name="Alex", color="#257DE0")["id"]
    b = post("kids", name="Billie", color="#F47230")["id"]
    med = post("medicines", name="Example", unit="ml", min_interval_hours=4, max_per_24h=2)["id"]
    other = post("medicines", name="Other", unit="mg", default_amount=5)["id"]
    trackers = {t["key"]: t["id"] for t in api.get("/api/bootstrap").json()["trackers"]}
    for kid, amount, hours in [(a, 6, -5), (b, 2, -2)]:
        snapshot = api.get(f"/api/kids/{kid}/medicine-history").json()
        post("entries", kid_id=kid, tracker_id=trackers["medicine"], ts=stamp(hours),
             data={"medicine": med, "dose": amount}, history_revision=snapshot["revision"])
    fall = post("entries", kid_id=a, tracker_id=trackers["note"],
                ts="2025-10-26T01:30:45Z", data={"text": "Clock change"})
    assert second.request.post("/api/login", data={"pin": "2468"}).ok
    for page in [first, second]:
        page.goto("/")
        expect(page.locator(".med-when")).to_contain_text("6 ml")

    def medicine(page):
        action(page, "log", id=trackers["medicine"])
        action(page, "pick-med", v=med)
        expect(page.locator("#f-dose")).to_have_value("")

    # Delay Billie's response and return it after switching back to Alex.
    held = []
    first.route(f"**/api/kids/{b}/summary", lambda route: held.append(route))
    with first.expect_request(f"**/api/kids/{b}/summary"):
        action(first, "kid", id=b)
    expect(first.locator(".tile")).to_have_count(0)
    action(first, "kid", id=a)
    expect(first.locator(".med-when")).to_contain_text("6 ml")
    with first.expect_response(f"**/api/kids/{b}/summary"):
        held.pop().continue_()
    first.wait_for_load_state("networkidle")
    expect(first.locator(".med-when")).to_contain_text("6 ml")
    first.unroute(f"**/api/kids/{b}/summary")
    action(first, "kid", id=b)
    medicine(first)
    expect(first.locator("#dose-hint")).to_contain_text("2 ml")
    expect(first.locator("#med-notice")).to_contain_text("4 h gap")
    first.click('#entry-form [type=submit]')
    expect(first.locator(".form-error")).to_contain_text("Enter an amount")
    action(first, "close-sheet")
    action(first, "kid", id=a)
    print("Child switching, empty input, correct hint and gap warning passed", flush=True)

    medicine(first)
    action(first, "when", v="custom")
    ref = datetime.now(ZoneInfo("Europe/Berlin")) - timedelta(hours=3)
    first.fill("#f-when", ref.strftime("%Y-%m-%dT%H:%M"))
    expect(first.locator("#med-notice")).to_contain_text("4 h gap")
    action(first, "close-sheet")
    action(first, "edit", id=1)
    action(first, "pick-med", v=other)
    expect(first.locator("#f-dose")).to_have_value("")
    expect(first.locator('[data-unit="dose"]')).to_have_text("mg")
    action(first, "close-sheet")
    print("Backdated interval and medicine changes passed", flush=True)

    medicine(first)
    first.fill("#f-dose", "2,5")
    medicine(second)
    second.fill("#f-dose", "4")
    save(second)
    first.click('#entry-form [type=submit]')
    expect(first.locator(".form-error")).to_contain_text("history changed")
    expect(first.locator("#dose-hint")).to_contain_text("4 ml")
    expect(first.locator("#med-notice")).to_contain_text("3 doses")
    expect(first.locator("#f-dose")).to_have_value("2,5")
    action(first, "close-sheet")
    expect(first.locator(".med-when")).to_contain_text("4 ml", timeout=35000)
    print("Concurrent logging and automatic refresh passed", flush=True)

    for page in [first, second]:
        action(page, "edit", id=1)
    second.fill("#f-dose", "3")
    save(second)
    first.fill("#f-note", "Keep this draft")
    first.click('#entry-form [type=submit]')
    expect(first.locator(".form-error")).to_contain_text("another device")
    expect(first.locator("#f-note")).to_have_value("Keep this draft")
    action(first, "close-sheet")
    action(first, "refresh")
    expect(first.locator('[data-action="edit"][data-id="1"]')).to_contain_text("3 ml")

    action(first, "tab", v="timeline")
    action(first, "tl-range", v="all")
    action(first, "edit", id=fall["id"])
    expect(first.locator("#time-fold")).to_have_value("second")
    first.fill("#f-note", "Note only")
    save(first)
    rows = api.get(f"/api/entries?kid_id={a}").json()
    assert next(e["ts"] for e in rows if e["id"] == fall["id"]) == fall["ts"]
    first.route("**/api/bootstrap", lambda r: r.abort())
    action(first, "refresh")
    expect(first.locator(".sync-bar")).to_contain_text("Sync failed")
    first.unroute("**/api/bootstrap")
    action(first, "refresh")
    expect(first.locator(".sync-bar")).not_to_contain_text("Sync failed")
    assert not errors, errors
    print("Edit conflict, time preservation and sync recovery passed")


def main():
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        server = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--log-level", "warning"],
            cwd=Path(__file__).resolve().parents[1],
            env={**os.environ, "DATA_DIR": tmp, "APP_TZ": "Europe/Berlin", "RESET_PIN": "false"})
        try:
            for _ in range(100):
                try:
                    with urlopen(url + "/healthz", timeout=1):
                        break
                except OSError:
                    time.sleep(.1)
            else:
                raise RuntimeError("Server did not start")
            browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_BIN"))
            try:
                exercise(browser, url)
            finally:
                browser.close()
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    main()
