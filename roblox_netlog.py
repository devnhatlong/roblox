"""Ghi lại các request mà trang web nhúng trong app Roblox (bản Microsoft Store) gửi đi, vd khi
bấm "Log Out of All Other Sessions" ở Settings -> Security.

Cách làm: mở Roblox với cổng debug WebView2 (biến môi trường
WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=PORT), rồi kết nối vào cổng đó
bằng Playwright (CDP) và ghi mọi request/response của các trang web nhúng ra file.

Chỉ bắt được request của TRANG WEB NHÚNG (WebView2). Các nút của chính app (More -> Log Out,
Create Account...) đi qua bộ HTTP riêng của Roblox, không hiện ở đây.

Chạy:
    python roblox_netlog.py            # tắt Roblox, mở lại có cổng debug, rồi ghi log
    python roblox_netlog.py --no-launch  # Roblox đã được mở bằng script này từ trước: chỉ ghi log
    python roblox_netlog.py --raw      # KHÔNG che cookie .ROBLOSECURITY trong log (cẩn thận!)
Dừng: Ctrl+C. Log nằm trong thư mục netlog/ cạnh file này.
"""
from __future__ import annotations

import argparse
import asyncio
import ctypes
import json
import os
import re
import sys
import time
import urllib.request
import winreg
from ctypes import wintypes

import ocr_click as core

ENV_NAME = "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"
SKIP_TYPES = {"image", "font", "stylesheet", "media", "manifest"}
LOG_DIR = os.path.join(core.BASE_DIR, "netlog")


# ---------------------------------------------------------------- che dữ liệu nhạy cảm
def _mask(value: str) -> str:
    return f"<ẩn {len(value)} ký tự, đầu '{value[:6]}'>" if value else value


def redact(text: str, raw: bool) -> str:
    """Che giá trị cookie .ROBLOSECURITY (đủ để đăng nhập tài khoản) trừ khi --raw."""
    if raw or not text:
        return text
    return re.sub(r"(\.ROBLOSECURITY=)([^;\s\"]+)", lambda m: m.group(1) + _mask(m.group(2)), text)


def redact_headers(headers: dict, raw: bool) -> dict:
    return {k: redact(v, raw) for k, v in headers.items()}


# ---------------------------------------------------------------- biến môi trường người dùng
HWND_BROADCAST, WM_SETTINGCHANGE, SMTO_ABORTIFHUNG = 0xFFFF, 0x001A, 0x0002


def _broadcast_env():
    """Báo cho Explorer đọc lại biến môi trường (để Roblox mở từ Start nhận biến mới)."""
    res = wintypes.DWORD()
    ctypes.windll.user32.SendMessageTimeoutW(HWND_BROADCAST, WM_SETTINGCHANGE, 0, "Environment",
                                             SMTO_ABORTIFHUNG, 3000, ctypes.byref(res))


def _get_user_env(name):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
        try:
            return winreg.QueryValueEx(k, name)[0]
        except FileNotFoundError:
            return None


def _set_user_env(name, value):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as k:
        if value is None:
            try:
                winreg.DeleteValue(k, name)
            except FileNotFoundError:
                pass
        else:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)
    _broadcast_env()


def launch_with_debug(port, log):
    """Tắt hẳn Roblox rồi mở lại với cổng debug WebView2. Biến môi trường chỉ bật trong lúc
    mở (Roblox giữ bản sao lúc khởi động, WebView2 con kế thừa từ nó), rồi trả lại như cũ để
    các app WebView2 khác của Windows không bị ảnh hưởng."""
    old = _get_user_env(ENV_NAME)
    _set_user_env(ENV_NAME, f"--remote-debugging-port={port}")
    try:
        core.close_roblox(log, settle=0, graceful=False)
        hwnd = core.open_roblox_and_wait(log)
    finally:
        _set_user_env(ENV_NAME, old)
    if not hwnd:
        log("Không mở được Roblox.")
        return False
    log("Đã mở Roblox có cổng debug WebView2.")
    return True


# ---------------------------------------------------------------- ghi request
def cdp_up(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1) as r:
            return json.load(r)
    except Exception:
        return None


