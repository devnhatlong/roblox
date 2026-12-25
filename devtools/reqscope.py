"""ReqScope — tool theo dõi request cho app Roblox (bản Microsoft Store). Gộp chung:

  1) Bảng LIVE ở http://127.0.0.1:8777: request hiện tới đâu thấy tới đó, tô màu theo mã,
     phân loại (API / tĩnh / telemetry), lọc nhiễu, gõ tìm, bấm từng dòng xem header + body.
  2) LƯU FILE trong netlog/: reqscope-<giờ>.jsonl (đầy đủ) + reqscope-<giờ>.txt (gọn).
  3) LẤY COOKIE: khi bắt được tài khoản mới, ghi tên:mật khẩu:cookie vào netlog/cookies.txt
     (mật khẩu tra từ accounts_created*.txt theo username).

Đọc qua cổng debug WebView2 (CDP, cổng 9222) nên Roblox phải mở KÈM cổng debug (dùng --launch
để tự mở lại). Thay thế cho roblox_netlog.py cũ (đã gộp vào đây).

Chạy:
    python reqscope.py            # theo dõi (Roblox đã mở sẵn kèm cổng debug)
    python reqscope.py --launch   # tự tắt/mở lại Roblox kèm cổng debug rồi theo dõi
    python reqscope.py --no-save  # chỉ hiện live, không lưu file
    python reqscope.py --raw      # KHÔNG che cookie .ROBLOSECURITY
    python reqscope.py --port 9222 --web 8777
Dừng: Ctrl+C.

LƯU Ý: bật cổng debug sẽ làm RỚT check human khi tạo tài khoản (PerimeterX phát hiện trình
duyệt bị điều khiển). Chỉ dùng tool này để soi request, đừng bật khi cần tạo tài khoản thật.
"""
from __future__ import annotations

import argparse
import asyncio
import ctypes
import json
import re
import threading
import time
import os
import sys
import urllib.parse
import urllib.request
import webbrowser
import winreg
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# File này nằm trong devtools/; thêm thư mục gốc project vào path để import ocr_click.
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import ocr_click as core  # noqa: E402

MAX_EVENTS = 3000      # giữ tối đa bấy nhiêu request trong bộ nhớ
MAX_BODY = 8000        # cắt body dài hơn bấy nhiêu ký tự
LOG_DIR = os.path.join(_ROOT, "netlog")  # thư mục lưu file (txt/jsonl/cookies)
COOKIE_FILE = os.path.join(LOG_DIR, "cookies.txt")
ENV_NAME = "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"
# File tài khoản do app tạo (dạng mỗi dòng "tên:mật khẩu"), dùng để tra mật khẩu theo username.
ACCOUNT_FILES = [os.path.join(_ROOT, n) for n in
                 ("accounts_created.txt", "accounts_created_v2.txt", "accounts_created_v3.txt")]


def _lookup_password(name):
    """Tra mật khẩu theo username trong các accounts_created*.txt (mỗi dòng 'tên:mật khẩu').
    Trả về mật khẩu của dòng khớp MỚI NHẤT (so khớp không phân biệt hoa/thường), hoặc None."""
    if not name:
        return None
    target = name.strip().lower()
    found = None
    for path in ACCOUNT_FILES:
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    u, sep, pw = line.strip().partition(":")
                    if sep and u.strip().lower() == target:
                        found = pw.strip()  # giữ dòng cuối cùng khớp = mới nhất
        except FileNotFoundError:
            continue
    return found


