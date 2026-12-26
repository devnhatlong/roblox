"""THỬ NGHIỆM: bật cổng debug WebView2 rồi lấy .ROBLOSECURITY từ BỘ NHỚ qua CDP — để kiểm hướng
"mở app kèm cổng debug, signup, rồi đọc cookie SỐNG ngay sau khi tạo xong".

QUAN TRỌNG (đã chẩn đoán): WebView2 của Roblox spawn TRỄ (chỉ khi có trang web load: form signup,
Settings...). Nên env cổng debug phải còn SET đúng lúc đó. Hai điểm then chốt:
  - đẩy env vào CẢ os.environ (để tiến trình con explorer->app kế thừa trực tiếp) LẪN registry;
  - KHÔNG reset env cho tới khi đã lấy xong cookie (chạy --off).

Dùng 3 bước:
  1) python grab_cookie_cdp.py --on
     -> bật env cổng debug (giữ nguyên, KHÔNG reset), tắt/mở lại Roblox (bản Store).
  2) Làm cho WebView2 của Roblox chạy: SIGNUP (hoặc mở Settings) trên cửa sổ Roblox. Lúc này WebView2
     spawn KÈM cổng debug -> cổng 9222 mở ra.
  3) python grab_cookie_cdp.py
     -> nối CDP 9222, đọc .ROBLOSECURITY từ bộ nhớ, xác thực API, in tên + cookie che, lưu
        accounts_cookies_cdp.txt.
  4) python grab_cookie_cdp.py --off     -> tắt env cổng debug (trả lại bình thường).
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ocr_click as core      # noqa: E402
import local_cookie           # noqa: E402
import reqscope               # noqa: E402  (dùng lại ENV_NAME, _set_user_env, cdp_up)

PORT = 9222


def _enable_env(port):
    """Bật env cổng debug trong CẢ os.environ (để tiến trình con kế thừa trực tiếp) lẫn registry
    (+ broadcast). GIỮ NGUYÊN, không reset — khác launch_with_debug của reqscope (reset ngay)."""
    val = f"--remote-debugging-port={port}"
    os.environ[reqscope.ENV_NAME] = val
    reqscope._set_user_env(reqscope.ENV_NAME, val)


def _disable_env():
    os.environ.pop(reqscope.ENV_NAME, None)
    reqscope._set_user_env(reqscope.ENV_NAME, None)  # None = xóa khỏi registry


def on(port=PORT):
    _enable_env(port)
    core.ROBLOX_VARIANT = "store"
    print("Tắt Roblox rồi mở lại (env cổng debug đang SET, giữ nguyên)...")
    core.close_roblox(print, settle=0, graceful=False)
    time.sleep(1)
    hwnd = core.open_roblox_and_wait(print)  # Popen explorer kế thừa os.environ -> có var
    if not hwnd:
        print("Không mở được Roblox.")
        return
    print("\n>>> Đã mở Roblox. GIỜ làm WebView2 chạy: SIGNUP, hoặc mở Settings trên cửa sổ Roblox.")
    print(">>> Khi có trang web -> WebView2 spawn kèm cổng debug. Rồi chạy: python grab_cookie_cdp.py")
    print(">>> Xong nhớ chạy: python grab_cookie_cdp.py --off  (tắt cổng debug trả máy về bình thường)")


def grab(port=PORT, save=True, wait=30):
    """Nối CDP, đọc .ROBLOSECURITY từ bộ nhớ WebView2 (CDP trả giá trị NGUYÊN VĂN, không dính giải mã
    hay flush đĩa). Thử lại trong `wait` giây."""
    from playwright.sync_api import sync_playwright

    if not reqscope.cdp_up(port):
        print(f"Cổng debug {port} CHƯA mở. Cần: (1) đã chạy '--on', (2) đã mở một trang web trong "
              "Roblox (signup/Settings) để WebView2 spawn. Mở trang web rồi chạy lại lệnh này.")
        return None

    val = None
    with sync_playwright() as pw:
        browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        deadline = time.time() + wait
        while time.time() < deadline and not val:
            for ctx in browser.contexts:
                try:
                    cookies = ctx.cookies(["https://www.roblox.com", "https://auth.roblox.com"])
                except Exception:
                    cookies = []
                for c in cookies:
                    if c["name"] == ".ROBLOSECURITY" and c["value"]:
                        val = c["value"]
                        break
                if val:
                    break
            if not val:
                time.sleep(1)

    if not val:
        print("Nối được CDP nhưng không thấy .ROBLOSECURITY (app chưa đăng nhập xong?).")
        return None

    who = local_cookie.whoami(val)
    name = who[1] if who and who[0] else None
    print(f"ĐỌC ĐƯỢC cookie: tài khoản = {name or '(API chưa xác thực)'}  "
          f"…{val[-6:]}  (dài {len(val)})")
    if save and name:
        path = os.path.join(core.BASE_DIR, "accounts_cookies_cdp.txt")
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{name}::{val}\n")
        print(f"Đã lưu 'tên::cookie' vào {path}")
    elif save:
        print("API chưa xác thực được cookie nên KHÔNG lưu (có thể đang tạo dở, thử lại sau vài giây).")
    return val


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--on", action="store_true",
                    help="bật env cổng debug (GIỮ nguyên) + tắt/mở lại Roblox bản Store")
    ap.add_argument("--off", action="store_true", help="tắt env cổng debug, trả máy về bình thường")
    ap.add_argument("--port", type=int, default=PORT, help="cổng debug WebView2 (mặc định 9222)")
    args = ap.parse_args()

    if args.off:
        _disable_env()
        print("Đã tắt env cổng debug (xóa khỏi registry).")
        return
    if args.on:
        on(args.port)
        return
    grab(args.port)


if __name__ == "__main__":
    main()
