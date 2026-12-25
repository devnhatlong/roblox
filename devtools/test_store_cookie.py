"""KIỂM TRA GIẢ ĐỊNH: với bản Roblox Store (GDK), sau khi đã tạo tài khoản và đang đăng nhập,
mở lại app KÈM cổng debug WebView2 (lúc này KHÔNG có bước đăng ký nên không dính captcha) thì
có đọc được .ROBLOSECURITY qua CDP không — và nó có tự đăng nhập lại tài khoản vừa tạo không.

Chạy:  python devtools\test_store_cookie.py
Script tự: bật biến môi trường cổng debug -> tắt/mở lại Roblox (bản Store) -> kết nối CDP ->
đọc .ROBLOSECURITY -> xác thực qua API -> TẮT lại biến môi trường. KHÔNG tạo tài khoản mới,
KHÔNG đăng xuất. Cookie chỉ in dạng che (…6 ký tự cuối).
"""
import os
import sys
import time
import winreg

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ocr_click as core
import local_cookie

ENV_NAME = "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"
PORT = 9222


def _broadcast_env():
    import ctypes
    from ctypes import wintypes
    res = wintypes.DWORD()
    ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "Environment", 0x0002, 3000,
                                             ctypes.byref(res))


def _set_env(value):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as k:
        if value is None:
            try:
                winreg.DeleteValue(k, ENV_NAME)
            except FileNotFoundError:
                pass
        else:
            winreg.SetValueEx(k, ENV_NAME, 0, winreg.REG_SZ, value)
    _broadcast_env()


def _get_env():
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
        try:
            return winreg.QueryValueEx(k, ENV_NAME)[0]
        except FileNotFoundError:
            return None


def _cdp_up():
    import json
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version", timeout=1) as r:
            return json.load(r)
    except Exception:
        return None


def read_cookie_via_cdp(timeout=40):
    from playwright.sync_api import sync_playwright
    deadline = time.time() + timeout
    with sync_playwright() as pw:
        # chờ cổng debug mở
        while not _cdp_up():
            if time.time() > deadline:
                print("  [CDP] cổng debug không mở ra trong thời gian chờ.")
                return None
            time.sleep(1)
        browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{PORT}")
        print("  [CDP] đã kết nối WebView2.")
        while time.time() < deadline:
            for ctx in browser.contexts:
                try:
                    cookies = ctx.cookies(["https://www.roblox.com", "https://auth.roblox.com"])
                except Exception:
                    cookies = []
                for c in cookies:
                    if c["name"] == ".ROBLOSECURITY" and c["value"]:
                        return c["value"]
            time.sleep(2)
    return None


def main():
    core.ROBLOX_VARIANT = "store"
    old = _get_env()
    print(f"[1] Bật cổng debug (biến {ENV_NAME})...")
    _set_env(f"--remote-debugging-port={PORT}")
    try:
        print("[2] Tắt Roblox rồi mở lại (bản Store) kèm cổng debug...")
        core.close_roblox(print, settle=0, graceful=False)
        time.sleep(1)
        if not core.open_roblox_and_wait(print):
            print("    Không mở được Roblox.")
            return
        print("[3] Chờ app tự đăng nhập, đọc .ROBLOSECURITY qua CDP...")
        cookie = read_cookie_via_cdp(timeout=60)
    finally:
        print(f"[4] Tắt lại cổng debug (trả biến môi trường về: {old!r}).")
        _set_env(old)
    if not cookie:
        print("\nKẾT QUẢ: KHÔNG đọc được .ROBLOSECURITY. Có thể app không tự đăng nhập lại "
              "(đang ở màn Create Account / Log In?) hoặc chưa kịp. Hãy nhìn cửa sổ Roblox "
              "xem đang hiện gì rồi báo lại.")
        return
    who = local_cookie.whoami(cookie)
    name = who[1] if who and who[0] else "(API không xác thực được)"
    print("\nKẾT QUẢ: ĐỌC ĐƯỢC .ROBLOSECURITY")
    print(f"  tài khoản theo cookie : {name}")
    print(f"  cookie (che)          : …{cookie[-6:]}  (dài {len(cookie)})")
    print("  -> Nếu đúng tên tài khoản bạn vừa tạo thì hướng này chạy được, mình sẽ ghép vào v3.")


if __name__ == "__main__":
    main()
