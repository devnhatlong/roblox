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
        nonce, ct = blob[3:15], blob[15:]
        return AESGCM(key).decrypt(nonce, ct, None).decode("utf-8", "replace")
    return _dpapi_unprotect(blob).decode("utf-8", "replace")  # cookie cũ: DPAPI trực tiếp


def _read_all_roblosecurity():
    """Trả về danh sách giá trị .ROBLOSECURITY đã giải mã trong DB (mới/dài nhất trước)."""
    if not os.path.exists(COOKIES_DB) or not os.path.exists(LOCAL_STATE):
        return []
    key = _aes_key()
    tmp = os.path.join(tempfile.gettempdir(), "rbx_cookies_read.db")
    shutil.copy2(COOKIES_DB, tmp)
    try:
        con = sqlite3.connect(tmp)
        try:
            rows = con.execute(
                "SELECT encrypted_value FROM cookies WHERE name='.ROBLOSECURITY' "
                "ORDER BY last_update_utc DESC").fetchall()
        finally:
            con.close()
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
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


def save_to_file(path, username, password, cookie):
    """Ghi 'username:password:cookie' (nguyên văn) vào `path`, mỗi tài khoản một dòng."""
    with open(path, "a", encoding="utf-8") as f:
        f.write(f"{username}:{password or ''}:{cookie}\n")
