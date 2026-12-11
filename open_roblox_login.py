"""Open the Roblox login page in the project's Chromium browser."""

import os
from getpass import getpass
from io import BytesIO
from pathlib import Path
import re
import sys
import tempfile
import threading
import time


TEMP_DIR = Path(r"D:\Temp\Codex")
BROWSER_DIR = TEMP_DIR / "ms-playwright"
LOGIN_URL = "https://www.roblox.com/login"
DEFAULT_USERNAME = "moichoigamema0005"


def press_and_hold(page, hold_seconds=30):
    """Move to the visible challenge button, then hold the actual mouse button."""
    for frame in page.frames:
        button = frame.locator('[aria-label="Press and hold"]').first
        if not button.is_visible():
            continue
        button.hover(timeout=5000)
        box = button.bounding_box()
        if box:
            print(f"Mouse over challenge at ({box['x'] + box['width'] / 2:.0f}, "
                  f"{box['y'] + box['height'] / 2:.0f}).", flush=True)
        print(f"Holding challenge button for {hold_seconds}s...", flush=True)
        page.mouse.down()
        try:
            page.wait_for_timeout(hold_seconds * 1000)
        finally:
            page.mouse.up()
        return True
    return False


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    username = os.environ.get("ROBLOX_TEST_USERNAME") or input(
        f"Roblox username [{DEFAULT_USERNAME}]: "
    ).strip() or DEFAULT_USERNAME
    password = os.environ.get("ROBLOX_TEST_PASSWORD") or getpass("Roblox password: ")
    if not password:
        raise SystemExit("Password is required; Chromium was not opened.")
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    if not BROWSER_DIR.is_dir():
        raise SystemExit(f"Chromium not found: {BROWSER_DIR}")

    os.environ["TEMP"] = os.environ["TMP"] = str(TEMP_DIR)
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(BROWSER_DIR)
    tempfile.tempdir = str(TEMP_DIR)

    from playwright.sync_api import sync_playwright
    from playwright._impl._errors import TargetClosedError
    from PIL import Image
    import ocr_click as core

    with sync_playwright() as playwright:
        executable = Path(playwright.chromium.executable_path)
        if not executable.is_file():
            installed = sorted(BROWSER_DIR.glob("chromium-*/chrome-win64/chrome.exe"))
            if not installed:
                raise SystemExit(f"chrome.exe not found in {BROWSER_DIR}")
            executable = installed[-1]
        browser = playwright.chromium.launch(
            executable_path=str(executable), headless=False, args=["--incognito"]
        )
        try:
            context = browser.new_context()
            page = context.new_page()
            page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=60000)
            page.locator("#login-username").fill(username)
            page.locator("#login-password").fill(password)
            page.get_by_role("button", name=re.compile(r"^(?:Log In|Sign In)$", re.I)).click()
            print("Login submitted.", flush=True)
            time.sleep(3)
            latest_image = [page.screenshot()]
            result = {}
            page_closed = threading.Event()

            def capture_page(_):
                return Image.open(BytesIO(latest_image[0]))

            def check_human():
                try:
                    def human_log(message):
                        if "hãy nhấn giữ thủ công" in message:
                            message = "Phát hiện 'Press and hold' - Chromium sẽ nhấn giữ."
                        print(message, flush=True)

                    result["passed"] = core.wait_human_check(
                        human_log, {}, lambda _: 0 if page_closed.is_set() else 1,
                        capture_page,
                        core.read_lines, core.find_text, hold_tries=0,
                    )
                except Exception as exc:
                    result["error"] = exc

            worker = threading.Thread(target=check_human, daemon=True)
            worker.start()
            held = False
            while worker.is_alive() and not page.is_closed():
                try:
                    latest_image[0] = page.screenshot()
                    if not held and press_and_hold(page):
                        held = True
                        latest_image[0] = page.screenshot()
                except TargetClosedError:
                    page_closed.set()
                    print("Chromium page closed during the human check.", flush=True)
                    break
                worker.join(timeout=1)
            if page.is_closed():
                page_closed.set()
            if "error" in result:
                raise result["error"]
            print(f"Human check cleared: {result.get('passed', False)}", flush=True)
            if page.is_closed():
                return
            print(f"Opened: {page.url}")
            print("Close the Chromium window when finished.")
            page.wait_for_event("close", timeout=0)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
