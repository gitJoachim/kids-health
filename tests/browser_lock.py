"""Run from the root of a clean Kids Health Log checkout. Uses local fixtures only."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen
from playwright.sync_api import sync_playwright, expect


def exercise(browser, url):
    page = browser.new_page(viewport={"width":390, "height":844}, is_mobile=True, has_touch=True)
    page.set_default_timeout(6000)
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("console", lambda msg: errors.append("CSP warning") if "content security policy" in msg.text.lower() else None)
    page.goto(url)
    page.fill("#pin1", "246810")
    page.fill("#pin2", "246810")
    page.click("#setup-form button")
    page.wait_for_selector("#kid-form")
    assert page.request.post(url + "/api/kids", data={"name":"FictionalSample","color":"#257DE0"}).ok
    page.reload()
    page.click('[data-action="tab"][data-v="settings"]')
    expect(page.locator("body")).to_contain_text("FictionalSample")
    assert set(page.evaluate("Object.keys(localStorage)")).issubset({"kh.kid", "kh.view"})
    page.context.set_offline(True)
    page.click('[data-action="logout"]')
    expect(page.get_by_role("alert")).to_contain_text("session may still be open")
    expect(page.locator("body")).not_to_contain_text("FictionalSample")
    page.context.set_offline(False)
    print("Offline screen hides records and offers retry")
    page.click('[data-action="logout"]')
    expect(page.locator("#login-form")).to_be_visible()
    page.reload()
    expect(page.locator("#login-form")).to_be_visible()
    expect(page.locator("body")).not_to_contain_text("FictionalSample")
    assert not errors, errors
    print("Setup, preferences, lock and reload passed with no page or CSP errors")


def main():
    if not Path("app/main.py").is_file():
        raise SystemExit("Run from the repository root")
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        with tempfile.TemporaryFile() as logs:
            server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--app-dir", str(Path.cwd()),
                                       "--host", "127.0.0.1", "--port", str(port), "--no-server-header"],
                env={**os.environ, "DATA_DIR":tmp,"RESET_PIN":"false","COOKIE_SECURE":"false"},
                stdout=logs,stderr=logs)
            try:
                for _ in range(80):
                    if server.poll() is not None:
                        raise RuntimeError("Temporary server stopped")
                    try:
                        with urlopen(url + "/healthz", timeout=1):
                            break
                    except OSError:
                        time.sleep(.1)
                else:
                    raise RuntimeError("Server startup timed out")
                browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_BIN"))
                try:
                    exercise(browser, url)
                finally:
                    browser.close()
            finally:
                server.terminate()
                server.wait(timeout=10)
            logs.seek(0)
            output = logs.read()
            assert b"/api/setup" in output and b"/api/logout" in output
            assert b"FictionalSample" not in output and b"246810" not in output and b"kh_session=" not in output
            print("Sample Uvicorn logs contained routes without the fixture name, PIN or session cookie")


if __name__ == "__main__":
    main()