class NetLog:
    def __init__(self, raw):
        os.makedirs(LOG_DIR, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        self.raw = raw
        self.txt = open(os.path.join(LOG_DIR, f"netlog-{stamp}.txt"), "a", encoding="utf-8")
        self.jsonl = open(os.path.join(LOG_DIR, f"netlog-{stamp}.jsonl"), "a", encoding="utf-8")
        self.path = self.txt.name

    def say(self, msg):
        line = f"{time.strftime('%H:%M:%S')}  {msg}"
        print(line, flush=True)
        self.txt.write(line + "\n")
        self.txt.flush()

    def record(self, entry):
        self.jsonl.write(json.dumps(entry, ensure_ascii=False) + "\n")
        self.jsonl.flush()


async def watch_page(page, nl: NetLog):
    nl.say(f"[trang] {page.url}")
    page.on("framenavigated",
            lambda fr: fr == page.main_frame and nl.say(f"[trang] chuyển tới {fr.url}"))

    async def on_response(resp):
        req = resp.request
        if req.resource_type in SKIP_TYPES:
            return
        try:
            req_headers = await req.all_headers()
        except Exception:
            req_headers = req.headers
        try:
            resp_headers = await resp.all_headers()
        except Exception:
            resp_headers = resp.headers
        body = None
        if req.resource_type in ("xhr", "fetch") or req.method != "GET":
            try:
                body = (await resp.text())[:4000]
            except Exception:
                body = None
        entry = {
            "time": time.strftime("%H:%M:%S"), "type": req.resource_type,
            "method": req.method, "url": req.url, "status": resp.status,
            "request_headers": redact_headers(req_headers, nl.raw),
            "post_data": redact(req.post_data or "", nl.raw) or None,
            "response_headers": redact_headers(resp_headers, nl.raw),
            "response_body": redact(body or "", nl.raw) or None,
        }
        nl.record(entry)
        if req.method != "GET" or req.resource_type in ("xhr", "fetch"):
            nl.say(f"{req.method} {resp.status} {req.url}")
            if req.post_data:
                nl.say(f"    gửi: {redact(req.post_data, nl.raw)[:500]}")
            for h in ("x-csrf-token",):
                if h in req_headers:
                    nl.say(f"    {h}: {req_headers[h]}")
            if body:
                nl.say(f"    trả về: {redact(body, nl.raw)[:300]}")

    page.on("response", lambda r: asyncio.ensure_future(on_response(r)))


COOKIE_FILE = os.path.join(LOG_DIR, "cookies.txt")


def _whoami(cookie):
    """Gọi API Roblox xem cookie thuộc tài khoản nào: trả về (id, name) hoặc None."""
    req = urllib.request.Request(
        "https://users.roblox.com/v1/users/authenticated",
        headers={"Cookie": ".ROBLOSECURITY=" + cookie, "User-Agent": "Roblox/WinInet"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            d = json.load(r)
            return d.get("id"), d.get("name")
    except Exception:
        return None


def report_cookies(context, nl: NetLog, state):
    """Đọc .ROBLOSECURITY trong WebView2. Khi đổi sang cookie mới (tài khoản mới), xác minh nó
    là tài khoản nào rồi ghi `userId:username:cookie` vào netlog/cookies.txt. Cookie LUÔN ghi
    nguyên văn vào file đó (đây chính là thứ cần để gọi API), chỉ che ở log .txt chung."""
    import asyncio
    loop = asyncio.get_event_loop()

    async def run():
        try:
            cookies = await context.cookies(["https://www.roblox.com", "https://auth.roblox.com"])
        except Exception as e:
            nl.say(f"[cookie] không đọc được: {e}")
            return
        sec = [c for c in cookies if c["name"] == ".ROBLOSECURITY"]
        if not sec:
            nl.say(f"[cookie] chưa thấy .ROBLOSECURITY ({len(cookies)} cookie roblox khác).")
            return
        val = sec[0]["value"]
        if val == state.get("last_cookie"):
            return  # chưa đổi: không ghi lại
        state["last_cookie"] = val
        who = await loop.run_in_executor(None, _whoami, val)
        if who and who[0]:
            uid, name = who
            with open(COOKIE_FILE, "a", encoding="utf-8") as f:
                f.write(f"{uid}:{name}:{val}\n")
            nl.say(f"[cookie] tài khoản MỚI {name} (id {uid}) -> đã ghi cookie vào "
                   f"{os.path.basename(COOKIE_FILE)}.")
        else:
            nl.say(f"[cookie] có .ROBLOSECURITY ({_mask(val)}) nhưng API chưa xác thực được "
                   "(có thể đang giữa chừng tạo tài khoản).")

    return run()


async def run(port, raw):
    from playwright.async_api import async_playwright

    nl = NetLog(raw)
    nl.say(f"Ghi log vào {nl.path}")
    nl.say(f"Chờ trang web nhúng của Roblox mở cổng {port} (vd vào More -> Settings -> Security)...")
    async with async_playwright() as pw:
        while True:
            if not cdp_up(port):
                await asyncio.sleep(1)
                continue
            try:
                browser = await pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
            except Exception as e:
                nl.say(f"Kết nối cổng debug lỗi: {e}")
                await asyncio.sleep(2)
                continue
            nl.say("Đã kết nối WebView2 của Roblox.")
            seen = set()

            def hook(ctx):
                ctx.on("page", lambda p: asyncio.ensure_future(watch_page(p, nl)))

            for ctx in browser.contexts:
                hook(ctx)
                for p in ctx.pages:
                    seen.add(p)
                    await watch_page(p, nl)
            browser.on("disconnected", lambda *_: nl.say("WebView2 đã đóng, chờ trang mới..."))
            last_cookie_check = 0
            cookie_state = {}
            while browser.is_connected():
                if time.time() - last_cookie_check > 5 and browser.contexts:
                    last_cookie_check = time.time()
                    await report_cookies(browser.contexts[0], nl, cookie_state)
                await asyncio.sleep(0.5)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--port", type=int, default=9222)
    ap.add_argument("--no-launch", action="store_true", help="không tắt/mở lại Roblox")
    ap.add_argument("--raw", action="store_true", help="không che cookie .ROBLOSECURITY")
    args = ap.parse_args()
    core.ROBLOX_VARIANT = "store"
    if not args.no_launch and not launch_with_debug(args.port, print):
        sys.exit(1)
    try:
        asyncio.run(run(args.port, args.raw))
    except KeyboardInterrupt:
        print("Đã dừng ghi log.")


if __name__ == "__main__":
    main()