# ---------------------------------------------------------------- mở Roblox kèm cổng debug
def cdp_up(port):
    """CDP (cổng debug WebView2) đã mở chưa? Trả về info hoặc None."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1) as r:
            return json.load(r)
    except Exception:
        return None


def _broadcast_env():
    res = wintypes.DWORD()
    ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "Environment", 0x0002, 3000,
                                             ctypes.byref(res))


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
    """Tắt hẳn Roblox rồi mở lại với cổng debug WebView2. Biến môi trường chỉ bật trong lúc mở
    (Roblox giữ bản sao lúc khởi động, WebView2 con kế thừa), rồi trả lại ngay để app WebView2
    khác của Windows không bị ảnh hưởng."""
    old = _get_user_env(ENV_NAME)
    _set_user_env(ENV_NAME, f"--remote-debugging-port={port}")
    try:
        core.ROBLOX_VARIANT = "store"
        core.close_roblox(log, settle=0, graceful=False)
        hwnd = core.open_roblox_and_wait(log)
    finally:
        _set_user_env(ENV_NAME, old)
    if not hwnd:
        log("Không mở được Roblox.")
        return False
    log("Đã mở Roblox có cổng debug WebView2.")
    return True


def _whoami(cookie):
    """Gọi API xem cookie thuộc tài khoản nào: trả về (id, name) hoặc None."""
    req = urllib.request.Request(
        "https://users.roblox.com/v1/users/authenticated",
        headers={"Cookie": ".ROBLOSECURITY=" + cookie, "User-Agent": "Roblox/WinInet"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            d = json.load(r)
            return d.get("id"), d.get("name")
    except Exception:
        return None

_LOCK = threading.Lock()
_EVENTS: list[dict] = []
_COUNTER = [0]
_LOGF = {"txt": None, "jsonl": None, "path": None}  # file lưu khi chạy (nếu bật)


def open_logs():
    """Mở 2 file lưu: .jsonl (đầy đủ mọi request) và .txt (gọn, chỉ API/khác). Trả về đường dẫn."""
    os.makedirs(LOG_DIR, exist_ok=True)
    ts = time.strftime("%Y%m%d-%H%M%S")
    _LOGF["jsonl"] = open(os.path.join(LOG_DIR, f"reqscope-{ts}.jsonl"), "a", encoding="utf-8")
    _LOGF["txt"] = open(os.path.join(LOG_DIR, f"reqscope-{ts}.txt"), "a", encoding="utf-8")
    _LOGF["path"] = _LOGF["txt"].name
    return _LOGF["path"]


# ---------------------------------------------------------------- che cookie
def _mask(v: str) -> str:
    return f"<ẩn {len(v)} ký tự>" if v else v


def _redact(text, raw):
    if raw or not text:
        return text
    return re.sub(r"(\.ROBLOSECURITY=)([^;\s\"]+)", lambda m: m.group(1) + _mask(m.group(2)),
                  str(text))


# ---------------------------------------------------------------- phân loại request
def classify(url, rtype):
    """Xếp loại để lọc nhiễu: 'api' (đáng chú ý), 'static', 'telemetry', 'other'."""
    host = urllib.parse.urlparse(url).netloc
    if any(h in host for h in ("px-cloud.net", "px-cdn.net", "perimeterx.net")) \
            or "/e.png" in url or "/csp/report" in url or "/metrics/record" in url \
            or "/collector" in url or "1px.gif" in url or "/1x1.png" in url:
        return "telemetry"
    if rtype in ("image", "font", "stylesheet", "media", "script") \
            or host in ("js.rbxcdn.com", "cdn.foundation.roblox.com"):
        return "static"
    if host.endswith("roblox.com") or host.endswith("rbxcdn.com"):
        return "api"
    return "other"


def _add_event(ev):
    with _LOCK:
        _COUNTER[0] += 1
        ev["id"] = _COUNTER[0]
        _EVENTS.append(ev)
        if len(_EVENTS) > MAX_EVENTS:
            del _EVENTS[: len(_EVENTS) - MAX_EVENTS]
        # lưu file nếu đang bật: jsonl ghi hết, txt chỉ ghi dòng gọn cho API/khác
        if _LOGF["jsonl"]:
            _LOGF["jsonl"].write(json.dumps(ev, ensure_ascii=False) + "\n")
            _LOGF["jsonl"].flush()
            if ev["cat"] in ("api", "other"):
                _LOGF["txt"].write(f'{ev["t"]} {ev["method"]} {ev["status"]} '
                                   f'[{ev["cat"]}] {ev["host"]} {ev["path"]}\n')
                if ev.get("req_body"):
                    _LOGF["txt"].write(f'    gửi: {str(ev["req_body"])[:500]}\n')
                if ev.get("resp_body"):
                    _LOGF["txt"].write(f'    trả: {str(ev["resp_body"])[:500]}\n')
                _LOGF["txt"].flush()


# ---------------------------------------------------------------- máy chủ web
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # tắt log mặc định
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/":
            self._send(200, PAGE, "text/html; charset=utf-8")
        elif parsed.path == "/api/events":
            q = urllib.parse.parse_qs(parsed.query)
            since = int(q.get("since", ["0"])[0])
            with _LOCK:
                new = [e for e in _EVENTS if e["id"] > since]
                last = _COUNTER[0]
            self._send(200, json.dumps({"events": new, "last": last}))
        else:
            self._send(404, "{}")


def start_web(port):
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


# ---------------------------------------------------------------- bắt request (CDP)
async def watch_page(page, raw):
    async def on_response(resp):
        req = resp.request
        try:
            rh = await req.all_headers()
        except Exception:
            rh = req.headers
        body = None
        if req.resource_type in ("xhr", "fetch") or req.method != "GET":
            try:
                body = (await resp.text())[:MAX_BODY]
            except Exception:
                body = None
        u = req.url
        p = urllib.parse.urlparse(u)
        _add_event({
            "t": time.strftime("%H:%M:%S"),
            "method": req.method,
            "status": resp.status,
            "cat": classify(u, req.resource_type),
            "rtype": req.resource_type,
            "host": p.netloc,
            "path": p.path + (("?" + p.query) if p.query else ""),
            "url": u,
            "csrf": rh.get("x-csrf-token", ""),
            "ctype": rh.get("content-type", ""),
            "req_body": _redact(req.post_data, raw),
            "resp_body": _redact(body, raw),
        })

    page.on("response", lambda r: asyncio.ensure_future(on_response(r)))


def _note(method, status, cat, text, detail=""):
    """Thêm một dòng ghi chú (không phải request thật) lên bảng + file, vd khi bắt được cookie."""
    _add_event({"t": time.strftime("%H:%M:%S"), "method": method, "status": status, "cat": cat,
                "rtype": "note", "host": "ReqScope", "path": text, "url": text,
                "csrf": "", "ctype": "", "req_body": None, "resp_body": detail or None})


async def capture_cookie(browser, raw, state):
    """Đọc .ROBLOSECURITY trong WebView2; khi đổi sang tài khoản mới thì xác minh qua API, tra
    mật khẩu theo username rồi ghi tên:mật khẩu:cookie vào cookies.txt (cookie LUÔN ghi nguyên văn)."""
    if not browser.contexts:
        return
    try:
        cookies = await browser.contexts[0].cookies(
            ["https://www.roblox.com", "https://auth.roblox.com"])
    except Exception:
        return
    sec = [c for c in cookies if c["name"] == ".ROBLOSECURITY"]
    if not sec:
        return
    val = sec[0]["value"]
    if val == state.get("last"):
        return
    state["last"] = val
    who = await asyncio.get_event_loop().run_in_executor(None, _whoami, val)
    if who and who[0]:
        uid, name = who
        pw = await asyncio.get_event_loop().run_in_executor(None, _lookup_password, name)
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(COOKIE_FILE, "a", encoding="utf-8") as f:
            f.write(f"{name}:{pw or ''}:{val}\n")
        if pw:
            _note("COOKIE", 200, "api",
                  f"Tài khoản MỚI {name} (id {uid}) → ghi tên:mật khẩu:cookie vào cookies.txt",
                  val if raw else _mask(val))
        else:
            _note("COOKIE", 404, "api",
                  f"Tài khoản MỚI {name} (id {uid}) nhưng KHÔNG thấy mật khẩu trong "
                  f"accounts_created*.txt → ghi tên::cookie (mật khẩu trống)",
                  val if raw else _mask(val))
    else:
        _note("COOKIE", 0, "other", "Có .ROBLOSECURITY nhưng API chưa xác thực (đang tạo dở?)",
              val if raw else _mask(val))


async def run(port, raw):
    from playwright.async_api import async_playwright
    print(f"Chờ Roblox mở trang web nhúng ở cổng {port} "
          "(vào bước check human hoặc More → Settings → Security)...")
    async with async_playwright() as pw:
        while True:
            if not cdp_up(port):
                await asyncio.sleep(1)
                continue
            try:
                browser = await pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
            except Exception:
                await asyncio.sleep(2)
                continue
            print("Đã kết nối WebView2 của Roblox — bảng theo dõi đang chạy.")
            for ctx in browser.contexts:
                ctx.on("page", lambda p: asyncio.ensure_future(watch_page(p, raw)))
                for pg in ctx.pages:
                    await watch_page(pg, raw)
            cookie_state, last_check = {}, 0.0
            while browser.is_connected():
                if time.time() - last_check > 5:
                    last_check = time.time()
                    await capture_cookie(browser, raw, cookie_state)
                await asyncio.sleep(0.5)
            print("WebView2 đóng, chờ trang mới...")


PAGE = r"""<!DOCTYPE html><html lang="vi"><head><meta charset="utf-8">
<title>ReqScope — Roblox</title>
<style>
:root{--bg:#0e1016;--card:#161922;--line:#272c39;--txt:#e7e9f0;--mut:#8a91a6;
 --grn:#3ecf8e;--amb:#f6b54a;--red:#ff5d6c;--blu:#7c8cff;--gry:#5a6072}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--txt);
 font:13px/1.4 "Segoe UI",system-ui,sans-serif}
