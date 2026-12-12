"""BoneVN cookie retrieval and authenticated Chromium logout flow."""
import os
import re
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import bonevn_api
from playwright.sync_api import sync_playwright

from ocr_click import BASE_DIR, CONTROL

COOKIE_PATH = os.path.join(BASE_DIR, "accounts_cookies.txt")
BYPASS_COOKIE_PATH = os.path.join(BASE_DIR, "accounts_bypass_cookies.txt")
CHROMIUM_PATH = (os.path.join(sys._MEIPASS, "ms-playwright")
                 if getattr(sys, "frozen", False)
                 else r"D:\Temp\Codex\ms-playwright")


def chromium_launch_kwargs(playwright):
    """Use the bundled Chromium even if Playwright expects another revision."""
    expected = Path(playwright.chromium.executable_path)
    if expected.is_file():
        return {}
    installed = sorted(Path(CHROMIUM_PATH).glob("chromium-*/chrome-win64/chrome.exe"))
    if not installed:
        raise RuntimeError(f"Không tìm thấy Chromium trong {CHROMIUM_PATH}.")
    return {"executable_path": str(installed[-1])}


def _cached_cookie(username, path=COOKIE_PATH):
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as file:
        for line in file:
            name, separator, cookie = line.rstrip("\r\n").partition(":")
            if separator and name == username and cookie:
                valid_cookie = bonevn_api._extract_cookie(cookie)
                if valid_cookie:
                    return valid_cookie
    return None


def get_cookie(username, password, log, on_charge=None):
    cookie = _cached_cookie(username)
    if cookie:
        log(f"Dùng cookie đã lưu cho {username}.")
        if on_charge:
            on_charge(0, False)
        return cookie
    if not username or not password:
        raise RuntimeError("Thiếu username hoặc password cho bước lấy cookie.")
    if not bonevn_api.has_key():
        raise RuntimeError("Chưa có BoneVN API key. Nhập key trong app trước khi chạy.")
    CONTROL.check()
    log(f"Đang gọi BoneVN getcookie cho {username}...")
    result = bonevn_api.get_cookies([f"{username}:{password}"], progress=log,
                                    should_cancel=lambda: CONTROL.stopped)
    if on_charge and (result.ok or result.charged_amount):
        on_charge(result.charged_amount, True)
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


def bypass_cookie_fr(username, cookie, log, on_charge=None):
    cached = _cached_cookie(username, BYPASS_COOKIE_PATH)
    if cached:
        log(f"Dùng Bypass Cookie FR đã lưu cho {username}.")
        return cached
    if not cookie:
        raise RuntimeError("Thiếu cookie cho bước Bypass Cookie FR.")
    CONTROL.check()
    log(f"Đang gọi BoneVN Bypass Cookie (FR) cho {username}...")
    result = bonevn_api.run_order(
        "bypasscookie", [cookie], options={"region": "FR"}, progress=log,
        should_cancel=lambda: CONTROL.stopped,
    )
    if on_charge and (result.ok or result.charged_amount):
        on_charge(result.charged_amount, True)
    if not result.ok:
        raise RuntimeError(f"BoneVN Bypass Cookie FR: {result.error}: {result.message}")
    new_cookie = next(iter(result.cookies.values()), None)
    if not new_cookie:
        detail = next(iter(result.failed.values()), None) or "không có cookie mới"
        raise RuntimeError(f"BoneVN Bypass Cookie FR thất bại cho {username}: {detail}")
    with open(BYPASS_COOKIE_PATH, "a", encoding="utf-8") as file:
        file.write(f"{username}:{new_cookie}\n")
    log(f"Đã lưu Bypass Cookie FR cho {username}.")
    return new_cookie


LOGOUT_TEXT = re.compile(
    r"(?:log|sign)\s*out\s*of\s*all\s*other\s*sessions|đăng xuất.*(?:phiên|thiết bị)",
    re.IGNORECASE,
)


def _find_logout_button(page):
    """Try the accessible button and visible text, scrolling for lazy sections."""
    button = page.get_by_role("button", name=LOGOUT_TEXT).first
    text = page.get_by_text(LOGOUT_TEXT).first
    for _ in range(9):
        for locator in (button, text):
            try:
                locator.wait_for(state="visible", timeout=2500)
                return locator
            except Exception:
                pass
        page.mouse.wheel(0, 950)
        page.wait_for_timeout(350)
    return None


