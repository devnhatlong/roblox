"""Đọc cookie .ROBLOSECURITY của tài khoản vừa tạo NGAY TRÊN MÁY, không cần cổng debug
WebView2 (cổng debug làm rớt check human) và không cần gọi BoneVN.

Bản Roblox Microsoft Store (GDK) ghi dữ liệu WebView2 ra đĩa tại
    %LOCALAPPDATA%\\Roblox\\UniversalApp\\WebView2\\EBWebView
Cookie nằm trong SQLite "Default\\Network\\Cookies", mã hóa AES-256-GCM (tiền tố "v10");
khóa AES để trong "Local State" (os_crypt.encrypted_key), bọc bằng DPAPI theo tài khoản
Windows hiện tại. Vì là máy và tài khoản của chính người dùng nên giải mã được tại chỗ.
"""
import base64
import ctypes
import json
import os
import shutil
import sqlite3
import tempfile
import time
import urllib.request
from ctypes import wintypes

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_BASE = os.path.join(os.environ.get("LOCALAPPDATA", ""),
                     r"Roblox\UniversalApp\WebView2\EBWebView")
COOKIES_DB = os.path.join(_BASE, "Default", "Network", "Cookies")
LOCAL_STATE = os.path.join(_BASE, "Local State")


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi_unprotect(data):
    """Giải DPAPI (CryptUnprotectData) qua ctypes — khỏi cần pywin32."""
    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = _DATA_BLOB()
    if not ctypes.windll.crypt32.CryptUnprotectData(
            ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def _aes_key():
    with open(LOCAL_STATE, encoding="utf-8") as f:
        enc = base64.b64decode(json.load(f)["os_crypt"]["encrypted_key"])
    if enc[:5] != b"DPAPI":
        raise RuntimeError("Local State không dùng khóa DPAPI (có thể là app-bound mới).")
    return _dpapi_unprotect(enc[5:])


def _decrypt(blob, key):
    if blob[:3] in (b"v10", b"v11"):
        pt = AESGCM(key).decrypt(blob[3:15], blob[15:], None)
        # Chromium/WebView2 đời mới (~M124+) chèn 32 byte hash domain vào ĐẦU plaintext, trước giá
        # trị cookie thật (chống tráo cookie giữa các domain). Cookie .ROBLOSECURITY luôn bắt đầu
        # bằng "_|WARNING", nên thử cả bản nguyên lẫn bản bỏ 32 byte, lấy bản khớp marker; cookie
        # định dạng cũ (không có prefix) vẫn chạy nhờ bản nguyên khớp luôn.
        for cand in (pt, pt[32:]):
            s = cand.decode("utf-8", "replace")
            if s.startswith("_|WARNING"):
                return s
        return pt.decode("utf-8", "replace")
    return _dpapi_unprotect(blob).decode("utf-8", "replace")  # cookie cũ: DPAPI trực tiếp


_COOKIE_SQL = ("SELECT encrypted_value FROM cookies WHERE name='.ROBLOSECURITY' "
               "ORDER BY last_update_utc DESC")


def _rows_immutable():
    """Đọc thẳng file Cookies ở chế độ immutable (chỉ đọc, KHÔNG khoá, không cần copy). Qua được
    cả khi Roblox đang giữ file (WinError 32). Bỏ qua -wal nên có thể hụt cookie vừa ghi vài giây."""
    uri = "file:" + urllib.request.pathname2url(COOKIES_DB) + "?immutable=1"
    con = sqlite3.connect(uri, uri=True)
    try:
        return con.execute(_COOKIE_SQL).fetchall()
    finally:
        con.close()


def _rows_via_copy():
    """Copy cả bộ Cookies + -wal + -shm sang thư mục tạm rồi đọc bản sao, nên thấy được cả cookie
    mới chỉ nằm trong WAL chưa checkpoint. Chỉ chạy khi file KHÔNG bị khoá; nếu Roblox đang mở một
    trang web roblox thì shutil.copy2 ném WinError 32 (PermissionError) — khi đó caller sẽ thử
    _rows_immutable()."""
    tmpdir = tempfile.mkdtemp(prefix="rbx_ck_")
    dst = os.path.join(tmpdir, "Cookies")
    try:
        shutil.copy2(COOKIES_DB, dst)  # file chính: lỗi ở đây mới coi là "đang bị khoá"
        for suf in ("-wal", "-shm"):
            src = COOKIES_DB + suf
            if os.path.exists(src):
                try:
                    shutil.copy2(src, dst + suf)
                except OSError:
                    pass  # thiếu -wal/-shm vẫn đọc được phần đã checkpoint trong file chính
        con = sqlite3.connect(dst)
        try:
            return con.execute(_COOKIE_SQL).fetchall()
        finally:
            con.close()
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def _read_all_roblosecurity():
    """Trả về danh sách giá trị .ROBLOSECURITY đã giải mã trong DB (mới/dài nhất trước)."""
    if not os.path.exists(COOKIES_DB) or not os.path.exists(LOCAL_STATE):
        return []
    key = _aes_key()
    # Ưu tiên copy (đọc kèm -wal nên mới nhất). Copy hụt vì file đang bị khoá thì đọc immutable.
    try:
        rows = _rows_via_copy()
    except (PermissionError, OSError, shutil.Error):
        rows = _rows_immutable()
    out = []
    for (blob,) in rows:
        try:
            val = _decrypt(blob, key)
        except Exception:
            continue
        if val and val.startswith("_|WARNING"):
            out.append(val)
    return out


def whoami(cookie, timeout=10):
    """Gọi API xem cookie thuộc tài khoản nào: trả về (id, name) hoặc None."""
    req = urllib.request.Request(
        "https://users.roblox.com/v1/users/authenticated",
        headers={"Cookie": ".ROBLOSECURITY=" + cookie, "User-Agent": "Roblox/WinInet"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.load(r)
            return d.get("id"), d.get("name")
    except Exception:
        return None


def read_roblosecurity(expect_name=None, timeout=20, log=print, should_cancel=None):
    """Đọc .ROBLOSECURITY của tài khoản vừa tạo từ WebView2 trên đĩa, có thử lại trong
    `timeout` giây vì Chromium ghi cookie xuống đĩa trễ một chút.

    `expect_name`: tên tài khoản vừa tạo. Có thì chỉ nhận cookie mà API xác thực đúng tên đó
    (tránh lấy nhầm cookie cũ còn sót trong DB). Trả về (cookie, name) hoặc None nếu hết giờ.
    """
    deadline = time.time() + timeout
    seen_any = False
    want = expect_name.lower() if expect_name else None
    while True:
        if should_cancel and should_cancel():
            return None
        try:
            values = _read_all_roblosecurity()
        except Exception as exc:
            log(f"Lỗi đọc cookie cục bộ: {type(exc).__name__}: {exc}")
            values = []
        seen_any = seen_any or bool(values)
        for val in values:
            who = whoami(val)
            if not who or not who[0]:
                continue  # cookie có nhưng chưa xác thực được (đang tạo dở): chờ thêm
            uid, name = who
            if want and (name or "").lower() != want:
                continue  # không phải tài khoản vừa tạo
            return val, name
        if time.time() >= deadline:
            if not seen_any:
                log("Không thấy .ROBLOSECURITY trong WebView2 (bản Store chưa đăng nhập?).")
            elif want:
                log(f"Có cookie nhưng chưa khớp tài khoản '{expect_name}' trong {timeout}s.")
            return None
        time.sleep(1.0)


def _cdp_up(port, host="127.0.0.1"):
    """True nếu cổng debug WebView2 đang mở (WebView2 chỉ spawn + mở cổng khi có trang web load)."""
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.3)
    try:
        return s.connect_ex((host, port)) == 0
    finally:
        s.close()


def read_roblosecurity_cdp(expect_name=None, port=9222, timeout=30, log=print, should_cancel=None):
    """Đọc .ROBLOSECURITY SỐNG từ BỘ NHỚ WebView2 qua CDP (cổng debug phải đã bật lúc Roblox khởi
    động, và phải có một trang web roblox đang mở — vd trang Settings — để WebView2 spawn + mở cổng).

    CDP trả giá trị cookie NGUYÊN VĂN: không dính giải mã v10, không dính 32-byte prefix, không phụ
    thuộc Chromium đã flush xuống đĩa chưa. Nhờ vậy lấy được cookie NGAY (trước cả log-out-all).

    `expect_name`: tên tài khoản vừa tạo; có thì chỉ nhận cookie mà API xác thực đúng tên đó.
    Trả về (cookie, name) hoặc None nếu hết giờ / chưa khớp.
    """
    deadline = time.time() + timeout
    want = expect_name.lower() if expect_name else None
    # Chờ cổng debug mở (WebView2 spawn trễ, chỉ khi có trang web). Không chờ suông cả timeout.
    while not _cdp_up(port):
        if should_cancel and should_cancel():
            return None
        if time.time() >= deadline:
            log(f"Cổng debug {port} chưa mở (chưa có trang web roblox nào để WebView2 spawn?).")
            return None
        time.sleep(0.5)

    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        log(f"Thiếu playwright để đọc cookie qua CDP: {exc}")
        return None

    seen_any = False
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
            try:
                while True:
                    if should_cancel and should_cancel():
                        return None
                    for ctx in browser.contexts:
                        try:
                            cookies = ctx.cookies(["https://www.roblox.com",
                                                   "https://auth.roblox.com"])
                        except Exception:
                            cookies = []
                        for c in cookies:
                            if c.get("name") != ".ROBLOSECURITY" or not c.get("value"):
                                continue
                            val = c["value"]
                            seen_any = True
                            who = whoami(val)
                            if not who or not who[0]:
                                continue  # cookie có nhưng API chưa xác thực (đang tạo dở): chờ thêm
                            uid, name = who
                            if want and (name or "").lower() != want:
                                continue  # không phải tài khoản vừa tạo
                            return val, name
                    if time.time() >= deadline:
                        if not seen_any:
                            log("Nối được CDP nhưng không thấy .ROBLOSECURITY (app chưa đăng nhập?).")
                        elif want:
                            log(f"Có cookie qua CDP nhưng chưa khớp '{expect_name}' trong {timeout}s.")
                        return None
                    time.sleep(1.0)
            finally:
                try:
                    browser.close()
                except Exception:
                    pass
    except Exception as exc:
        log(f"Lỗi đọc cookie qua CDP: {type(exc).__name__}: {exc}")
        return None


def save_to_file(path, username, password, cookie):
    """Ghi 'username:password:cookie' (nguyên văn) vào `path`, mỗi tài khoản một dòng."""
    with open(path, "a", encoding="utf-8") as f:
        f.write(f"{username}:{password or ''}:{cookie}\n")


def clear_local_session():
    """Xóa cookie phiên roblox trong WebView2 trên đĩa để 'đăng xuất CỤC BỘ' — KHÔNG gọi API logout
    của Roblox, nên token .ROBLOSECURITY đã lưu vào file KHÔNG bị hết hạn (khác hẳn bấm Log Out trong
    app hay 'Log Out of All Other Sessions' vốn hủy token phía server). PHẢI gọi khi Roblox đã TẮT
    (file Cookies lúc đó không bị khoá). Trả về số dòng cookie đã xóa."""
    if not os.path.exists(COOKIES_DB):
        return 0
    con = sqlite3.connect(COOKIES_DB)
    try:
        cur = con.execute("DELETE FROM cookies WHERE host_key LIKE '%roblox%'")
        con.commit()
        return cur.rowcount
    finally:
        con.close()
