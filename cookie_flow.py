"""BoneVN cookie retrieval and authenticated Chromium logout flow."""
import os
import sys
import tempfile

import bonevn_api
from playwright.sync_api import sync_playwright

from ocr_click import BASE_DIR, CONTROL

COOKIE_PATH = os.path.join(BASE_DIR, "accounts_cookies.txt")
CHROMIUM_PATH = (os.path.join(sys._MEIPASS, "ms-playwright")
                 if getattr(sys, "frozen", False)
                 else r"D:\Temp\Codex\ms-playwright")


def _cached_cookie(username):
    if not os.path.exists(COOKIE_PATH):
        return None
    with open(COOKIE_PATH, encoding="utf-8") as file:
        for line in file:
            name, separator, cookie = line.rstrip("\r\n").partition(":")
            if separator and name == username and cookie:
                return cookie
    return None


def get_cookie(username, password, log):
    cookie = _cached_cookie(username)
    if cookie:
        log(f"Dùng cookie đã lưu cho {username}.")
        return cookie
    if not username or not password:
        raise RuntimeError("Thiếu username hoặc password cho bước lấy cookie.")
    if not bonevn_api.has_key():
        raise RuntimeError("Chưa có BoneVN API key. Nhập key trong app trước khi chạy.")
    CONTROL.check()
    log(f"Đang gọi BoneVN getcookie cho {username}...")
    result = bonevn_api.get_cookies([f"{username}:{password}"], progress=log,
                                    should_cancel=lambda: CONTROL.stopped)
    if not result.ok:
        raise RuntimeError(f"BoneVN: {result.error}: {result.message}")
    cookie = result.cookies.get(f"{username}:{password}") or result.cookies.get(username)
    if not cookie:
        detail = result.failed.get(f"{username}:{password}") or result.failed.get(username) or "không có cookie"
        raise RuntimeError(f"BoneVN không trả cookie cho {username}: {detail}")
    with open(COOKIE_PATH, "a", encoding="utf-8") as file:
        file.write(f"{username}:{cookie}\n")
    log(f"Đã lưu cookie cho {username}.")
    return cookie


def logout_other_sessions(cookie, log):
    """Open an incognito Chromium session, log out other sessions, then close it."""
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = CHROMIUM_PATH
    if not getattr(sys, "frozen", False):
        os.environ["TEMP"] = os.environ["TMP"] = r"D:\Temp\Codex"
        tempfile.tempdir = r"D:\Temp\Codex"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=False, args=["--incognito"])
        try:
            context = browser.new_context()
            context.add_cookies([{"name": ".ROBLOSECURITY", "value": cookie,
                                  "domain": ".roblox.com", "path": "/",
                                  "httpOnly": True, "secure": True}])
            page = context.new_page()
            page.goto("https://www.roblox.com/my/account#!/security",
                      wait_until="domcontentloaded", timeout=60000)
            try:
                page.get_by_role("button", name="Decline All").click(timeout=3000)
            except Exception:
                pass
            button = page.get_by_role("button", name="Log Out of All Other Sessions")
            button.wait_for(state="visible", timeout=45000)
            CONTROL.check()
            button.click()
            confirm = page.get_by_role("button", name="Log Out", exact=True)
            confirm.click(timeout=10000)
            confirm.wait_for(state="hidden", timeout=15000)
            log("Đã xác nhận đăng xuất các phiên Roblox khác.")
        finally:
            browser.close()
            log("Đã đóng Chromium.")


def run(username, password, log):
    cookie = get_cookie(username, password, log)
    CONTROL.check()
    logout_other_sessions(cookie, log)