def _security_diagnostic(page, log):
    """Record safe page signals and a screenshot without exposing the cookie."""
    url = urlsplit(page.url)
    route = f"{url.hostname or '?'}{url.path}"
    if url.fragment in ("!/security", "/security"):
        route += "#" + url.fragment
    signals = []
    try:
        body = page.locator("body").inner_text(timeout=3000).lower()
        for label, pattern in (
            ("form đăng nhập", r"login to roblox|sign in|log in"),
            ("xác minh/captcha", r"captcha|verify (?:it|your|you)|verification"),
            ("mục phiên đăng nhập", r"where you.re logged in"),
            ("trang Security", r"security|bảo mật"),
            ("trang báo lỗi", r"something went wrong|error|try again"),
        ):
            if re.search(pattern, body):
                signals.append(label)
    except Exception:
        pass
    try:
        folder = os.path.join(BASE_DIR, "debug")
        os.makedirs(folder, exist_ok=True)
        screenshot = os.path.join(folder, "security_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".png")
        page.screenshot(path=screenshot, full_page=True, timeout=10000)
        log(f"Ảnh màn hình lỗi: {screenshot}")
    except Exception as exc:
        log(f"Không chụp được màn hình lỗi: {type(exc).__name__}")
    log(f"Trang Chromium: {route}; dấu hiệu: {', '.join(signals) or 'không rõ'}.")
    return route, signals


def _is_login_page(page):
    route = urlsplit(page.url).path.lower()
    if "login" in route or "challenge" in route:
        return True
    try:
        return page.locator('input[type="password"]').first.is_visible()
    except Exception:
        return False


def _login_if_needed(page, username, password, log):
    """Use the new account credentials if cookie injection leads to Login."""
    page.wait_for_timeout(1200)
    if not _is_login_page(page):
        return
    if "challenge" in urlsplit(page.url).path.lower():
        log("Roblox đang yêu cầu xác minh. Hãy hoàn tất trong Chromium (tối đa 2 phút).")
    else:
        log("Cookie chưa đưa Chromium vào tài khoản; thử đăng nhập bằng tên và mật khẩu đã tạo.")
        try:
            username_field = page.locator(
                'input[autocomplete="username"], input[id*="username" i], '
                'input[placeholder*="Username" i], input[name*="username" i]'
            ).first
            username_field.wait_for(state="visible", timeout=15000)
            password_field = page.locator('input[type="password"]').first
            password_field.wait_for(state="visible", timeout=15000)
            username_field.fill(username)
            password_field.fill(password)
            page.get_by_role("button", name=re.compile(r"^(?:Log In|Sign in|Login)$", re.I)).last.click(timeout=15000)
        except Exception:
            _security_diagnostic(page, log)
            raise RuntimeError("Không tự nhập được form Login; xem ảnh debug trên máy khách.") from None

    # CAPTCHA/2FA, if shown, must be completed by the user in the open browser.
    warned = False
    for attempt in range(120):
        CONTROL.check()
        if not _is_login_page(page):
            log("Đăng nhập Roblox thành công; mở trang Security.")
            page.goto("https://www.roblox.com/my/account#!/security",
                      wait_until="domcontentloaded", timeout=60000)
            return
        if attempt == 15 and not warned:
            log("Chromium vẫn ở Login. Nếu có CAPTCHA hoặc xác minh, hãy hoàn tất trong cửa sổ Chromium (tối đa 2 phút).")
            warned = True
        page.wait_for_timeout(1000)
    _security_diagnostic(page, log)
    raise RuntimeError("Roblox vẫn ở màn Login sau 2 phút; chưa thể đăng xuất các phiên khác.")


def logout_other_sessions(cookie, username, password, log):
    """Open an incognito Chromium session, log out other sessions, then close it."""
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = CHROMIUM_PATH
    if not getattr(sys, "frozen", False):
        os.environ["TEMP"] = os.environ["TMP"] = r"D:\Temp\Codex"
        tempfile.tempdir = r"D:\Temp\Codex"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=False, args=["--incognito"], **chromium_launch_kwargs(playwright)
        )
        try:
            context = browser.new_context()
            context.add_cookies([{"name": ".ROBLOSECURITY", "value": cookie,
                                  "domain": ".roblox.com", "path": "/",
                                  "httpOnly": True, "secure": True}])
            page = context.new_page()
            page.goto("https://www.roblox.com/my/account#!/security",
                      wait_until="domcontentloaded", timeout=60000)
            _login_if_needed(page, username, password, log)
            try:
                page.get_by_role("button", name="Decline All").click(timeout=3000)
            except Exception:
                pass
            button = _find_logout_button(page)
            if button is None and _is_login_page(page):
                _login_if_needed(page, username, password, log)
                button = _find_logout_button(page)
            if button is None:
                route, signals = _security_diagnostic(page, log)
                hint = ("cookie chưa đăng nhập được trên máy này hoặc cần xác minh"
                        if "form đăng nhập" in signals or "xác minh/captcha" in signals
                        else "xem ảnh debug để biết trang đang hiển thị gì")
                raise RuntimeError(
                    f"Không thấy nút Log Out of All Other Sessions ở {route}; {hint}.")
            CONTROL.check()
            button.click()
            page.wait_for_timeout(1200)  # chờ popup mở và animation kết thúc
            confirm = page.get_by_role("button", name="Log Out", exact=True)
            confirm.wait_for(state="visible", timeout=20000)
            CONTROL.check()
            confirm.click(timeout=10000)
            confirm.wait_for(state="hidden", timeout=15000)
            log("Đã xác nhận đăng xuất các phiên Roblox khác; chờ 3 giây trước khi đóng Chromium.")
            page.wait_for_timeout(3000)
        finally:
            browser.close()
            log("Đã đóng Chromium.")


def run(username, password, log, on_charge=None):
    cookie = get_cookie(username, password, log, on_charge)
    CONTROL.check()
    cookie = bypass_cookie_fr(username, cookie, log, on_charge)
    CONTROL.check()
    logout_other_sessions(cookie, username, password, log)