header{position:sticky;top:0;background:var(--card);border-bottom:1px solid var(--line);
 padding:8px 12px;display:flex;gap:10px;align-items:center;flex-wrap:wrap;z-index:5}
header b{font-size:15px;color:var(--blu)}
.chip{padding:3px 9px;border:1px solid var(--line);border-radius:14px;cursor:pointer;
 user-select:none;color:var(--mut)}
.chip.on{background:var(--blu);color:#0e1016;border-color:var(--blu);font-weight:600}
input,select{background:var(--bg);border:1px solid var(--line);color:var(--txt);
 border-radius:6px;padding:4px 8px}
#search{flex:1;min-width:120px}
.btn{background:var(--bg);border:1px solid var(--line);color:var(--txt);border-radius:6px;
 padding:4px 10px;cursor:pointer}
.muted{color:var(--mut)}
table{width:100%;border-collapse:collapse}
th{position:sticky;top:46px;background:var(--card);text-align:left;padding:5px 8px;
 color:var(--mut);font-weight:600;border-bottom:1px solid var(--line)}
td{padding:4px 8px;border-bottom:1px solid #1b1f29;vertical-align:top}
tr.row{cursor:pointer}tr.row:hover{background:#1b2030}
.badge{display:inline-block;min-width:34px;text-align:center;padding:1px 6px;border-radius:5px;
 font-weight:700;font-size:11px}
.m-GET{color:var(--grn)}.m-POST{color:var(--amb)}.m-PUT,.m-PATCH{color:var(--blu)}
.m-DELETE{color:var(--red)}.m-HEAD,.m-OPTIONS{color:var(--mut)}
.s2{background:#15351f;color:var(--grn)}.s3{background:#1b2a4a;color:var(--blu)}
.s4{background:#3a2d12;color:var(--amb)}.s5{background:#3a1620;color:var(--red)}
.s0{background:#22262f;color:var(--gry)}
.cat{font-size:10px;padding:0 5px;border-radius:4px;border:1px solid var(--line);color:var(--mut)}
.cat.api{color:var(--blu);border-color:#2b3356}
.path{color:var(--txt);word-break:break-all}.host{color:var(--mut)}
.flash{animation:fl 1s ease-out}@keyframes fl{from{background:#223a2e}to{background:transparent}}
#detail{position:fixed;right:0;top:46px;bottom:0;width:46%;max-width:720px;background:var(--card);
 border-left:1px solid var(--line);padding:14px;overflow:auto;display:none}
#detail h3{margin:6px 0;color:var(--blu);font-size:13px}
pre{background:var(--bg);border:1px solid var(--line);border-radius:6px;padding:8px;
 white-space:pre-wrap;word-break:break-all;margin:4px 0;max-height:40vh;overflow:auto}
.close{float:right;cursor:pointer;color:var(--mut);font-size:18px}
.kv{color:var(--mut)}.kv b{color:var(--txt)}
</style></head><body>
<header>
 <b>ReqScope</b>
 <span id="count" class="muted">0 request</span>
 <span class="chip on" data-cat="api">API</span>
 <span class="chip on" data-cat="other">Khác</span>
 <span class="chip" data-cat="static">Tĩnh</span>
 <span class="chip" data-cat="telemetry">Telemetry</span>
 <select id="method"><option value="">Mọi method</option><option>GET</option><option>POST</option>
  <option>PUT</option><option>PATCH</option><option>DELETE</option></select>
 <select id="status"><option value="">Mọi mã</option><option value="2">2xx</option>
  <option value="3">3xx</option><option value="4">4xx</option><option value="5">5xx</option></select>
 <input id="search" placeholder="Lọc theo URL / body...">
 <button class="btn" id="pause">⏸ Dừng</button>
 <button class="btn" id="clear">🗑 Xóa</button>
</header>
<table><thead><tr><th>#</th><th>Giờ</th><th>Method</th><th>Mã</th><th>Loại</th><th>Host · Path</th></tr>
</thead><tbody id="rows"></tbody></table>
<div id="detail"></div>
<script>
let since=0, paused=false, all=[], cats={api:1,other:1,static:0,telemetry:0};
const rows=document.getElementById('rows'), detail=document.getElementById('detail');
function scls(s){return s>=500?'s5':s>=400?'s4':s>=300?'s3':s>=200?'s2':'s0'}
function show(e){
 if(!cats[e.cat])return false;
 const m=document.getElementById('method').value; if(m&&e.method!==m)return false;
 const st=document.getElementById('status').value; if(st&&Math.floor(e.status/100)!=st)return false;
 const q=document.getElementById('search').value.toLowerCase();
 if(q&&!(e.url.toLowerCase().includes(q)||(e.req_body||'').toLowerCase().includes(q)||
   (e.resp_body||'').toLowerCase().includes(q)))return false;
 return true;
}
function rowHtml(e){
 return `<tr class="row flash" data-id="${e.id}"><td class="muted">${e.id}</td><td class="muted">${e.t}</td>`+
  `<td><span class="badge m-${e.method}">${e.method}</span></td>`+
  `<td><span class="badge ${scls(e.status)}">${e.status||'…'}</span></td>`+
  `<td><span class="cat ${e.cat}">${e.cat}</span></td>`+
  `<td><span class="host">${e.host}</span><br><span class="path">${e.path}</span></td></tr>`;
}
function render(){
 rows.innerHTML=all.filter(show).slice(-600).map(rowHtml).join('');
 document.getElementById('count').textContent=all.length+' request';
}
function pretty(s){try{return JSON.stringify(JSON.parse(s),null,2)}catch(_){return s}}
function openDetail(e){
 detail.style.display='block';
 detail.innerHTML=`<span class="close" onclick="detail.style.display='none'">✕</span>`+
  `<h3>${e.method} ${e.status}</h3>`+
  `<div class="kv"><b>${e.url}</b></div>`+
  (e.csrf?`<div class="kv">x-csrf-token: <b>${e.csrf}</b></div>`:'')+
  (e.ctype?`<div class="kv">content-type: ${e.ctype}</div>`:'')+
  (e.req_body?`<h3>Body gửi</h3><pre>${pretty(e.req_body)}</pre>`:'')+
  (e.resp_body?`<h3>Body trả</h3><pre>${pretty(e.resp_body)}</pre>`:'');
}
rows.onclick=ev=>{const tr=ev.target.closest('tr');if(!tr)return;
 openDetail(all.find(x=>x.id==tr.dataset.id));};
document.querySelectorAll('.chip').forEach(c=>c.onclick=()=>{
 cats[c.dataset.cat]^=1;c.classList.toggle('on');render();});
['method','status','search'].forEach(id=>document.getElementById(id).oninput=render);
document.getElementById('pause').onclick=e=>{paused=!paused;
 e.target.textContent=paused?'▶ Tiếp':'⏸ Dừng';};
document.getElementById('clear').onclick=()=>{all=[];render();detail.style.display='none';};
async function poll(){
 if(!paused){try{
  const r=await fetch('/api/events?since='+since);const d=await r.json();
  if(d.events.length){all=all.concat(d.events);if(all.length>3000)all=all.slice(-3000);
   since=d.last;render();window.scrollTo(0,document.body.scrollHeight);}
 }catch(_){}}
 setTimeout(poll,1000);
}
poll();
</script></body></html>"""


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--port", type=int, default=9222, help="cổng debug WebView2")
    ap.add_argument("--web", type=int, default=8777, help="cổng trang theo dõi")
    ap.add_argument("--launch", action="store_true", help="tự tắt/mở lại Roblox kèm cổng debug")
    ap.add_argument("--raw", action="store_true", help="không che cookie .ROBLOSECURITY")
    ap.add_argument("--no-save", action="store_true", help="chỉ hiện live, KHÔNG lưu file")
    args = ap.parse_args()
    if args.launch:
        if not launch_with_debug(args.port, print):
            return
    if not args.no_save:
        print(f"Lưu log vào: {open_logs()}")
    start_web(args.web)
    url = f"http://127.0.0.1:{args.web}"
    print(f"Bảng theo dõi: {url}  (đang mở trình duyệt...)")
    try:
        webbrowser.open(url)
    except Exception:
        pass
    try:
        asyncio.run(run(args.port, args.raw))
    except KeyboardInterrupt:
        print("Đã dừng ReqScope.")


if __name__ == "__main__":
    main()
