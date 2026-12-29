"""
Tìm và bấm nút trong cửa sổ Roblox bằng cách ĐỌC CHỮ (OCR có sẵn của Windows),
không cần ảnh chụp nút. Có thể chạy khi cửa sổ Roblox bị che hoặc thu nhỏ.

Cách hoạt động:
  1. Tìm cửa sổ Roblox theo tên tiến trình / tiêu đề.
  2. Chụp nội dung cửa sổ bằng PrintWindow (chụp được cả khi bị cửa sổ khác che).
  3. Đọc chữ, tìm dòng "Create Account" / "Log In".
  4. Bấm:
       - background: gửi thông điệp chuột thẳng vào cửa sổ, KHÔNG đụng chuột thật,
         KHÔNG đưa Roblox lên trước.
       - foreground: đưa Roblox lên trước, bấm bằng chuột thật, rồi trả lại cửa sổ cũ.

Cách dùng:
    python ocr_click.py --text "Create Account"
    python ocr_click.py --text "Log In" --mode foreground
    python ocr_click.py --text "Create Account" --text "Date"   # bấm lần lượt
    python ocr_click.py --text "Create Account" --text "Date" --scroll 2020:2013
                                               # ... rồi để chuột ở 2020, lăn lên tới khi thấy 2013
    python ocr_click.py --text "Create Account" --text "Date" --scroll 2020:2013 --text "Confirm Birthday"
                                               # ... rồi bấm "Confirm Birthday"
    python ocr_click.py ... --text "Confirm Birthday" --type "Don't use your real name"
                                               # ... rồi bấm ô tên, gõ tên tiếp theo trong names.txt
    python ocr_click.py ... --type "Don't use your real name" --password "At least 8 characters"
                                               # ... rồi bấm ô mật khẩu, gõ PASSWORD
    python ocr_click.py --text More --scroll-down ":Log Out" --text "Log Out" --text "Log Out#-1"
                                               # bấm More, lăn xuống tới khi thấy Log Out, bấm,
                                               # rồi bấm nút Log Out dưới cùng trong hộp xác nhận
    python ocr_click.py ... --done-if "Create Account" --open-url "https://www.roblox.com/my/account#!/security"
        --type-username "Username, email, or phone#-1" --password "Password#2" --text "Sign in#-1"
                                               # thoát được thì dừng; không thì đăng nhập trên web
    python ocr_click.py ... --scroll-down "Search:Log Out of All Other Sessions"
        --text "Log Out of All Other Sessions" --text "Log Out" --click-rightmost Search
        --text Logout --text "Accept Risk of Losing Account and Log Out"
                                               # ... đăng xuất mọi thiết bị rồi đăng xuất trên web
    python ocr_click.py --list                 # chỉ in ra các chữ đọc được, không bấm
"""
import argparse
import ctypes
from ctypes import wintypes
import os
import re
import sys
import threading
import time
from typing import Any, Callable, Optional, Tuple

from PIL import Image

# Thư mục chứa dữ liệu (names.txt, names_used.txt, debug/...): cạnh file .py, hoặc cạnh file
# .exe khi chạy bản đóng gói (PyInstaller giải nén code vào thư mục tạm).
BASE_DIR = (os.path.dirname(sys.executable) if getattr(sys, "frozen", False)
            else os.path.dirname(os.path.abspath(__file__)))

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# Mật khẩu gõ vào ở bước --password.
PASSWORD = "123456kl"

# True: đưa Roblox lên trước và để nguyên ở đó (để xem nó chạy), không trả lại cửa sổ cũ,
# không trả chuột về chỗ cũ, không thu nhỏ lại khi xong.
# False: chỉ chớp Roblox lên lúc bấm rồi trả lại cửa sổ/chuột như cũ.
STAY_IN_FRONT = True




# ---------------------------------------------------------------- tạm dừng / dừng
class StopRequested(Exception):
    """Ném ra khi người dùng bấm dừng hẳn (CONTROL.stop())."""


class _Control:
    """Điều khiển quy trình từ luồng khác (giao diện, phím tắt): tạm dừng, tiếp tục, dừng.
    Các bước gọi check()/_sleep() ở những chỗ chờ; không chen vào giữa lúc nhấn-nhả chuột
    hay đang gõ phím. Thời gian tạm dừng không bị tính vào thời gian chờ (xem _now())."""

    def __init__(self):
        self._paused = threading.Event()
        self._stopped = threading.Event()
        self.paused_total = 0.0

    def reset(self):
        self._paused.clear()
        self._stopped.clear()

    def pause(self):
        self._paused.set()

    def resume(self):
        self._paused.clear()

    def stop(self):
        self._stopped.set()
        self._paused.clear()

    @property
    def paused(self):
        return self._paused.is_set()

    @property
    def stopped(self):
        return self._stopped.is_set()

    def check(self):
        """Đang tạm dừng thì chờ tới khi tiếp tục; đã bấm dừng thì ném StopRequested."""
        if self._paused.is_set():
            start = time.time()
            while self._paused.is_set() and not self._stopped.is_set():
                time.sleep(0.1)
            self.paused_total += time.time() - start
        if self._stopped.is_set():
            raise StopRequested()


CONTROL = _Control()


def _now():
    """Đồng hồ dùng cho hạn chờ: không tính thời gian đang tạm dừng."""
    return time.time() - CONTROL.paused_total


def _sleep(seconds):
    """Ngủ `seconds` giây nhưng vẫn nghe lệnh tạm dừng/dừng."""
    CONTROL.check()
    end = _now() + seconds
    while True:
        left = end - _now()
        if left <= 0:
            break
        time.sleep(min(left, 0.05))
        CONTROL.check()


# Quy trình đầy đủ: tạo tài khoản, tắt Roblox, đăng xuất mọi phiên qua web, rồi mở lại Roblox.
DEFAULT_FLOW = [
    ("click", "Create Account"),
    ("click", "Date"),
    ("year", "2020", "2012"),  # đọc năm đang chọn và tự xác định chiều lăn
    ("click", "Confirm Birthday"),
    ("type", "Don't use your real name"),
    ("password", "At least 8 characters"),
    ("click", "Create Account#-1"),
    # Popup "Stay in the game", hoặc màn hình Home (chữ "For you", nhãn "Unchecked" cạnh tên)
    # hiện ra là tài khoản đã tạo xong: chờ một trong số đó rồi mới tắt Roblox.
    # Nếu có "Press and hold", chờ người dùng xác minh xong rồi tiếp tục chờ màn hình này.
    ("wait", "Stay in the game|For you|Unchecked|Home|Charts|Marketplace", "90"),
    ("close_roblox",),
    ("get_cookie_logout",),      # BoneVN Get Cookie -> Bypass Cookie FR -> Chromium logout all
    ("roblox",),                    # mở lại Roblox
    # Màn hình Create Account hiện ra là đã thoát xong (chờ lâu vì app vừa mở lại).
    ("wait", "Create Account", "90"),
]

# Kịch bản v2: chạy trên bản Roblox Player (cài từ web, ...\Roblox\Versions\RobloxPlayerBeta.exe)
# thay vì bản Microsoft Store. Tạo tài khoản như kịch bản gốc, rồi đăng xuất ngay trong app
# (không tắt Roblox, không lấy cookie) và chờ màn hình Create Account cho tài khoản kế tiếp.
V2_FLOW = DEFAULT_FLOW[:8] + [
    ("click_menu",),                                 # nút menu 3 gạch (chấm xanh) góc trên-trái
    ("scroll", "Friends", "=Sign out", "down", "3"),  # lăn bảng menu xuống tới "Sign out"
    ("click", "=Sign out"),
    ("click", "Log out anyway"),                     # popup "Don't Get Locked Out!"
    ("wait", "Create Account", "90"),
]

# Kịch bản v3: chạy trên bản Microsoft Store như kịch bản gốc, KHÔNG lấy cookie (đọc cookie trên
# đĩa không lấy được; muốn có cookie thì dùng v4). Tạo xong (qua check human) thì tắt popup quảng
# cáo, đăng xuất mọi phiên khác ngay trong app (More -> Settings -> Security -> Log Out of All
# Other Sessions), rồi đăng xuất ngay trong app (More -> Log Out) để về trang Create Account,
# không tắt game.
# Bước chọn năm giống kịch bản gốc: vẫn có lúc hộp ngày sinh mở ra trống ("----  --  ----"),
# nên phải dò cột trống và lăn từng cột trước khi chọn năm.
V3_FLOW = DEFAULT_FLOW[:8] + [
    ("dismiss_popups",),   # tắt popup quảng cáo (Dismiss / Not now / dấu X / bấm ra ngoài)
    # Vào Settings: có mục "More" ở thanh bên trái thì More -> lăn tới Settings; không có (vd Roblox
    # Player) thì bấm menu ☰ -> Settings (open_settings).
    ("open_settings",),
    ("click", "=Security"),
    ("wait", "Enhanced protection|Two-step verification", "60"),
    ("scroll", "Enhanced protection", "Log Out of All Other Sessions", "down", "4"),
    ("click", "Log Out of All Other Sessions"),
    ("click", "=Log Out"),                                # popup "Are you sure?"
    ("wait_gone", "logged out of all other sessions", "30"),  # chờ popup tắt hẳn
    # Sau khi đã log out all: đăng xuất ngay trong app (sign_out_store): bấm dấu X góc trên-trái,
    # More, lăn xuống cuối rồi bấm Log Out / Exit. Nếu bước nào không được thì tự kill Roblox và mở lại.
    ("sign_out_store",),
    ("wait", "Create Account", "90"),
]

# Kịch bản v4 (trước gọi là v3-CDP): như v3 nhưng LẤY COOKIE qua CDP (đọc .ROBLOSECURITY SỐNG từ bộ
# nhớ WebView2). Cổng debug WebView2 được bật TRƯỚC khi Roblox khởi động (app.py lo việc này: bật
# env + mở lại Roblox ở đầu run, tắt env ở cuối).
#   - Đọc được NGAY cả khi trang Security CÒN MỞ (CDP đọc bộ nhớ, không dính khoá file / flush đĩa /
#     giải mã) -> chỉ cần vào Security MỘT LẦN, đọc cookie xong làm luôn log-out-all tại đó.
#   - Lấy cookie SỐNG TRƯỚC log-out-all (log-out-all làm cookie bắt sau đó hết hạn).
# An toàn check human: cổng chỉ MỞ suông lúc signup (không có client CDP nối vào), chỉ nối CDP ở bước
# save_cookie_cdp (sau signup, tại trang Security) nên không rớt check human (đã kiểm chứng tay).
V4_FLOW = DEFAULT_FLOW[:8] + [
    ("dismiss_popups",),
    # Vào Security: WebView2 spawn (mở cổng debug) + tài khoản đã đăng nhập -> cookie sống trong bộ nhớ.
    ("open_settings",),        # More -> Settings, hoặc menu ☰ -> Settings
    ("click", "=Security"),
    ("wait", "Enhanced protection|Two-step verification", "60"),  # chờ trang web load xong
    ("save_cookie_cdp",),      # ← LẤY COOKIE qua CDP (trang còn mở cũng được), TRƯỚC log-out-all
    # Ngay tại trang Security này làm luôn "Log Out of All Other Sessions" (cookie đã lưu an toàn).
    ("scroll", "Enhanced protection", "Log Out of All Other Sessions", "down", "4"),
    ("click", "Log Out of All Other Sessions"),
    ("click", "=Log Out"),                                # popup "Are you sure?"
    ("wait_gone", "logged out of all other sessions", "30"),
    # Đăng xuất AN TOÀN về Create Account (không gọi API logout): tắt Roblox, xóa cookie phiên cục bộ,
    # mở lại. Roblox mở lại vẫn kèm cổng debug vì env còn bật suốt run.
    ("local_logout_store",),
    ("wait", "Create Account", "90"),
]

# Bản Roblox đang làm việc: "store" (Microsoft Store / GDK) hoặc "player" (Roblox Player từ web).
# Quyết định bản nào được mở, tìm cửa sổ và tắt.
ROBLOX_VARIANT = "store"

ROBLOX_PROCESSES = {"robloxplayerbeta.exe", "windows10universal.exe", "roblox.exe"}

PW_CLIENTONLY = 0x1
PW_RENDERFULLCONTENT = 0x2
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
MK_LBUTTON = 0x0001
SW_SHOWNOACTIVATE = 4
SW_MINIMIZE = 6
SW_RESTORE = 9
HWND_BOTTOM = 1
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x1, 0x2, 0x10
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsWindow.argtypes = [wintypes.HWND]
user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.SendInput.argtypes = [wintypes.UINT, ctypes.c_void_p, ctypes.c_int]
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
user32.GetForegroundWindow.restype = wintypes.HWND
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.ChildWindowFromPointEx.argtypes = [wintypes.HWND, wintypes.POINT, wintypes.UINT]
user32.ChildWindowFromPointEx.restype = wintypes.HWND
user32.MapWindowPoints.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.POINTER(wintypes.POINT), wintypes.UINT]
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                            ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                ctypes.POINTER(wintypes.DWORD)]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]


def enable_dpi_awareness():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


# ---------------------------------------------------------------- tìm cửa sổ
def _process_path(pid):
    """Đường dẫn file chạy của tiến trình `pid` (viết thường), hoặc "" nếu không đọc được."""
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value.lower()
        return ""
    finally:
        kernel32.CloseHandle(h)


def _process_name(pid):
    return _process_path(pid).rsplit("\\", 1)[-1]


def _is_player_path(path):
    """File chạy thuộc bản Roblox Player cài từ web (...\\Roblox\\Versions\\...)."""
    return "\\roblox\\versions\\" in path


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260)]


TH32CS_SNAPPROCESS = 0x2
kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]


def _parent_map():
    """{pid: pid cha} của mọi tiến trình đang chạy."""
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == wintypes.HANDLE(-1).value:
        return {}
    parents = {}
    try:
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        ok = kernel32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            parents[entry.th32ProcessID] = entry.th32ParentProcessID
            ok = kernel32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snap)
    return parents


def _with_descendants(pids):
    """`pids` cùng mọi tiến trình con, cháu của chúng (vd msedgewebview2.exe mà Roblox mở để
    hiện trang Settings -> Security: file chạy nằm ngoài thư mục Roblox nhưng còn sống là
    Windows vẫn coi game đang chạy -> mở lại báo "already running" 0x800705b4)."""
    result = list(pids)
    if not result:
        return result
    children = {}
    for pid, parent in _parent_map().items():
        if pid != parent:
            children.setdefault(parent, []).append(pid)
    seen = set(result)
    i = 0
    while i < len(result):
        for child in children.get(result[i], ()):
            if child not in seen:
                seen.add(child)
                result.append(child)
        i += 1
    return result


def _roblox_pids():
    """Mọi tiến trình của Roblox: các file chạy trong thư mục cài app Roblox (RobloxPlayerBeta,
    RobloxCrashHandler, gamelaunchhelper...) cùng các tiến trình con của chúng (WebView2...).
    ROBLOX_VARIANT == "player": chỉ lấy bản Player (để không tắt nhầm bản Microsoft Store)."""
    return _with_descendants(_roblox_own_pids())


def _roblox_own_pids():
    """Các tiến trình có file chạy nằm trong thư mục cài app Roblox (không kể tiến trình con)."""
    psapi = ctypes.WinDLL("psapi")
    arr = (wintypes.DWORD * 4096)()
    needed = wintypes.DWORD()
    if not psapi.EnumProcesses(arr, ctypes.sizeof(arr), ctypes.byref(needed)):
        return []
    pids = []
    for pid in arr[:needed.value // ctypes.sizeof(wintypes.DWORD)]:
        path = _process_path(pid)
        if not path:
            continue
        # Bản Microsoft Store (GDK) nằm trong C:\XboxGames\Roblox\ (hoặc WindowsApps\
        # ROBLOXCorporation.*); bản tải từ web
        # nằm trong ...\Roblox\Versions\. (Không lấy theo chữ "roblox" chung chung để khỏi
        # tắt nhầm python của chính tool này nếu nó nằm trong thư mục tên Roblox.)
        if ROBLOX_VARIANT == "player":
            if _is_player_path(path):
                pids.append(pid)
        elif ("\\windowsapps\\robloxcorporation." in path or "\\roblox\\versions\\" in path
                or "\\xboxgames\\roblox\\" in path
                or path.endswith("\\robloxplayerbeta.exe")):
            pids.append(pid)
    return pids


def _window_title(hwnd):
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def find_roblox_window():
    """Trả về HWND cửa sổ Roblox lớn nhất (kể cả đang thu nhỏ), hoặc None."""
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        path = _process_path(pid.value)
        name = path.rsplit("\\", 1)[-1]
        title = _window_title(hwnd)
        if ROBLOX_VARIANT == "player" and not _is_player_path(path):
            return True  # v2: bỏ qua cửa sổ của bản Microsoft Store
        if name in ROBLOX_PROCESSES or title == "Roblox":
            r = wintypes.RECT()
            user32.GetClientRect(hwnd, ctypes.byref(r))
            # Bỏ cửa sổ phụ 0x0; cửa sổ đang thu nhỏ cũng có client 0x0 nhưng vẫn giữ.
            if r.right * r.bottom > 0 or user32.IsIconic(hwnd):
                found.append((r.right * r.bottom, hwnd))
        return True

    user32.EnumWindows(cb, 0)
    if not found:
        return None
    found.sort(reverse=True)
    return found[0][1]


# ---------------------------------------------------------------- chụp cửa sổ
class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", ctypes.c_long), ("biYPelsPerMeter", ctypes.c_long),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


def unminimize_in_background(hwnd):
    """Nếu cửa sổ đang thu nhỏ: khôi phục nhưng đẩy xuống dưới cùng, không lấy focus.
    (Cửa sổ thu nhỏ thì Windows không vẽ nên không chụp/bấm được.) Trả về True nếu đã khôi phục."""
    if not user32.IsIconic(hwnd):
        return False
    if STAY_IN_FRONT:
        user32.ShowWindow(hwnd, SW_RESTORE)
        bring_to_front(hwnd)
        time.sleep(1.0)  # chờ Roblox vẽ lại
        return False  # để hiện luôn, không thu nhỏ lại khi xong
    user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
    user32.SetWindowPos(hwnd, HWND_BOTTOM, 0, 0, 0, 0, SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE)
    time.sleep(1.0)  # chờ Roblox vẽ lại
    return True


def capture_window(hwnd):
    """Chụp vùng client của cửa sổ, kể cả khi bị cửa sổ khác che. Trả về ảnh PIL."""
    r = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(r))
    w, h = r.right, r.bottom
    if w <= 0 or h <= 0:
        raise RuntimeError("Cửa sổ Roblox có kích thước 0 (đang thu nhỏ?).")

    hwnd_dc = user32.GetDC(hwnd)
    mem_dc = gdi32.CreateCompatibleDC(hwnd_dc)
    bmp = gdi32.CreateCompatibleBitmap(hwnd_dc, w, h)
    old = gdi32.SelectObject(mem_dc, bmp)
    try:
        user32.PrintWindow(hwnd, mem_dc, PW_CLIENTONLY | PW_RENDERFULLCONTENT)
        bmi = _BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(bmi)
        bmi.biWidth, bmi.biHeight = w, -h  # âm = ảnh từ trên xuống
        bmi.biPlanes, bmi.biBitCount = 1, 32
        buf = ctypes.create_string_buffer(w * h * 4)
        gdi32.GetDIBits(mem_dc, bmp, 0, h, buf, ctypes.byref(bmi), 0)
        return Image.frombuffer("RGB", (w, h), buf, "raw", "BGRX", 0, 1)
    finally:
        gdi32.SelectObject(mem_dc, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(hwnd, hwnd_dc)


def is_blank(img):
    lo, hi = img.convert("L").getextrema()
    return hi - lo < 8


def screen_changed(before, after, threshold=0.01):
    """True nếu hơn `threshold` (tỉ lệ) số điểm ảnh đổi rõ rệt, vd khi mở danh sách chọn."""
    from PIL import ImageChops

    if before.size != after.size:
        return True
    diff = ImageChops.difference(before.convert("L"), after.convert("L"))
    diff = diff.point(lambda v: 255 if v > 30 else 0)
    changed = diff.histogram()[255]
    return changed > threshold * before.width * before.height


def wait_screen_stable(hwnd, quiet=1.0, timeout=12, threshold=0.002):
    """Chờ cửa sổ `hwnd` đứng yên (không đổi trong `quiet` giây liền), tối đa `timeout` giây,
    vd chờ trang web tải xong / phóng to xong rồi mới đọc vị trí chữ để bấm."""
    deadline = time.time() + timeout
    try:
        prev = capture_window(hwnd)
    except RuntimeError:
        return False
    still_since = time.time()
    while time.time() < deadline:
        _sleep(0.25)
        try:
            cur = capture_window(hwnd)
        except RuntimeError:
            return False
        if screen_changed(prev, cur, threshold):
            still_since = time.time()
        elif time.time() - still_since >= quiet:
            return True
        prev = cur
    return False


# ---------------------------------------------------------------- đọc chữ
def _norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def read_lines(img, lang="en"):
    """Đọc chữ trong ảnh. Trả về list (text, (x, y, w, h)) theo tọa độ ảnh gốc."""
    import winocr

    scale = 2 if img.width < 1600 else 1  # phóng to giúp OCR đọc chữ nhỏ tốt hơn
    src = img.resize((img.width * scale, img.height * scale), Image.LANCZOS) if scale > 1 else img
    result = winocr.recognize_pil_sync(src, lang)
    lines = []
    for line in result["lines"]:
        rects = [wd["bounding_rect"] for wd in line["words"]]
        if not rects:
            continue
        x0 = min(r["x"] for r in rects)
        y0 = min(r["y"] for r in rects)
        x1 = max(r["x"] + r["width"] for r in rects)
        y1 = max(r["y"] + r["height"] for r in rects)
        lines.append((line["text"], (x0 / scale, y0 / scale, (x1 - x0) / scale, (y1 - y0) / scale)))
    return lines


def read_lines_zoom(img, lang="en"):
    """Đọc lại phần giữa ảnh (bỏ 1/6 mỗi bên) ở cỡ phóng to: Windows OCR hay bỏ sót chữ nhỏ
    trong ảnh lớn, vd link gạch chân "Accept Risk of Losing Account and Log Out" trong hộp
    thoại. Tọa độ trả về theo ảnh gốc."""
    left, right = img.width // 6, img.width * 5 // 6
    lines = read_lines(img.crop((left, 0, right, img.height)), lang)
    return [(t, (x + left, y, w, h)) for t, (x, y, w, h) in lines]


# Một nút có thể ghi chữ khác nhau tùy phiên bản Roblox.
TEXT_ALIASES = {
    "log in": ["Log In", "Sign In", "Login"],
    "sign in": ["Sign In", "Log In", "Login"],
}


def _split_index(target):
    """Tách "Create Account#2" thành ("Create Account", 2). Không có #số thì số là None."""
    m = re.fullmatch(r"(.*?)\s*#(-?\d+)", target.strip())
    if m and int(m.group(2)) != 0:
        return m.group(1), int(m.group(2))
    return target, None


def find_text(lines, target):
    """Tìm dòng khớp `target` (hoặc chữ tương đương trong TEXT_ALIASES). Ưu tiên khớp
    nguyên dòng (để "Log In" không trúng "Log in to Roblox"), sau đó mới tới dòng có chứa.
    Khi có nhiều chỗ khớp, chúng được xếp từ trên xuống; thêm "#số" vào cuối `target` để
    chọn chỗ thứ mấy: "Create Account#2" = chỗ thứ 2, "Create Account#-1" = chỗ dưới cùng.
    Không có #số thì lấy chỗ trên cùng. Trả về tâm (x, y) hoặc None."""
    box = find_text_box(lines, target)
    if box:
        x, y, w, h = box
        return int(x + w / 2), int(y + h / 2)
    return None


def find_text_box(lines, target):
    """Giống find_text nhưng trả về khung chữ (x, y, w, h) hoặc None.
    Bắt đầu `target` bằng "=" (vd "=Log Out") để CHỈ nhận dòng ghi đúng chữ đó, không lấy
    tạm dòng có chứa nó (vd không nhầm sang nút "Log Out of All Other Sessions").
    "A|B": thử A trước, không thấy thì thử B (vd hai kiểu trang đăng nhập của Roblox)."""
    if "|" in target:
        for alt in target.split("|"):
            box = find_text_box(lines, alt)
            if box:
                return box
        return None
    exact_only = target.startswith("=")
    target, index = _split_index(target.lstrip("="))
    targets = [_norm(t) for t in TEXT_ALIASES.get(target.lower().strip(), [target])]
    exact = [b for t in targets for text, b in lines if _norm(text) == t]
    partial = [] if exact_only else [b for t in targets for text, b in lines if t in _norm(text)]
    for group in (exact, partial):
        group = sorted(set(group), key=lambda b: (b[1], b[0]))  # từ trên xuống
        if index is None:
            pick = group[0] if group else None
        elif index > 0:
            pick = group[index - 1] if len(group) >= index else None
        else:
            pick = group[index] if len(group) >= -index else None
        if pick:
            return pick
    return None


def find_rightmost_icon(img, box, dark=170, margin=20, gap=4):
    """Tìm biểu tượng (cụm điểm tối) nằm ngoài cùng bên phải, cùng hàng với dòng chữ `box`
    (x, y, w, h), vd bánh răng trên thanh đầu trang cùng hàng với ô "Search".
    Bỏ qua `margin` điểm ảnh sát mép phải (thanh cuộn của trình duyệt).
    Trả về tâm (x, y) theo tọa độ ảnh, hoặc None."""
    gray = img.convert("L")
    px = gray.load()
    W, H = gray.size
    x, y, w, h = box
    y0, y1 = max(int(y - 1.5 * h), 0), min(int(y + 2.5 * h), H)

    def col_dark(cx):
        return any(px[cx, yy] < dark for yy in range(y0, y1))

    stop = int(x + w)
    cx = W - 1 - margin
    while cx > stop and not col_dark(cx):
        cx -= 1
    if cx <= stop:
        return None
    right = left = cx
    blank = 0
    while cx > stop:
        if col_dark(cx):
            left, blank = cx, 0
        else:
            blank += 1
            if blank > gap:
                break
        cx -= 1
    ys = [yy for xx in range(left, right + 1) for yy in range(y0, y1) if px[xx, yy] < dark]
    return (left + right) // 2, (min(ys) + max(ys)) // 2


def find_menu_button(img, lines, dark=120):
    """Tìm nút menu 3 gạch (có chấm xanh) trên thanh bên trái màn hình Home của app Roblox.
    Nút không có chữ nên lấy mốc là nhãn "Home" ở thanh bên trái: dò điểm tối từ nhãn đi lên
    theo đúng cột đó: cụm thứ nhất là icon ngôi nhà, cụm thứ hai là nút 3 gạch.
    Trả về (tâm (x, y), có_chấm_xanh) theo tọa độ ảnh, hoặc (None, False)."""
    W, H = img.size
    # Nhãn "Home" của thanh bên (nằm sát mép trái), không phải chữ Home ở chỗ khác.
    boxes = sorted((b for t, b in lines if _norm(t) == "home" and b[0] < W * 0.2),
                   key=lambda b: b[0])
    if not boxes:
        return None, False
    x, y, w, h = boxes[0]
    rgb = img.convert("RGB")
    px = rgb.convert("L").load()
    cx = int(x + w / 2)
    half = max(int(w), 12)  # cột dò rộng bằng chữ "Home" (icon rộng cỡ đó)
    x0, x1 = max(cx - half, 0), min(cx + half, W - 1)

    def row_dark(yy):
        return any(px[xx, yy] < dark for xx in range(x0, x1 + 1))

    # Gom các hàng tối thành cụm, đi từ trên nhãn lên trên; khe hở nhỏ (giữa 3 gạch) không
    # tách cụm.
    gap_max = max(int(h * 0.8), 4)
    clusters, cur, blank = [], None, 0
    for yy in range(int(y) - 2, -1, -1):
        if row_dark(yy):
            cur = [yy, yy] if cur is None else [yy, cur[1]]
            blank = 0
        elif cur is not None:
            blank += 1
            if blank > gap_max:
                clusters.append(cur)
                cur, blank = None, 0
                if len(clusters) >= 2:
                    break
    if cur is not None and len(clusters) < 2:
        clusters.append(cur)
    if len(clusters) < 2:
        return None, False
    top, bottom = clusters[1]
    xs = [xx for yy in range(top, bottom + 1) for xx in range(x0, x1 + 1) if px[xx, yy] < dark]
    mx, my = (min(xs) + max(xs)) // 2, (top + bottom) // 2
    # Chấm xanh: điểm ảnh xanh dương quanh góc trên-phải của nút.
    cp = rgb.load()
    size = bottom - top + 1
    blue = any(b > 180 and r < 120 and b - g > 40
               for yy in range(max(top - size, 0), min(my + 1, H))
               for xx in range(mx, min(max(xs) + size, W))
               for r, g, b in [cp[xx, yy]])
    return (mx, my), blue


# Chữ chỉ có trong bảng menu (khớp đúng cả dòng). KHÔNG dùng "Friends": màn hình Home cũng có
# mục "Friends" và nút "Add Friends" -> báo nhầm là menu đã mở trong khi popup vẫn còn.
MENU_OPENED = ["Buy Robux", "=Communities", "=Inventory", "=Trades", "=Sign out",
               "=Switch accounts"]
# Nút tắt của các popup quảng cáo hiện đè lên màn hình Home (vd "Spawn effects are here").
HOME_POPUP_BUTTONS = ["=Dismiss", "=Not now", "=Maybe later", "=No thanks"]
HOME_POPUP_WAIT = 4  # chờ popup hiện ra (nó hay hiện trễ vài giây sau khi vào Home)
# Tiêu đề các popup KHÔNG có nút tắt bằng chữ (chỉ có dấu X và nút "Continue"): tắt bằng dấu X,
# KHÔNG bấm Continue (vd "Free item with an age check" -> Continue là sang xác minh tuổi).
# Popup lạ (tiêu đề không có ở đây) mà có nút "Continue" cũng được nhận ra (lấy nút đó làm mốc).
HOME_POPUP_TITLES = ["Free item with an age check", "Spawn effects are here",
                     "Roblox is now Roblox",  # "Roblox is now Roblox - VN!": X nằm bên trái
                     "Stay in the game"]       # nút "Unlock" (sang xác minh tuổi): không bấm
# Nút chính của popup lạ (tiêu đề chưa có trong danh sách trên): chỉ dùng làm mốc để tìm dấu X,
# KHÔNG bấm các nút này.
HOME_POPUP_MAIN_BUTTONS = ["=Continue", "=Unlock"]


def _find_popup_x(img, lines, title_box):
    """Dấu X của popup có tiêu đề (hoặc nút "Continue") `title_box` (x, y, w, h): OCR thường
    đọc dấu X thành chữ "x"; lấy chữ "x" nằm phía trên mốc hoặc cùng hàng với mốc (X cạnh tiêu
    đề, bên trái hay bên phải đều được), trong khoảng ngang của popup. Không có thì dò bằng
    điểm ảnh (find_close_button)."""
    tx, ty, tw, th = title_box
    cands = []
    for t, (x, y, w, h) in lines:
        if _norm(t) != "x" or w > 30 or h > 30:
            continue
        cx, cy = x + w / 2, y + h / 2
        # Không xa quá 2 bên mốc (bỏ dấu x của thẻ khác trên Home, nằm dưới mốc).
        if tx - 150 < cx < tx + tw + 160 and ty - 320 < cy < ty + th and cy > 5:
            cands.append((ty - cy, (int(cx), int(cy))))
    if cands:
        return max(cands)[1]  # dấu X ở góc trên của popup: chữ "x" cao nhất trong vùng đó
    return find_close_button(img, title_box)


def _has_overlay(img):
    """Màn hình đang bị phủ lớp tối của popup: dải sát mép trên (chỗ trống của Home, nền trắng
    ~255) chuyển sang xám (~132). Dùng để phân biệt popup thật với thẻ quảng cáo cùng tiêu đề
    nằm sẵn trên màn hình Home (thẻ đó có cả chữ "Continue" nhưng không làm tối nền)."""
    if img is None:
        return False
    gray = img.convert("L")
    px = gray.load()
    W, H = gray.size
    # Đo dải sát mép trên và cột sát mép phải (popup cao gần hết màn hình vẫn chừa lại phần
    # mép); chỉ đếm điểm đúng màu xám của lớp phủ (~132).
    y = max(int(H * 0.03), 8)
    pts = [(int(W * k / 20), y) for k in range(2, 20)]
    pts += [(int(W * 0.985), int(H * k / 20)) for k in range(1, 20)]
    return sum(112 <= px[x, yy] <= 152 for x, yy in pts) >= 4


def _popup_anchor(lines, img=None):
    """Mốc của popup đang đè lên Home: (tên, khung chữ) của tiêu đề đã biết, hoặc của nút
    "Continue" (popup lạ). Không có lớp phủ tối (chỉ là thẻ trên Home) hoặc không có popup
    thì None. `img` None: bỏ qua kiểm tra lớp phủ."""
    if img is not None and not _has_overlay(img):
        return None
    for title in HOME_POPUP_TITLES:
        box = find_text_box(lines, title)
        if box:
            return title, box
    for btn in HOME_POPUP_MAIN_BUTTONS:
        box = find_text_box(lines, btn)
        if box:
            return btn.lstrip("="), box
    return None


def _click_outside_popup(hwnd, img, log):
    """Bấm ra ngoài popup: một điểm thuộc lớp phủ xám (~132), ưu tiên mép phải giữa cửa sổ
    rồi dải trên cùng (popup nằm giữa; popup cao gần hết màn hình thì dải trên cùng có thể là
    tiêu đề popup, nên không bấm cố định ở đó). Không thấy điểm xám nào thì bấm mép phải."""
    gray = img.convert("L")
    px = gray.load()
    W, H = gray.size
    pts = [(int(W * 0.985), int(H * k / 20)) for k in (10, 8, 12, 6, 14, 4, 16)]
    pts += [(int(W * k / 20), max(int(H * 0.03), 8)) for k in (19, 18, 1, 2, 17, 3)]
    x, y = next(((x, yy) for x, yy in pts if 112 <= px[x, yy] <= 152), pts[0])
    log(f"Bấm ra ngoài popup tại ({x}, {y}) để tắt.")
    move_mouse_to(hwnd, x, y)
    _sleep(0.3)
    click_foreground(hwnd, x, y)


def _dismiss_home_popup(img, lines, log, state):
    """Đang có popup quảng cáo đè lên Home thì tắt nó: bấm nút tắt bằng chữ ("Dismiss"...);
    không có thì bấm dấu X của popup; bấm X xong popup vẫn còn thì bấm ra ngoài popup.
    Trả về True nếu đã bấm (người gọi chụp lại màn hình để kiểm tra)."""
    hwnd = _target_window(state)
    if not hwnd or img is None:
        return False
    done = False
    for t in HOME_POPUP_BUTTONS:
        if find_text(lines, t):
            log(f"Có popup đè lên màn hình Home: bấm '{t.lstrip('=')}' để tắt.")
            ocr_find_and_click(t, 5, "foreground", log, False, state, retries=2)
            done = True
            break
    anchor = None if done else _popup_anchor(lines, img)
    if anchor:
        name, _ = anchor
        # Popup có thể còn đang trượt/hiện dần: chờ đứng yên rồi dò dấu X trên ảnh mới.
        wait_screen_stable(hwnd, quiet=0.8, timeout=4)
        try:
            img = capture_window(hwnd)
            lines = read_lines(img)
        except RuntimeError:
            pass
        anchor = _popup_anchor(lines, img) or anchor
        pos = _find_popup_x(img, lines, anchor[1])
        if pos:
            log(f"Có popup '{name}': bấm dấu X tại ({pos[0]}, {pos[1]}) để tắt.")
            move_mouse_to(hwnd, *pos)
            _sleep(0.3)
            click_foreground(hwnd, *pos)
            wait_screen_stable(hwnd, quiet=0.8, timeout=4)
            try:
                after_img = capture_window(hwnd)
                after = read_lines(after_img)
            except RuntimeError:
                after_img, after = None, []
            if after_img is not None and _popup_anchor(after, after_img):
                log("Bấm dấu X mà popup vẫn còn.")
                _click_outside_popup(hwnd, img, log)
        else:
            log(f"Có popup '{name}' nhưng không dò được dấu X.")
            save_debug(img, "popup-x", log)
            _click_outside_popup(hwnd, img, log)
        done = True
    if done:
        # Chờ hiệu ứng tắt popup (lớp phủ tối mờ dần) xong: còn lớp phủ thì dò nút ☰ sai.
        wait_screen_stable(hwnd, quiet=1.0, timeout=6)
        _sleep(0.5)
    return done


HOME_POPUP_ANY = HOME_POPUP_BUTTONS + HOME_POPUP_TITLES + HOME_POPUP_MAIN_BUTTONS


def dismiss_home_popups(timeout=30, log=print, dry_run=False, state=None, max_popups=6):
    """Tắt lần lượt các popup quảng cáo đè lên màn hình Home (cùng logic với bước click_menu):
    chờ popup hiện ra (hay hiện trễ vài giây), tắt, rồi chờ xem có popup kế tiếp không.
    Không thấy popup nào nữa thì xong. Luôn trả về True (không có popup cũng không phải lỗi)."""
    state = state if state is not None else {}
    if dry_run:
        return True
    deadline = _now() + timeout
    dismissed = 0
    while _now() < deadline and dismissed < max_popups:
        CONTROL.check()
        if not wait_for_any(HOME_POPUP_ANY, HOME_POPUP_WAIT, lambda *_: None, state):
            break
        hwnd = _target_window(state)
        if not hwnd:
            break
        try:
            img = capture_window(hwnd)
            lines = read_lines(img)
        except RuntimeError:
            break
        if not _dismiss_home_popup(img, lines, log, state):
            break  # chỉ là thẻ trên Home có chữ giống (không có lớp phủ tối): không phải popup
        dismissed += 1
    log(f"Đã tắt {dismissed} popup." if dismissed else "Không có popup nào cần tắt.")
    return True


# Màn hình đã đăng xuất (trang tạo tài khoản).
STORE_SIGNED_OUT = "Create Account|=Log In"
# Chữ chỉ có ở trang More (lưới ô) khi đã lăn xuống cuối: nút "Log Out" nằm ngay trên "Exit".
STORE_MORE_BOTTOM = "=Exit"


def close_security_web(log=print, dry_run=False, state=None):
    """Đóng trang web Security (bấm dấu X góc trên-trái, cùng hàng với tiêu đề "Security") để về
    lại UI gốc của app. Nhờ đóng trang web roblox mà WebView2 NHẢ KHOÁ file Cookies, nên ngay sau
    bước này có thể đọc .ROBLOSECURITY trên đĩa. An toàn nếu trang đã đóng (không thấy thì thôi).
    Trả về True nếu đã xử lý xong (kể cả khi trang vốn đã đóng)."""
    state = state if state is not None else {}
    if dry_run:
        return True
    hwnd = _target_window(state)
    if not hwnd:
        log("Đóng trang Security: không thấy cửa sổ Roblox.")
        return False
    try:
        img = capture_window(hwnd)
        lines = read_lines(img)
    except RuntimeError:
        return False
    title = None
    for t, box in lines:
        if t.strip() == "Security" and box[0] > img.width * 0.3:
            if title is None or box[1] < title[1]:
                title = box  # tiêu đề ở giữa trên cùng, không phải mục "Security" ở cột trái
    if title:
        x, y = 22, int(title[1] + title[3] / 2) - 4
        log(f"Đóng trang Security tại ({x}, {y}) để WebView2 nhả khoá file Cookies.")
        move_mouse_to(hwnd, x, y)
        _sleep(0.3)
        click_foreground(hwnd, x, y)
        wait_screen_stable(hwnd, quiet=0.8, timeout=5)
    else:
        log("Đóng trang Security: không thấy tiêu đề (có thể đã đóng).")
    return True


def local_logout_store(log=print, dry_run=False, state=None):
    """Đăng xuất AN TOÀN cho bản Store mà KHÔNG gọi API logout của Roblox (nhờ vậy cookie đã lưu vào
    accounts_cookies_v3.txt vẫn còn giá trị): tắt hẳn Roblox, XÓA cookie phiên roblox trong WebView2
    trên đĩa (đăng xuất cục bộ), rồi mở lại app — không còn phiên nên về màn Create Account.
    Trả về True nếu mở lại được Roblox."""
    state = state if state is not None else {}
    if dry_run:
        return True
    close_roblox(log, settle=0, graceful=False)
    _sleep(1.0)  # chờ tiến trình thoát hẳn để file Cookies hết khoá trước khi xóa
    try:
        import local_cookie
        n = local_cookie.clear_local_session()
        log(f"Đã xóa {n} cookie roblox cục bộ (đăng xuất không gọi API — token đã lưu giữ nguyên).")
    except Exception as exc:
        log(f"Lỗi xóa cookie cục bộ: {type(exc).__name__}: {exc}")
    state.pop("window", None)
    return bool(open_roblox_and_wait(log))


# Trang Settings (web) có lúc hiện băng đỏ "An unknown error occurred." ở đầu trang: lúc đó trang
# Security không có nút "Log Out of All Other Sessions". Gặp thì tắt hẳn Roblox, mở lại (vẫn còn
# đăng nhập, giống lúc vừa tạo xong tài khoản), tắt popup rồi làm lại từ bước vào Settings; tối đa
# SETTINGS_RESTARTS lần cho mỗi tài khoản.
SETTINGS_ERRORS = ["unknown error occurred"]
SETTINGS_RESTARTS = 3
# Màn hình Home sau khi đăng nhập (như bước chờ tạo xong tài khoản).
HOME_READY = ["Stay in the game", "For you", "Unchecked", "Home", "Charts", "Marketplace"]


def settings_error_on_screen(state=None):
    """Chữ lỗi trong SETTINGS_ERRORS đang hiện trên cửa sổ Roblox, hoặc None."""
    hwnd = _target_window(state)
    if not hwnd:
        return None
    try:
        lines = read_lines(capture_window(hwnd))
    except RuntimeError:
        return None
    return next((t for t in SETTINGS_ERRORS if find_text(lines, t)), None)


def restart_to_home(timeout=30, log=print, state=None):
    """Tắt hẳn Roblox, mở lại, chờ màn hình Home (tài khoản vẫn đăng nhập), tắt popup quảng cáo.
    Trả về True nếu đã về Home; False nếu không mở được hoặc bị về trang Create Account."""
    state = state if state is not None else {}
    close_roblox(log, settle=0, graceful=False)
    state.pop("window", None)
    if not open_roblox_and_wait(log):
        return False
    found = wait_for_any(HOME_READY + ["Create Account"], 90, log, state)
    if found == "Create Account":
        log("Mở lại Roblox thì về trang Create Account (mất phiên đăng nhập): không làm tiếp được.")
        return False
    if not found:
        log("Mở lại Roblox mà không thấy màn hình Home.")
        return False
    dismiss_home_popups(timeout, log, False, state)
    return True


def sign_out_store(log=print, dry_run=False, state=None):
    """Đăng xuất ngay trong app bản Microsoft Store (không tắt game), đang ở trang Security
    (web) sau bước "Log Out of All Other Sessions":
      1) bấm dấu X góc trên-trái đóng trang Security,
      2) bấm "More" ở thanh bên trái,
      3) lăn trang More xuống cuối (tới nút "Log Out" / "Exit"),
      4) bấm "Log Out",
      5) popup "Are you sure you want to log out?": bấm "Log Out" cạnh nút "Cancel",
      6) chờ về trang Create Account.
    Bước nào không được thì tắt hẳn Roblox rồi mở lại (cách cũ) để vẫn về được trang Create
    Account. Trả về True nếu đã về trang tạo tài khoản."""
    state = state if state is not None else {}
    if dry_run:
        return True
    hwnd = _target_window(state)
    if not hwnd:
        log("Đăng xuất: không thấy cửa sổ Roblox.")
        return False

    def screen():
        try:
            img = capture_window(hwnd)
            return img, read_lines(img)
        except RuntimeError:
            return None, []

    def click_at(x, y, what):
        log(f"Đăng xuất: bấm {what} tại ({x}, {y}).")
        move_mouse_to(hwnd, x, y)
        _sleep(0.3)
        click_foreground(hwnd, x, y)
        wait_screen_stable(hwnd, quiet=0.8, timeout=5)

    def fallback(why):
        log(f"Đăng xuất: {why} -> tắt hẳn Roblox rồi mở lại.")
        img, _ = screen()
        if img is not None:
            save_debug(img, "signout", log)
        if not close_roblox(log, settle=0, graceful=False):
            return False
        state.pop("window", None)
        return bool(open_roblox_and_wait(log))

    # 1) Đóng trang web Security (nếu còn mở): dấu X góc trên-trái, cùng hàng với tiêu đề "Security".
    close_security_web(log, False, state)

    # 2) Bấm "More" ở thanh bên trái. Không có "More" thì bấm menu ☰ góc trên-trái (như bước
    # dismiss_popups / open_settings).
    _, lines = screen()
    if find_text(lines, "=More"):
        opened, how = ocr_find_and_click("=More", 10, "foreground", log, False, state, retries=2), "More"
    else:
        log("Không thấy 'More': mở menu ☰.")
        opened, how = click_menu_button(10, log, False, state, popup_wait=0), "menu ☰"
    if not opened:
        return fallback(f"không bấm được '{how}'")

    # 3) Lăn trang More xuống cuối: chuột ở giữa cửa sổ, lăn tới khi thấy nút "Exit".
    if not ocr_scroll_to("", STORE_MORE_BOTTOM, 10, log, False, state, max_scrolls=15,
                         direction="down", notches=4):
        return fallback("lăn trang More mà không thấy nút Log Out / Exit")
    wait_screen_stable(hwnd, quiet=0.6, timeout=3)

    # 4) Bấm nút "Log Out" (ngay trên "Exit").
    img, lines = screen()
    pos = find_text(lines, "=Log Out")
    if not pos:
        return fallback("không thấy nút 'Log Out' trên trang More")
    click_at(pos[0], pos[1], "'Log Out'")

    # 5) Popup xác nhận: nút "Log Out" cùng hàng với "Cancel" (KHÔNG lấy tiêu đề popup hay nút
    #    "Log Out" mờ phía sau lớp phủ).
    if not wait_for_any(["=Cancel"], 6, lambda *_: None, state):
        return fallback("bấm 'Log Out' mà không hiện popup xác nhận")
    img, lines = screen()
    cancel = find_text_box(lines, "=Cancel")
    btn = None
    if cancel:
        cy = cancel[1] + cancel[3] / 2
        for t, box in lines:
            if t.strip().lower() == "log out" and box[0] > cancel[0] \
                    and abs(box[1] + box[3] / 2 - cy) < 30:
                btn = (int(box[0] + box[2] / 2), int(box[1] + box[3] / 2))
                break
    if not btn:
        return fallback("không thấy nút 'Log Out' trong popup xác nhận")
    click_at(btn[0], btn[1], "'Log Out' trong popup")

    # 6) Chờ về trang tạo tài khoản.
    if wait_for_any(STORE_SIGNED_OUT.split("|"), 20, lambda *_: None, state):
        log("Đã đăng xuất, về trang Create Account (không phải tắt game).")
        return True
    return fallback("đăng xuất rồi mà chưa thấy trang Create Account")


def click_menu_button(timeout=30, log=print, dry_run=False, state=None, tries=4,
                      popup_wait=HOME_POPUP_WAIT):
    """Chờ màn hình Home, tắt popup quảng cáo nếu có, bấm nút menu 3 gạch ở góc trên-trái,
    rồi chờ bảng menu mở ra (thấy chữ trong MENU_OPENED). Bấm chưa mở thì bấm lại, tối đa
    `tries` lần (popup không đọc được nút tắt: cú bấm ☰ rơi ra ngoài popup cũng làm nó tắt).
    `popup_wait`: chờ popup hiện ra bấy nhiêu giây trước khi bấm (0 = không chờ, vd bước tắt popup
    vừa chạy xong; popup có hiện thì vòng lặp bên dưới vẫn tắt)."""
    state = state if state is not None else {}
    deadline = _now() + timeout
    attempt = dismissed = 0
    if not dry_run and popup_wait > 0:
        wait_for_any(HOME_POPUP_BUTTONS + HOME_POPUP_TITLES + HOME_POPUP_MAIN_BUTTONS, popup_wait,
                     lambda *_: None, state)
    while _now() < deadline and attempt < tries:
        CONTROL.check()
        # Xét popup trước: nó làm tối nền nên chữ "Home" phía sau có thể không đọc được.
        hwnd, img, lines = _target_window(state), None, []
        if hwnd and not dry_run:
            try:
                img = capture_window(hwnd)
                lines = read_lines(img)
            except RuntimeError:
                img = None
        if img is not None and dismissed < 5 and _dismiss_home_popup(img, lines, log, state):
            dismissed += 1
            continue  # chụp lại màn hình sau khi tắt popup
        if img is None or not find_text(lines, "=Home"):
            hwnd, img, _ = wait_for_text("=Home", max(deadline - _now(), 1), log, state)
            if img is None:
                return False
            lines = read_lines(img)
        pos, blue = find_menu_button(img, lines)
        if not pos:
            log("Thấy màn hình Home nhưng chưa dò được nút menu 3 gạch, thử lại...")
            save_debug(img, "menu-button", log)
            _sleep(1)
            attempt += 1
            continue
        if dry_run:
            return True
        attempt += 1
        log(f"Rê chuột vào nút menu 3 gạch tại ({pos[0]}, {pos[1]})"
            + (" (có chấm xanh)" if blue else "") + f" rồi bấm - lần {attempt}.")
        # Đưa chuột vào nút và để yên một lúc cho app nhận hover, rồi mới nhấn.
        move_mouse_to(hwnd, *pos)
        _sleep(0.6)
        click_foreground(hwnd, *pos)
        if wait_for_any(MENU_OPENED, 5, lambda *_: None, state):
            log("Bảng menu đã mở.")
            return True
        log("Bấm rồi nhưng chưa thấy bảng menu mở.")
        try:
            save_debug(capture_window(hwnd), "menu-not-open", log)
        except RuntimeError:
            pass
    log("Không mở được bảng menu.")
    return False


# Chờ mục "More" ở thanh bên trái hiện ra tối đa bấy nhiêu giây; không có thì mở menu ☰.
MORE_WAIT = 6


def open_settings(timeout=30, mode="foreground", log=print, dry_run=False, state=None):
    """Mở trang Settings của app Roblox. Có 2 kiểu giao diện:
      - thanh bên trái có mục "More": bấm More -> lăn xuống tới "Settings" -> bấm Settings;
      - không có "More" (thanh bên chỉ có Home / Charts / Avatar / Chat, vd Roblox Player): bấm
        nút menu ☰ góc trên-trái -> bảng menu mở ra (Friends, Communities, ..., Settings) -> bấm
        Settings.
    Bước sau (bấm "Security"...) như nhau. Trả về True nếu đã bấm Settings."""
    state = state if state is not None else {}
    if dry_run:
        return True

    def screen():
        hwnd = _target_window(state)
        if not hwnd:
            return None, []
        try:
            img = capture_window(hwnd)
        except RuntimeError:
            return hwnd, []
        if is_blank(img):
            return hwnd, []
        # Một lượt OCR (không đọc phóng to: bản phóng to cắt bỏ 1/6 bên trái, đúng chỗ thanh bên).
        return hwnd, read_lines(img)

    def via_more(hwnd, pos):
        if not ocr_find_and_click("=More", timeout, mode, log, False, state,
                                  known=(hwnd, pos) if pos else None):
            return False
        if not ocr_scroll_to("=Marketplace", "=Settings", timeout, log, False, state,
                             direction="down", notches=4):
            return False
        return ocr_find_and_click("=Settings", timeout, mode, log, False, state)

    def via_menu():
        # Bước dismiss_popups ngay trước đã tắt popup: không chờ popup thêm lần nữa.
        if not click_menu_button(timeout, log, False, state, popup_wait=0):
            return False
        # Dòng "Settings" trong bảng menu có thể kèm số thông báo ("Settings 1"): nhận cả dòng có
        # chứa. Thấy thì bấm luôn theo ảnh vừa đọc, không đọc lại.
        end = _now() + 5
        while True:
            hwnd, lines = screen()
            for t in ("=Settings", "Settings"):
                pos = find_text(lines, t)
                if pos:
                    return ocr_find_and_click(t, timeout, mode, log, False, state, known=(hwnd, pos))
            if _now() >= end:
                log("Bảng menu đã mở nhưng không thấy 'Settings'.")
                return False
            _sleep(0.3)

    # Đọc màn hình là biết kiểu giao diện, không đứng chờ "More" đủ MORE_WAIT giây: thấy "More" ->
    # đường More; thấy thanh bên (chữ "Home") mà 2 lần đọc liền đều không có "More" -> menu ☰ luôn.
    # Chỉ chờ tiếp khi màn hình chưa tải xong (chưa thấy cả hai).
    end = _now() + MORE_WAIT
    home_only = 0
    while True:
        CONTROL.check()
        hwnd, lines = screen()
        more = find_text(lines, "=More")
        if more:
            log("Thấy mục 'More' ở thanh bên trái: More -> Settings.")
            return via_more(hwnd, more)
        home_only = home_only + 1 if find_text(lines, "=Home") else 0
        if home_only >= 2 or _now() >= end:
            break
        _sleep(0.3)
    log("Không thấy mục 'More' ở thanh bên trái: mở menu ☰ để vào Settings.")
    if via_menu():
        return True
    # Đọc sót "More" (giao diện có More nhưng không có ☰): thử đường More.
    hwnd, lines = screen()
    more = find_text(lines, "=More")
    if more:
        log("Không vào được bằng menu ☰ nhưng có mục 'More': thử More -> Settings.")
        return via_more(hwnd, more)
    return False


def find_close_button(img, box, bright=200, dark=120):
    """Tìm dấu X ở góc trên-phải của hộp thoại nền sáng có chứa dòng chữ `box` (x, y, w, h).
    Dò mép trái/phải/trên của hộp thoại từ dòng chữ, rồi lấy tâm các điểm tối ở góc
    trên-phải. Trả về (x, y) theo tọa độ ảnh, hoặc None nếu không dò được hộp thoại."""
    gray = img.convert("L")
    px = gray.load()
    W, H = gray.size
    x, y, w, h = box
    row = min(max(int(y + h / 2), 0), H - 1)
    r = min(int(x + w) + 3, W - 1)
    while r + 1 < W and px[r + 1, row] > bright:
        r += 1
    l = max(int(x) - 3, 0)
    while l - 1 >= 0 and px[l - 1, row] > bright:
        l -= 1
    pw = r - l
    if pw < 50:
        return None
    col = max(r - max(20, int(pw * 0.03)), 0)  # cột gần mép phải, tránh góc bo tròn
    t = row
    while t - 1 >= 0 and px[col, t - 1] > bright:
        t -= 1
    # Tìm điểm tối trong góc trên-phải (khoảng 20% bề rộng hộp thoại), chừa mép ra
    # để không lẫn nền tối bên ngoài góc bo tròn.
    size = int(pw * 0.2)
    margin = max(8, int(pw * 0.03))
    xs, ys = [], []
    for yy in range(t + margin, min(t + size, H)):
        for xx in range(max(r - size, 0), r - margin):
            if px[xx, yy] < dark:
                xs.append(xx)
                ys.append(yy)
    if xs:
        return sum(xs) // len(xs), sum(ys) // len(ys)
    return int(r - pw * 0.075), int(t + pw * 0.075)  # không thấy: đoán theo tỉ lệ


# ---------------------------------------------------------------- bấm
def click_background(hwnd, x, y):
    """Gửi click chuột vào cửa sổ (tọa độ client), không dùng chuột thật."""
    pt = wintypes.POINT(x, y)
    target = user32.ChildWindowFromPointEx(hwnd, pt, 0) or hwnd
    if target != hwnd:
        user32.MapWindowPoints(hwnd, target, ctypes.byref(pt), 1)
    lparam = (pt.y << 16) | (pt.x & 0xFFFF)
    user32.PostMessageW(target, WM_MOUSEMOVE, 0, lparam)
    time.sleep(0.05)
    user32.PostMessageW(target, WM_LBUTTONDOWN, MK_LBUTTON, lparam)
    time.sleep(0.08)
    user32.PostMessageW(target, WM_LBUTTONUP, 0, lparam)


def bring_to_front(hwnd):
    """Đưa cửa sổ lên trước và cho nó focus. Trả về True nếu thành công."""
    import pyautogui

    if user32.GetForegroundWindow() == hwnd:
        return True
    fg = user32.GetForegroundWindow()
    fg_thread = user32.GetWindowThreadProcessId(fg, None)
    my_thread = kernel32.GetCurrentThreadId()
    # Gắn tạm luồng của mình vào luồng cửa sổ đang ở trước để Windows cho phép đổi focus.
    user32.AttachThreadInput(my_thread, fg_thread, True)
    try:
        pyautogui.press("alt")
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        user32.AttachThreadInput(my_thread, fg_thread, False)
    for _ in range(10):
        if user32.GetForegroundWindow() == hwnd:
            return True
        time.sleep(0.05)
    return False


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("_pad", ctypes.c_byte * 32)]
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


MOUSEEVENTF_MOVE, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x1, 0x2, 0x4
MOUSEEVENTF_VIRTUALDESK, MOUSEEVENTF_ABSOLUTE = 0x4000, 0x8000
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 76, 77, 78, 79


def _send_mouse(flags, sx=None, sy=None):
    """Gửi sự kiện chuột thật (SendInput). sx, sy: tọa độ màn hình, hỗ trợ nhiều màn hình."""
    inp = _INPUT(type=0)
    inp.mi.dwFlags = flags
    if sx is not None:
        vx, vy = user32.GetSystemMetrics(SM_XVIRTUALSCREEN), user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
        vw, vh = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN), user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
        inp.mi.dx = round((sx - vx) * 65535 / max(vw - 1, 1))
        inp.mi.dy = round((sy - vy) * 65535 / max(vh - 1, 1))
        inp.mi.dwFlags |= MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))


MOUSEEVENTF_WHEEL, WHEEL_DELTA = 0x0800, 120


def _send_wheel(notches):
    """Lăn chuột thật tại vị trí chuột hiện tại. notches > 0: lăn lên, < 0: lăn xuống."""
    inp = _INPUT(type=0)
    inp.mi.dwFlags = MOUSEEVENTF_WHEEL
    inp.mi.mouseData = (notches * WHEEL_DELTA) & 0xFFFFFFFF
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))


KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x2, 0x4
VK_CONTROL, VK_A = 0x11, 0x41


KEYEVENTF_EXTENDEDKEY, KEYEVENTF_SCANCODE = 0x1, 0x8
# Phím nằm ở cụm phím mở rộng (cần cờ EXTENDEDKEY khi gửi bằng scan code).
_EXTENDED_VKS = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E}


def _send_key(vk=0, scan=0, flags=0):
    """Gửi một phím. Phím thường (không phải ký tự Unicode) được gửi kèm scan code như bàn
    phím thật: app Roblox bỏ qua phím chỉ có mã ảo (vd Backspace, End không có tác dụng)."""
    if vk and not scan and not flags & KEYEVENTF_UNICODE:
        scan = user32.MapVirtualKeyW(vk, 0)  # MAPVK_VK_TO_VSC
        flags |= KEYEVENTF_SCANCODE
        if vk in _EXTENDED_VKS:
            flags |= KEYEVENTF_EXTENDEDKEY
    inp = _INPUT(type=1)
    inp.ki.wVk, inp.ki.wScan, inp.ki.dwFlags = vk, scan, flags
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))


def select_all():
    """Nhấn Ctrl+A (để chữ gõ sau đó thay hết chữ cũ trong ô)."""
    _send_key(VK_CONTROL)
    _send_key(VK_A)
    _send_key(VK_A, flags=KEYEVENTF_KEYUP)
    _send_key(VK_CONTROL, flags=KEYEVENTF_KEYUP)


VK_BACK, VK_END, VK_DELETE, VK_ESCAPE = 0x08, 0x23, 0x2E, 0x1B
# Xoá ô bằng bấy nhiêu lần Backspace và Delete (đủ cho tên/mật khẩu dài nhất hay gặp).
CLEAR_BACKSPACES = 40


def _tap(vk):
    _send_key(vk)
    _send_key(vk, flags=KEYEVENTF_KEYUP)


def clear_field(count=CLEAR_BACKSPACES):
    """Xoá sạch ô đang có focus: Ctrl+A (trình duyệt), rồi End, Backspace và Delete nhiều lần
    (ô nhập của Roblox không nhận Ctrl+A: chữ mới bị chèn vào giữa chữ cũ). Có cả Delete để
    xoá được phần chữ bên phải con trỏ nếu End không đưa được con trỏ về cuối."""
    select_all()
    _tap(VK_END)
    for _ in range(count):
        _tap(VK_BACK)
        _tap(VK_DELETE)
        time.sleep(0.004)
    time.sleep(0.05)


def ctrl_key(vk):
    """Nhấn Ctrl + phím `vk`."""
    _send_key(VK_CONTROL)
    _send_key(vk)
    _send_key(vk, flags=KEYEVENTF_KEYUP)
    _send_key(VK_CONTROL, flags=KEYEVENTF_KEYUP)


# Phóng to trang web bấy nhiêu nấc (Edge/Chrome: 100% -> 110% -> 125% -> 150%) để chữ nhỏ
# (vd link "Accept Risk...") to hơn, OCR đọc chắc hơn. 0 = để nguyên.
BROWSER_ZOOM_STEPS = 0  # đã bỏ bước bấm link nhỏ "Accept Risk...", không cần phóng to nữa
VK_OEM_PLUS, VK_0 = 0xBB, 0x30


def set_browser_zoom(steps=BROWSER_ZOOM_STEPS):
    """Đặt mức phóng to của trang đang mở: Ctrl+0 về 100% rồi Ctrl+'+' `steps` lần (trình duyệt
    nhớ mức này theo trang web, nên luôn đặt lại từ 100% để lần nào cũng như nhau)."""
    ctrl_key(VK_0)
    time.sleep(0.15)
    for _ in range(steps):
        ctrl_key(VK_OEM_PLUS)
        time.sleep(0.15)


def type_text(text, delay=0.02):
    """Gõ chữ bằng bàn phím thật (từng ký tự Unicode) vào cửa sổ đang có focus."""
    for ch in text:
        _send_key(scan=ord(ch), flags=KEYEVENTF_UNICODE)
        _send_key(scan=ord(ch), flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)
        time.sleep(delay)


def move_mouse_to(hwnd, x, y):
    """Đưa Roblox lên trước rồi rê chuột thật tới (x, y) trong cửa sổ."""
    pt = wintypes.POINT(x, y)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    if not bring_to_front(hwnd):
        print("Cảnh báo: không đưa được Roblox lên trước.")
    time.sleep(0.3)
    for i in range(6, -1, -1):
        _send_mouse(0, pt.x - i * 4, pt.y - i * 2)
        time.sleep(0.02)


def click_foreground(hwnd, x, y, then=None, on_hover=None):
    """Đưa Roblox lên trước, bấm bằng chuột thật, rồi trả lại cửa sổ và chuột như cũ.
    `then`: hàm gọi ngay sau khi bấm, lúc Roblox vẫn đang có focus (vd để gõ chữ).
    `on_hover`: hàm gọi lúc chuột đã nằm trên nút nhưng chưa nhấn (vd chụp ảnh để so sánh)."""
    prev_win = user32.GetForegroundWindow()
    prev_mouse = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(prev_mouse))
    pt = wintypes.POINT(x, y)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    if prev_win != hwnd:
        if not bring_to_front(hwnd):
            print("Cảnh báo: không đưa được Roblox lên trước.")
        time.sleep(0.3)
    # Đi chuột vài bước tới nút (để Roblox thấy chuột "hover"), dừng một chút rồi nhấn-giữ-nhả.
    for i in range(6, -1, -1):
        _send_mouse(0, pt.x - i * 4, pt.y - i * 2)
        time.sleep(0.015)
    time.sleep(0.2)  # chờ hiệu ứng hover xong
    if on_hover:
        on_hover()
    _send_mouse(MOUSEEVENTF_LEFTDOWN)
    time.sleep(0.08)
    _send_mouse(MOUSEEVENTF_LEFTUP)
    time.sleep(0.15)
    if then:
        then()
        time.sleep(0.2)
    if STAY_IN_FRONT:
        return
    user32.SetCursorPos(prev_mouse.x, prev_mouse.y)
    if prev_win and prev_win != hwnd:
        bring_to_front(prev_win)


# ---------------------------------------------------------------- mở Roblox
# AppUserModelID của Roblox bản Microsoft Store (dùng khi không dò được bằng Get-StartApps).
DEFAULT_ROBLOX_AUMID = "ROBLOXCorporation.RobloxGDK_55nm5eh3cm0pr!Game"
# Sau khi tự mở Roblox, chờ cửa sổ hiện ra thêm tối đa bấy nhiêu giây.
LAUNCH_WAIT = 90
_roblox_aumid = None


def find_roblox_aumid():
    """Dò AppUserModelID của Roblox đã cài (menu Start), hoặc None."""
    import subprocess

    cmd = ["powershell", "-NoProfile", "-Command",
           "(Get-StartApps | Where-Object { $_.Name -like '*Roblox*' -and $_.AppID -like '*!*' } "
           "| Select-Object -First 1).AppID"]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=20,
                             creationflags=0x08000000).stdout.strip()  # CREATE_NO_WINDOW
        return out or None
    except Exception:
        return None


def find_roblox_player_exe():
    """RobloxPlayerBeta.exe mới nhất của bản Roblox Player cài từ web, hoặc None."""
    root = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Roblox", "Versions")
    found = []
    try:
        for d in os.listdir(root):
            exe = os.path.join(root, d, "RobloxPlayerBeta.exe")
            if os.path.isfile(exe):
                found.append((os.path.getmtime(exe), exe))
    except OSError:
        return None
    return max(found)[1] if found else None


def launch_roblox(log=print):
    """Mở app Roblox đã cài (giống bấm Roblox trong menu Start). ROBLOX_VARIANT == "player":
    mở bản Roblox Player cài từ web."""
    import subprocess

    if ROBLOX_VARIANT == "player":
        exe = find_roblox_player_exe()
        if not exe:
            log("Không tìm thấy Roblox Player (...\\AppData\\Local\\Roblox\\Versions\\"
                "RobloxPlayerBeta.exe). Hãy cài Roblox Player từ roblox.com.")
            return
        log(f"Không thấy cửa sổ Roblox Player: đang mở {exe}...")
        subprocess.Popen([exe], cwd=os.path.dirname(exe))
        return

    global _roblox_aumid
    _roblox_aumid = _roblox_aumid or find_roblox_aumid() or DEFAULT_ROBLOX_AUMID
    log(f"Không thấy cửa sổ Roblox: đang mở Roblox ({_roblox_aumid})...")
    subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{_roblox_aumid}"])


# ---------------------------------------------------------------- cổng debug WebView2 (CDP)
# Để đọc cookie SỐNG từ bộ nhớ WebView2 qua CDP (không dính giải mã/flush đĩa, lấy được TRƯỚC
# log-out-all). Bật env cổng debug trong CẢ os.environ (để tiến trình con explorer->Roblox->WebView2
# kế thừa trực tiếp) LẪN registry (+broadcast), GIỮ nguyên tới khi tắt. WebView2 của Roblox spawn
# TRỄ (chỉ khi có trang web load), nên env phải còn set lúc đó. Lúc SIGNUP đừng nối CDP (chỉ nối sau
# khi vào trang web) để không rớt check human.
_WEBVIEW_DEBUG_ENV = "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"


def _broadcast_env_change():
    res = wintypes.DWORD()
    ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "Environment", 0x0002, 3000,
                                             ctypes.byref(res))


def enable_webview_debug(port=9222):
    """Bật cổng debug WebView2 (os.environ + registry HKCU\\Environment + broadcast). KHÔNG tự reset
    — nhớ gọi disable_webview_debug() khi xong (nếu không, các app WebView2 khác cũng mở cổng debug)."""
    import winreg
    val = f"--remote-debugging-port={port}"
    os.environ[_WEBVIEW_DEBUG_ENV] = val
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, _WEBVIEW_DEBUG_ENV, 0, winreg.REG_SZ, val)
    _broadcast_env_change()


def disable_webview_debug():
    """Tắt cổng debug WebView2: xóa env khỏi os.environ và registry, trả máy về bình thường."""
    import winreg
    os.environ.pop(_WEBVIEW_DEBUG_ENV, None)
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as k:
        try:
            winreg.DeleteValue(k, _WEBVIEW_DEBUG_ENV)
        except FileNotFoundError:
            pass
    _broadcast_env_change()


def relaunch_with_debug(port=9222, log=print):
    """Tắt rồi mở lại Roblox để WebView2 khởi động KÈM cổng debug (env phải đã bật qua
    enable_webview_debug trước đó — tiến trình con kế thừa os.environ). Trả về hwnd hoặc None."""
    close_roblox(log, settle=0, graceful=False)
    _sleep(1.0)
    return open_roblox_and_wait(log)


# ---------------------------------------------------------------- quy trình chính
def _target_window(state):
    """Cửa sổ đang làm việc: trình duyệt nếu đã mở bằng --open-url, không thì Roblox."""
    hwnd = state.get("window") if state else None
    if hwnd and user32.IsWindow(hwnd):
        return hwnd
    if hwnd:
        # Đang làm trên web mà cửa sổ đó đã mất (trình duyệt có lúc thay cửa sổ ẩn danh bằng
        # cửa sổ khác khi tải trang): tìm lại cửa sổ trình duyệt Roblox, không quay sang app.
        new = find_browser_window()
        if new:
            state["window"] = new
        return new
    return find_roblox_window()


# Không thấy cửa sổ Roblox mà còn tiến trình Roblox: chờ bấy nhiêu giây cho cửa sổ hiện ra trước khi
# tự mở lại (mở lại sẽ tắt hẳn bản không có cửa sổ).
WINDOW_GRACE = 10.0


def wait_for_text(text, timeout, log=print, state=None):
    """Chờ tối đa `timeout` giây cho chữ `text` xuất hiện trong cửa sổ Roblox.
    Nếu Roblox đang thu nhỏ thì khôi phục (không lấy focus) và ghi state["restored"] = True.
    Trả về (hwnd, img, (x, y)), hoặc (hwnd, None, None) nếu hết giờ."""
    if state is None:
        state = {}
    deadline = _now() + timeout
    warned_blank = False
    hwnd = None
    img = None
    while _now() < deadline:
        hwnd = _target_window(state)
        if not hwnd:
            if not state.get("window") and not state.get("launched"):
                state["launched"] = True
                # Còn tiến trình Roblox chạy mà chưa thấy cửa sổ: có thể cửa sổ vừa tạo lại / đang
                # hiện (vd Roblox Player vừa mở xong). Chờ thêm một lúc trước khi tự mở (open_roblox
                # _and_wait sẽ TẮT HẲN bản không có cửa sổ), để không tắt nhầm Roblox đang chạy tốt.
                if _roblox_pids():
                    names = sorted({_process_path(p) or str(p) for p in _roblox_pids()})
                    log(f"Chưa thấy cửa sổ Roblox nhưng còn tiến trình Roblox ({'; '.join(names)}): "
                        f"chờ tối đa {WINDOW_GRACE:g} giây cho cửa sổ hiện ra...")
                    grace = _now() + WINDOW_GRACE
                    while _now() < grace and not _target_window(state):
                        _sleep(0.5)
                    if _target_window(state):
                        log("Cửa sổ Roblox đã hiện ra.")
                        continue
                if _last_reopen == "player":
                    # Đang chạy trên Roblox Player (bước reopen_roblox "player"): mở lại Roblox
                    # Player, không tắt gì và không mở bản Store.
                    log("Chưa thấy cửa sổ Roblox: mở lại Roblox Player (không tắt tiến trình nào).")
                    reopen_roblox_player(log)
                else:
                    # Roblox chưa mở: tự mở một lần (tắt hẳn bản chạy ngầm nếu có, xử lý hộp lỗi
                    # "already running") rồi chờ lâu hơn cho nó khởi động.
                    open_roblox_and_wait(log)
                deadline = max(deadline, _now() + LAUNCH_WAIT)
            elif not state.get("warned_wait"):
                log("Đang chờ cửa sổ Roblox hiện ra...")
                state["warned_wait"] = True
            _sleep(1)
            continue
        if user32.IsIconic(hwnd):
            log("Roblox đang thu nhỏ: khôi phục ở dưới cùng (không lấy focus)...")
            if unminimize_in_background(hwnd):
                state["restored"] = True
        try:
            img = capture_window(hwnd)
        except RuntimeError:
            _sleep(0.5)
            continue
        if is_blank(img):
            if not warned_blank:
                log("Ảnh chụp cửa sổ Roblox bị trống/đen, đang thử lại...")
                warned_blank = True
            _sleep(1)
            continue
        lines = read_lines(img)
        if _close_watched_popups(hwnd, img, lines, state, log):
            continue  # vừa đóng popup: chụp lại rồi tìm tiếp
        if _fix_already_running(lines, state, log):
            deadline = max(deadline, _now() + LAUNCH_WAIT)
            continue
        if "agree" not in text.lower() and _click_updated_agreements_if_present(hwnd, img, lines, log):
            continue
        pos = find_text(lines, text)
        if not pos:
            pos = find_text(read_lines_zoom(img), text)  # chữ nhỏ: đọc lại vùng giữa phóng to
        if pos:
            log(f"Thấy '{text}' tại ({pos[0]}, {pos[1]}).")
            return hwnd, img, pos
        _sleep(WAIT_POLL)
    log(f"Không thấy chữ '{text}' sau {timeout:g} giây.")
    if img is not None and timeout >= 5:
        save_debug(img, text, log)
    return hwnd, None, None


def wait_for_any(texts, timeout, log=print, state=None):
    """Chờ tối đa `timeout` giây cho một trong các chữ `texts` hiện ra trong cửa sổ đang làm
    việc. Trả về chữ thấy trước (theo thứ tự trong `texts`), hoặc None nếu hết giờ."""
    state = state if state is not None else {}
    deadline = _now() + timeout
    while _now() < deadline:
        CONTROL.check()
        hwnd = _target_window(state)
        if not hwnd:
            _sleep(1)
            continue
        try:
            img = capture_window(hwnd)
        except RuntimeError:
            _sleep(0.5)
            continue
        if is_blank(img):
            _sleep(1)
            continue
        lines = read_lines(img)
        if _close_watched_popups(hwnd, img, lines, state, log):
            continue
        if not any(t in ALREADY_RUNNING for t in texts) and _fix_already_running(lines, state, log):
            deadline = max(deadline, _now() + LAUNCH_WAIT)
            continue
        if not any("agree" in t.lower() for t in texts) and _click_updated_agreements_if_present(hwnd, img, lines, log):
            continue
        for zoom in (False, True):
            if zoom:
                lines = read_lines_zoom(img)
            for t in texts:
                if find_text(lines, t):
                    log(f"Thấy '{t}'.")
                    return t
        _sleep(WAIT_POLL)
    log(f"Không thấy chữ nào trong {texts} sau {timeout:g} giây.")
    return None


COOKIE_TEXT = "We use cookies"
# Chỗ trống trên trang đăng nhập để bấm ra ngoài (tiêu đề form, không phải nút/link).
LOGIN_SPOT = "Login to Roblox|=Sign in#1"


def click_page_spot(spot, log=print, state=None):
    """Bấm 1 lần vào chữ `spot` trên trang (bỏ vùng thanh trình duyệt phía trên, vì tiêu đề
    tab "Log in to Roblox" trùng chữ). Dùng để bấm ra ngoài: tắt thanh cookie, đóng hộp gợi ý
    "Use Passkey..." dưới ô tên. Trả về True nếu đã bấm."""
    hwnd = _target_window(state or {})
    try:
        img = capture_window(hwnd)
    except (RuntimeError, TypeError):
        return False
    top = img.height * 0.12
    lines = [(t, b) for t, b in read_lines(img) if b[1] > top]
    pos = find_text(lines, spot)
    if not pos:
        return False
    click_foreground(hwnd, *pos)
    return True


def dismiss_cookie_banner(spot, log=print, state=None, wait=5):
    """Có thanh cookie ("We use cookies...") thì bấm 1 lần vào chữ `spot` (chỗ không phải nút,
    vd tiêu đề form đăng nhập): bấm ra ngoài là thanh tự tắt, không cần bấm Accept. Chờ thanh
    tắt rồi trả về. Không thấy thanh / không tắt được cũng trả về True (chạy tiếp)."""
    found = wait_for_any([COOKIE_TEXT], wait, lambda *_: None, state)
    if not found:
        log("Không có thanh cookie.")
        return True
    if not click_page_spot(spot, log, state):
        log(f"Không thấy '{spot}' để bấm tắt thanh cookie.")
        return True
    if wait_text_gone(COOKIE_TEXT, 5, lambda *_: None, state):
        log("Đã tắt thanh cookie.")
    else:
        log("Thanh cookie vẫn còn, chạy tiếp.")
    return True


def wait_text_gone(text, timeout, log=print, state=None):
    """Chờ tối đa `timeout` giây cho chữ `text` biến mất khỏi cửa sổ đang làm việc (vd hộp
    xác nhận đã tắt). Trả về True nếu chữ đã mất."""
    deadline = _now() + timeout
    while _now() < deadline:
        hwnd = _target_window(state or {})
        try:
            img = capture_window(hwnd) if hwnd else None
        except RuntimeError:
            img = None
        if img is not None and not find_text(read_lines(img), text) \
                and not find_text(read_lines_zoom(img), text):
            log(f"'{text}' đã tắt.")
            return True
        _sleep(WAIT_POLL)
    log(f"'{text}' vẫn còn sau {timeout:g} giây.")
    return False


# Trước khi tắt Roblox chờ thêm bấy nhiêu giây (bước trước đã chờ popup "Stay in the game").
CREATE_SETTLE = 1
WM_CLOSE = 0x0010
WM_SYSCOMMAND, SC_CLOSE = 0x0112, 0xF060


DWMWA_CAPTION_BUTTON_BOUNDS, DWMWA_EXTENDED_FRAME_BOUNDS = 5, 9


def _close_button_screen_pos(hwnd):
    """Tọa độ màn hình (x, y) của nút X trên thanh tiêu đề cửa sổ `hwnd`. Lấy vùng các nút tiêu đề
    (thu nhỏ / phóng to / X) từ DWM: nút X là 1/3 bên phải của vùng đó. Không lấy được thì tính
    theo góc trên-phải của khung cửa sổ (nút X rộng ~46px, thanh tiêu đề cao ~32px ở 100%)."""
    dwm = ctypes.windll.dwmapi
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    b = wintypes.RECT()
    if dwm.DwmGetWindowAttribute(hwnd, DWMWA_CAPTION_BUTTON_BOUNDS, ctypes.byref(b),
                                 ctypes.sizeof(b)) == 0 and b.right - b.left > 0:
        w = (b.right - b.left) / 3
        x, y = int(r.left + b.right - w / 2), int(r.top + (b.top + b.bottom) / 2)
        # Chỉ tin khi điểm đó nằm trong dải trên cùng của cửa sổ (thanh tiêu đề).
        if r.left < x < r.right and r.top <= y < r.top + 120:
            return x, y
    f = wintypes.RECT()
    if dwm.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(f),
                                 ctypes.sizeof(f)) != 0:
        f = r
    try:
        s = user32.GetDpiForWindow(hwnd) / 96
    except Exception:
        s = 1.0
    return int(f.right - 23 * s), int(f.top + 16 * s)


def close_roblox_window(log=print, timeout=10):
    """Rê chuột thật tới dấu X trên thanh tiêu đề cửa sổ Roblox rồi bấm (y như người dùng bấm tay):
    KHÔNG kill tiến trình, KHÔNG gửi lệnh đóng cửa sổ. Gửi lệnh đóng (WM_CLOSE / SC_CLOSE) thì bản
    Microsoft Store tự mở lại một bản chạy ngầm ở khay; bấm chuột thật vào X thì không (đã thử
    tay). Trả về True nếu cửa sổ đã tắt."""
    hwnd = find_roblox_window()
    if not hwnd:
        log("Không thấy cửa sổ Roblox (đã tắt?).")
        return True
    for attempt in range(1, 3):
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        bring_to_front(hwnd)
        _sleep(0.3)
        x, y = _close_button_screen_pos(hwnd)
        log(f"Rê chuột tới dấu X của cửa sổ Roblox tại ({x}, {y}) rồi bấm (lần {attempt}).")
        for i in range(6, -1, -1):
            _send_mouse(0, x - i * 4, y + i * 2)
            _sleep(0.015)
        _sleep(0.25)  # chờ nút X đổi màu (hover) như bấm tay
        _send_mouse(MOUSEEVENTF_LEFTDOWN)
        _sleep(0.08)
        _send_mouse(MOUSEEVENTF_LEFTUP)
        deadline = _now() + timeout / 2
        while _now() < deadline:
            _sleep(0.3)
            if not find_roblox_window():
                log("Đã đóng cửa sổ Roblox.")
                return True
        hwnd = find_roblox_window()
        if not hwnd:
            return True
        log("Bấm X rồi mà cửa sổ Roblox chưa tắt.")
    log(f"Bấm X mà cửa sổ Roblox chưa tắt sau {timeout} giây.")
    return False


# Bấm X xong chờ bấy nhiêu giây rồi mới mở lại (bấm tay cũng có khoảng nghỉ này; mở ngay thì
# Microsoft Store hay báo "already running" vì cửa sổ vừa đóng chưa chuyển hẳn xuống chạy ngầm).
REOPEN_DELAY = 3.0
# Bước ("reopen_roblox", "player") ngay sau close_window: bấm X xong chờ bấy nhiêu giây rồi mới mở
# Roblox Player.
PLAYER_REOPEN_DELAY = 3.0
# Mở lại bị báo lỗi khởi động: đóng hộp lỗi rồi mở lại, tối đa bấy nhiêu lần (KHÔNG kill gì cả).
REOPEN_TRIES = 6


# Bản đã mở lại gần nhất bằng bước reopen_roblox ("player" = Roblox Player cài từ web), để khi cần
# tự mở lại (không thấy cửa sổ) thì mở đúng bản đó thay vì bản Store.
_last_reopen = None


def reopen_roblox_player(log=print):
    """Mở bản Roblox Player cài từ web (...\\AppData\\Local\\Roblox\\Versions\\RobloxPlayerBeta.exe),
    như người dùng mở "Roblox Player" trong menu Start. Bản này không đi qua Gaming Services nên
    không có màn hình "Launching game..." hay lỗi "already running" (bản Store vẫn để chạy ngầm ở
    khay, không đụng tới), mở là vào thẳng màn hình Create Account. Trả về HWND hoặc None."""
    import subprocess
    global _last_reopen
    exe = find_roblox_player_exe()
    if not exe:
        log("Không tìm thấy Roblox Player (...\\AppData\\Local\\Roblox\\Versions\\"
            "RobloxPlayerBeta.exe). Hãy cài Roblox Player từ roblox.com.")
        return None
    _last_reopen = "player"
    start = _now()
    log(f"Mở Roblox Player: {exe}")
    subprocess.Popen([exe], cwd=os.path.dirname(exe))
    deadline = _now() + LAUNCH_WAIT
    while _now() < deadline:
        hwnd = find_roblox_window()
        if hwnd:
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if _is_player_path(_process_path(pid.value)):
                log(f"Roblox Player đã mở sau {_now() - start:.1f} giây.")
                return hwnd
        _sleep(0.5)
    log(f"Roblox Player không mở sau {LAUNCH_WAIT} giây.")
    return None


# Chờ bản chạy ngầm ở khay sẵn sàng tối đa bấy nhiêu giây trước khi mở lại.
TRAY_READY_WAIT = 30.0


def _tray_instance_ready():
    """Bản Roblox chạy ngầm ở khay (RobloxPlayerBeta.exe --launch-to-tray, tự mở lại khi bấm X
    cửa sổ) đã sẵn sàng chưa: đã tạo xong cửa sổ biểu tượng khay ("SystrayIcon") và cửa sổ nhận
    lệnh mở của Gaming Services ("GDKActivationWindow"). Mở app lúc đó thì Gaming Services chỉ
    đánh thức bản này (vào thẳng màn hình Create Account), không khởi động game lại từ đầu."""
    pids = set(_roblox_pids())
    if not pids:
        return False
    classes = set()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids:
            buf = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(hwnd, buf, 64)
            classes.add(buf.value)
        return True

    user32.EnumWindows(cb, 0)
    return {"SystrayIcon", "GDKActivationWindow"} <= classes


def reopen_roblox_keep_background(log=print):
    """Mở lại Roblox sau close_roblox_window mà KHÔNG kill tiến trình nào (khác open_roblox_and_wait).
    Trước khi mở, chờ bản chạy ngầm ở khay sẵn sàng (_tray_instance_ready) để Gaming Services đánh
    thức nó thay vì khởi động game lại từ đầu (màn hình đen "Launching game..."). Bị báo lỗi khởi
    động ("already running"...) thì chỉ đóng hộp lỗi, chờ rồi mở lại. Trả về HWND hoặc None."""
    start = _now()
    deadline = _now() + TRAY_READY_WAIT
    while _now() < deadline and not _tray_instance_ready():
        _sleep(0.5)
    if _tray_instance_ready():
        log(f"Bản Roblox chạy ngầm ở khay đã sẵn sàng sau {_now() - start:.1f} giây: mở lại.")
        _sleep(1.0)  # thêm chút cho chắc (bấm tay cũng có khoảng nghỉ này)
    else:
        log(f"Sau {TRAY_READY_WAIT:g} giây chưa thấy bản chạy ngầm sẵn sàng: vẫn mở lại.")
        _sleep(REOPEN_DELAY)
    for attempt in range(1, REOPEN_TRIES + 1):
        launch_roblox(log)
        deadline = _now() + LAUNCH_WAIT
        err = None
        while _now() < deadline:
            hwnd = find_roblox_window()
            if hwnd:
                log(f"Roblox đã mở lại sau {_now() - start:.1f} giây (không kill tiến trình nào).")
                return hwnd
            err = find_launch_error_window()
            if err:
                break
            _sleep(0.5)
        if not err:
            log(f"Roblox không mở lại sau {LAUNCH_WAIT} giây.")
            return None
        wait = REOPEN_DELAY * attempt
        log(f"Mở lại bị báo lỗi khởi động (lần {attempt}/{REOPEN_TRIES}): đóng hộp lỗi, chờ "
            f"{wait:g} giây rồi mở lại (không kill tiến trình).")
        user32.PostMessageW(err, WM_CLOSE, 0, 0)
        _sleep(wait)
    log(f"Mở lại {REOPEN_TRIES} lần vẫn bị báo lỗi khởi động.")
    return None


def close_roblox(log=print, settle=None, graceful=True):
    """Tắt app Roblox: gửi lệnh đóng cửa sổ, chờ một chút rồi buộc tắt hẳn tiến trình (để lần
    mở sau app đọc lại phiên đăng nhập từ đầu). Trả về True nếu đã tắt.
    `graceful=False`: kill thẳng, KHÔNG gửi lệnh đóng cửa sổ. Bản Microsoft Store khi bị đóng
    cửa sổ sẽ tự mở lại một bản chạy ngầm ở khay hệ thống (RobloxPlayerBeta.exe
    --launch-to-tray); kill bản đó thì Gaming Services giữ trạng thái "đang chạy" ~30 giây,
    mở lại bị "already running" (0x800705b4) nhiều lần. Kill thẳng thì mở lại được ngay."""
    _sleep(CREATE_SETTLE if settle is None else settle)
    # Ghi lại cả cây tiến trình TRƯỚC khi đóng: Roblox thoát trước thì tiến trình con (WebView2
    # của trang Settings) thành mồ côi, không còn dò được qua tiến trình cha nữa.
    tree = {pid: _process_path(pid) for pid in _roblox_pids()}
    hwnd = find_roblox_window()
    if not graceful:
        log("Tắt Roblox (kill thẳng, không đóng cửa sổ để Roblox không chạy ngầm ở khay)...")
    elif hwnd:
        log("Tắt Roblox...")
        user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        deadline = _now() + 8
        while _now() < deadline and find_roblox_window():
            _sleep(0.5)
    # Tắt hẳn MỌI tiến trình Roblox (cả RobloxCrashHandler...): còn sót một cái là lần mở sau
    # báo "This game is already running".
    deadline = _now() + 15
    pids, logged = [], False
    while _now() < deadline:
        # còn sống = pid vẫn chạy đúng file cũ (không phải pid đã bị tiến trình khác dùng lại)
        left = [pid for pid, path in tree.items() if path and _process_path(pid) == path]
        pids = _with_descendants(list(dict.fromkeys(_roblox_own_pids() + left)))
        if not pids:
            log("Đã tắt hẳn Roblox.")
            _sleep(ROBLOX_EXIT_SETTLE)
            return True
        if not logged:
            names = sorted({_process_name(p) or str(p) for p in pids})
            log(f"Kill tiến trình Roblox còn sót: {', '.join(names)}")
            logged = True
        for pid in pids:
            h = kernel32.OpenProcess(PROCESS_TERMINATE, False, pid)
            if h:
                kernel32.TerminateProcess(h, 1)
                kernel32.CloseHandle(h)
        _sleep(0.5)
    log(f"Không tắt hẳn được Roblox (còn tiến trình {pids}).")
    return False


# Tắt Roblox xong chờ thêm bấy nhiêu giây cho Windows dọn xong rồi mới mở lại.
ROBLOX_EXIT_SETTLE = 3
# Mở Roblox bị báo "already running" (0x800705b4: dịch vụ game của Windows chưa nhả bản
# Microsoft Store vừa tắt): tắt hộp lỗi, chờ bấy nhiêu giây rồi mở lại ngay, tối đa
# RELAUNCH_TRIES lần.
RELAUNCH_WAIT = 2
RELAUNCH_TRIES = 8
PROCESS_TERMINATE = 0x0001


def find_launch_error_window():
    """Hộp lỗi khởi động của bản Microsoft Store ("Something went wrong launching your game"
    / "already running"): hiện trong cửa sổ của gamingservicesui.exe, tiêu đề "Roblox " (có
    dấu cách cuối) nên find_roblox_window không thấy. Cửa sổ này CŨNG LÀ màn hình chờ (logo
    Roblox nền đen) của mọi lần mở bình thường, nên chỉ coi là lỗi khi đọc được chữ lỗi.
    Trả về HWND hoặc None."""
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd) and _window_title(hwnd).strip() == "Roblox":
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if _process_name(pid.value) == "gamingservicesui.exe":
                found.append(hwnd)
        return True

    user32.EnumWindows(cb, 0)
    for hwnd in found:
        try:
            lines = read_lines(capture_window(hwnd))
        except RuntimeError:
            continue
        if any(find_text(lines, t) for t in ALREADY_RUNNING):
            return hwnd
    return None
# Chữ trên hộp lỗi khi mở Roblox (bản trước chưa tắt hẳn hoặc lỗi kết nối server Roblox).
ALREADY_RUNNING = [
    "already running",
    "Something went wrong launching",
    "error when communicating with Roblox servers",
    "communicating with Roblox servers",
]


def _fix_already_running(lines, state, log=print):
    """Cửa sổ Roblox đang hiện hộp lỗi khởi động / mất kết nối server Roblox: tắt hẳn Roblox
    rồi mở lại. Chỉ xét khi đang làm việc trên Roblox (không phải trình duyệt).
    Trả về True nếu đã xử lý (người gọi nên chụp lại màn hình)."""
    if (state or {}).get("window") or not any(find_text(lines, t) for t in ALREADY_RUNNING):
        return False
    log("Roblox báo lỗi khởi động / kết nối server: tắt hẳn rồi mở lại...")
    close_roblox(log, settle=0)
    _sleep(RELAUNCH_WAIT)
    open_roblox_and_wait(log)
    return True


def open_roblox_and_wait(log=print):
    """Mở app Roblox rồi chờ cửa sổ hiện ra (tối đa LAUNCH_WAIT giây). Nếu hiện hộp lỗi
    "This game is already running" hoặc "error when communicating with Roblox servers"
    thì tắt hẳn Roblox, chờ rồi mở lại (tối đa 3 lần). Trả về HWND hoặc None."""
    if _roblox_pids() and not find_roblox_window():
        # Roblox còn chạy ngầm không có cửa sổ: mở lên sẽ báo "already running".
        log("Roblox đang chạy ngầm (không có cửa sổ): tắt hẳn trước khi mở.")
        close_roblox(log, settle=0)
    for attempt in range(1, RELAUNCH_TRIES + 1):
        launch_roblox(log)
        deadline = _now() + LAUNCH_WAIT
        hwnd = err = None
        while _now() < deadline and not hwnd:
            hwnd = find_roblox_window()
            err = None if hwnd else find_launch_error_window()
            if err:
                break
            _sleep(1)
        if err:
            # Gaming Services báo "already running": tắt hộp lỗi + GameLaunchHelper, chờ rồi mở lại.
            log(f"Microsoft Store báo 'This game is already running' (lần {attempt}): tắt hộp "
                "lỗi rồi mở lại...")
            user32.PostMessageW(err, WM_CLOSE, 0, 0)
            close_roblox(log, settle=0)
            _sleep(RELAUNCH_WAIT)
            continue
        if not hwnd:
            log(f"Roblox không mở sau {LAUNCH_WAIT} giây.")
            return None
        # Hộp lỗi hiện ngay trên màn hình khởi động: đọc thử vài giây đầu.
        found = wait_for_any(ALREADY_RUNNING + ["Create Account", "Log In", "More"], 15,
                             log=lambda *_: None)
        if found not in ALREADY_RUNNING:
            hwnd = find_roblox_window() or hwnd
            # App vừa mở: nút đã hiện nhưng có lúc chưa nhận bấm ngay. Chờ màn hình đứng yên
            # thêm chút rồi mới cho bấm.
            wait_screen_stable(hwnd, quiet=1.5, timeout=10)
            _sleep(1.0)
            return hwnd
        wait = RELAUNCH_WAIT * attempt  # Windows chưa nhả game: lần sau chờ lâu hơn
        log(f"Roblox báo '{found}' (lần {attempt}): tắt hẳn, chờ {wait} giây rồi mở lại...")
        close_roblox(log, settle=0)
        _sleep(wait)
    log("Không mở lại được Roblox.")
    return None


DEBUG_DIR = os.path.join(BASE_DIR, "debug")


def save_debug(img, text, log=print):
    """Lưu ảnh màn hình lúc không tìm thấy chữ vào thư mục debug/ để xem lại."""
    try:
        os.makedirs(DEBUG_DIR, exist_ok=True)
        name = time.strftime("%Y%m%d-%H%M%S-") + (_norm(text)[:30] or "screen") + ".png"
        img.save(os.path.join(DEBUG_DIR, name))
        log(f"Đã lưu ảnh màn hình lúc đó: debug/{name}")
    except Exception:
        pass


def ocr_find_and_click(text, timeout=30, mode="background", log=print, dry_run=False, state=None,
                       retries=3, known=None):
    """Chờ chữ `text` xuất hiện trong cửa sổ Roblox rồi bấm; màn hình không đổi thì bấm lại,
    tổng cộng tối đa `retries` lần. Trả về True nếu đã bấm và màn hình đổi
    (hoặc đã thấy chữ, khi dry_run).
    `known`: (hwnd, (x, y)) vị trí chữ đã đọc được ngay trước đó: bấm luôn, khỏi chụp + OCR lại."""
    if known and not dry_run:
        hwnd, pos = known
        img = None
        log(f"Thấy '{text}' tại ({pos[0]}, {pos[1]}) (dùng ảnh vừa đọc).")
    else:
        hwnd, img, pos = wait_for_text(text, timeout, log, state)
    if not pos:
        return False
    if dry_run:
        return True
    # Bấm rồi chụp lại màn hình liên tục: màn hình đổi rõ rệt (so với lúc chuột đã nằm trên
    # nút, để không tính hiệu ứng hover) là đi tiếp ngay. Hết CLICK_SETTLE giây mà không đổi
    # thì đọc chữ: chữ biến mất/đổi chỗ cũng coi là bấm được. Không thì bấm lại (vd cú bấm
    # đầu chỉ làm Roblox nhận focus).
    for attempt in range(1, retries + 1):
        base = {}

        def grab_base():
            try:
                base["img"] = capture_window(hwnd)
            except RuntimeError:
                pass

        if mode == "background":
            click_background(hwnd, *pos)
        else:
            click_foreground(hwnd, *pos, on_hover=grab_base)
        before = base.get("img", img)
        if before is None:
            try:
                before = capture_window(hwnd)
            except RuntimeError:
                return True  # cửa sổ vừa đổi/mất ngay sau khi bấm
        changed, after_img = _wait_screen_change(hwnd, before, CLICK_SETTLE)
        if after_img is None:
            log(f"Đã bấm '{text}' ({mode}), cửa sổ đã thay đổi.")
            return True
        if changed:
            log(f"Đã bấm '{text}' ({mode}), màn hình đã đổi.")
            return True
        after = (find_text(read_lines(after_img), text)
                 or find_text(read_lines_zoom(after_img), text))
        if not after or abs(after[0] - pos[0]) > 5 or abs(after[1] - pos[1]) > 5:
            log(f"Đã bấm '{text}' ({mode}), chữ đã biến mất/đổi chỗ.")
            return True
        if attempt < retries:
            log(f"Lần {attempt}: màn hình chưa đổi, bấm lại...")
    log(f"Đã bấm '{text}' {retries} lần nhưng màn hình không đổi.")
    return False


# Sau khi bấm, chờ màn hình đổi tối đa bấy nhiêu giây (đổi sớm thì đi tiếp ngay).
CLICK_SETTLE = 2.0
# Chưa thấy chữ thì bao lâu đọc lại một lần.
WAIT_POLL = 0.4


def _wait_screen_change(hwnd, before, timeout, threshold=0.01):
    """Chụp lại liên tục (mỗi 0.25 giây) tới khi màn hình khác `before` rõ rệt hoặc hết
    `timeout` giây. Trả về (đã đổi?, ảnh cuối); ảnh cuối là None nếu không chụp được nữa."""
    end = _now() + timeout
    after = before
    while True:
        _sleep(0.25)
        try:
            after = capture_window(hwnd)
        except RuntimeError:
            return True, None
        if screen_changed(before, after, threshold):
            return True, after
        if _now() >= end:
            return False, after


# Bước --scroll-down lăn liền một loạt bấy nhiêu nấc rồi mới đọc chữ (lăn nhanh xuống cuối).
FAST_SCROLL_NOTCHES = 25
# Mọi chỗ lăn chọn năm: lăn nhanh một lượt liền bấy nhiêu nấc.
YEAR_SCROLL_NOTCHES = 15
# True: bước chọn năm lăn thử 1 nấc để xác định chiều (lên/xuống) về phía năm cần chọn, rồi lăn đúng
# YEAR_SCROLL_NOTCHES nấc theo chiều đó một lần, không dò tìm từng năm. False: dò tới đúng năm (cách cũ).
YEAR_FIXED_SCROLL = True


def _safe_notches(lines, target, notches):
    """Số nấc lăn lượt này. Đích là một số (vd năm "2013"): lăn nhanh `notches` nấc khi còn
    xa, gần tới thì giảm dần về 1 nấc để không lăn vượt quá (mỗi nấc ~ 1 năm). Đích là chữ
    thường: luôn lăn `notches` nấc."""
    if notches <= 1 or not target.isdigit():
        return notches
    t = int(target)
    nums = [int(m) for text, _ in lines for m in re.findall(r"\b\d{4}\b", text)]
    if not nums:
        return 1  # chưa đọc được năm nào: lăn chậm cho chắc
    dist = min(abs(n - t) for n in nums)
    return max(1, min(notches, dist - 2))


def _year_at_selection(lines, x, y):
    """Đọc năm tại hàng đang chọn, không nhầm với năm ở trên/dưới bánh xe."""
    candidates = []
    for text, (left, top, width, height) in lines:
        value = text.strip()
        if not re.fullmatch(r"(?:19|20)\d{2}", value):
            continue
        cx, cy = left + width / 2, top + height / 2
        if abs(cx - x) <= 90 and abs(cy - y) <= 30:
            candidates.append((abs(cy - y), int(value)))
    return min(candidates)[1] if candidates else None


MONTH_NAMES = {"january", "february", "march", "april", "may", "june", "july", "august",
               "september", "october", "november", "december"}


def _birthday_picker(img, lines):
    """Đọc bánh xe chọn ngày sinh (hộp "Birthday"): hàng đang chọn nằm giữa 2 đường kẻ ngang
    mờ. Trả về {"band": (y_trên, y_dưới), "cols": {"month": x, "day": x, "year": x}}, hoặc None
    nếu không thấy hộp chọn ngày sinh / không dò được."""
    cb = find_text_box(lines, "Confirm Birthday")
    if not cb:
        return None
    months = [b for t, b in lines if t.strip().lower() in MONTH_NAMES]
    years = [b for t, b in lines if re.fullmatch(r"(?:19|20)\d{2}", t.strip())]
    if not months or not years:
        return None
    mx = sorted(b[0] + b[2] / 2 for b in months)[len(months) // 2]
    yx = sorted(b[0] + b[2] / 2 for b in years)[len(years) // 2]
    dx = yx - mx
    if dx < 100:
        return None
    gray = img.convert("L")
    px = gray.load()
    W, H = gray.size
    # Cột dò đường kẻ: ngoài vùng chữ của cột tháng (bên trái) và cột năm (bên phải).
    xs = [int(mx - 0.3 * dx), int(yx + 0.22 * dx)]
    if xs[0] < 0 or xs[1] >= W:
        return None
    title = find_text_box(lines, "=Birthday")
    y_from = int(title[1] + title[3] + 20) if title else int(cb[1] - 280)
    rows = []
    for y in range(max(y_from, 3), min(int(cb[1]) - 5, H - 3)):
        if all(abs(px[x, y] - px[x, y - 3]) >= 12 and abs(px[x, y] - px[x, y + 3]) >= 12
               for x in xs):
            if not rows or y - rows[-1][1] > 2:
                rows.append([y, y])
            else:
                rows[-1][1] = y
    if len(rows) < 2:
        return None
    top, bottom = rows[0][1], rows[1][0]
    if bottom - top < 20:
        return None
    return {"band": (top, bottom),
            "cols": {"month": int(mx), "day": int((mx + yx) / 2), "year": int(yx)}}


def _birthday_col_has_value(img, picker, col):
    """Cột `col` ở hàng đang chọn đã có giá trị (chữ/số cao) hay còn trống ("----": nét
    gạch mảnh 1-2 điểm ảnh, hoặc không có gì)."""
    gray = img.convert("L")
    px = gray.load()
    top, bottom = picker["band"]
    x0 = picker["cols"][col]
    bg = px[x0 - 60 if col != "month" else x0 + 60, (top + bottom) // 2]
    ys = [y for y in range(top + 3, bottom - 2)
          if any(abs(px[x, y] - bg) > 50 for x in range(max(x0 - 45, 0), min(x0 + 45, gray.width)))]
    return bool(ys) and max(ys) - min(ys) + 1 >= 6


BIRTHDAY_COL_NAMES = {"month": "tháng", "day": "ngày", "year": "năm"}


def fill_empty_birthday(timeout=30, log=print, state=None, max_notches=6):
    """Hộp chọn ngày sinh có lúc mở ra với cả 3 cột trống ("----  --  ----"), phải tự lăn
    từng cột. Gặp trường hợp đó: để chuột vào từng cột trống, lăn xuống từng nấc tới khi hàng
    đang chọn có giá trị (lăn xuống không được thì lăn lên). Trả về vị trí (x, y) của năm ở
    hàng đang chọn để bước chọn năm dùng thay cho chữ mốc, hoặc None nếu không phải trường hợp
    cột trống (chạy như cũ)."""
    state = state if state is not None else {}
    hwnd, img, pos = wait_for_text("Confirm Birthday", timeout, log, state)
    if not pos:
        return None
    picker = _birthday_picker(img, read_lines(img))
    if not picker:
        return None
    empty = [c for c in ("month", "day", "year") if not _birthday_col_has_value(img, picker, c)]
    if not empty:
        return None
    top, bottom = picker["band"]
    y_sel = (top + bottom) // 2
    log("Hộp ngày sinh đang trống cột: "
        + ", ".join(BIRTHDAY_COL_NAMES[c] for c in empty) + ". Lăn từng cột để chọn.")
    for col in empty:
        x = picker["cols"][col]
        name = BIRTHDAY_COL_NAMES[col]
        move_mouse_to(hwnd, x, y_sel)
        _sleep(0.3)
        done = False
        for direction, label in ((-1, "xuống"), (1, "lên")):
            for _ in range(max_notches):
                CONTROL.check()
                # Lăn từng nấc tới khi cột có giá trị (cột năm: bước chọn năm sau đó mới lăn nhanh).
                _send_wheel(direction)
                _sleep(0.3)
                # Bánh xe còn trôi sau khi lăn: chờ đứng yên rồi mới đọc.
                wait_screen_stable(hwnd, quiet=0.4, timeout=3)
                if _birthday_col_has_value(capture_window(hwnd), picker, col):
                    done = True
                    break
            if done:
                log(f"Cột {name}: đã có giá trị (lăn {label}).")
                break
        if not done:
            log(f"Cột {name}: lăn cả hai chiều mà vẫn trống.")
            save_debug(capture_window(hwnd), f"birthday-{col}", log)
            return False
    # Lấy đúng vị trí chữ năm ở hàng đang chọn (đọc sau khi bánh xe đứng yên), thay vì
    # chỉ đoán theo giữa 2 đường kẻ.
    wait_screen_stable(hwnd, quiet=0.5, timeout=3)
    x_year = picker["cols"]["year"]
    best = None
    for text, (left, t, w, h) in read_lines(capture_window(hwnd)):
        if not re.fullmatch(r"(?:19|20)\d{2}", text.strip()):
            continue
        cx, cy = left + w / 2, t + h / 2
        if abs(cx - x_year) <= 90 and top - 5 <= cy <= bottom + 5:
            if best is None or abs(cy - y_sel) < abs(best[1] - y_sel):
                best = (int(cx), int(cy))
    return best or (x_year, y_sel)


# Chọn năm: lăn tối đa bấy nhiêu nấc một lượt rồi mới đọc lại năm (gần tới năm cần chọn thì
# chỉ lăn đúng số nấc còn thiếu để không vượt quá).
MAX_YEAR_JUMP = YEAR_SCROLL_NOTCHES


def ocr_select_birth_year(anchor, target, timeout=30, log=print, dry_run=False,
                          state=None, max_scrolls=60, at=None):
    """Chọn chính xác năm ở hàng giữa; thử một nấc để biết chiều cuộn thực tế.
    `at`: vị trí (x, y) của năm ở hàng đang chọn (dùng thay cho chữ mốc `anchor`)."""
    if state is None:
        state = {}
    if at:
        hwnd = _target_window(state)
        if not hwnd:
            return False
        img, pos = capture_window(hwnd), at
    else:
        hwnd, img, pos = wait_for_text(anchor, timeout, log, state)
    if not pos:
        return False
    if dry_run:
        return True
    year_x, year_y = pos
    goal = int(target)

    def read_selected(image=None):
        # image=None: chờ bánh xe đứng yên rồi chụp; đọc hụt (đang trôi) thì thử lại vài lần.
        for attempt in range(3):
            if image is None or attempt:
                wait_screen_stable(hwnd, quiet=0.3, timeout=3)
                image = capture_window(hwnd)
            value = _year_at_selection(read_lines(image), year_x, year_y)
            if value is not None:
                return value
            _sleep(0.3)
        return None

    if YEAR_FIXED_SCROLL:
        # B1: xác định chiều. Để chuột ở cột năm, lăn thử 1 nấc LÊN rồi đo năm; năm đổi về phía
        # `goal` thì chiều đúng là lên, ngược lại là xuống. Lăn thử xong lăn ngược lại 1 nấc.
        # B2: lăn đúng YEAR_SCROLL_NOTCHES nấc theo chiều đó một lượt.
        before = read_selected(None if at else img)
        move_mouse_to(hwnd, year_x, year_y)
        _sleep(0.2)
        if before is None:
            log("Không đọc được năm đang chọn ở hàng giữa.")
            return False
        if before == goal:
            log(f"Năm đang chọn đã là {goal}.")
            return True
        _send_wheel(1)
        _sleep(0.3)
        probe = read_selected()
        _send_wheel(-1)
        _sleep(0.3)
        if probe is None or probe == before:
            log(f"Không xác định được chiều lăn năm (đang {before}, lăn thử không đổi).")
            return False
        direction = 1 if abs(probe - goal) < abs(before - goal) else -1
        arrow = "lên" if direction > 0 else "xuống"
        log(f"Năm {before}, lăn thử lên -> {probe}; cần {goal}: lăn {arrow} {YEAR_SCROLL_NOTCHES} nấc.")
        for n in range(YEAR_SCROLL_NOTCHES):
            _send_wheel(direction)
            if n < YEAR_SCROLL_NOTCHES - 1:
                _sleep(0.01)
        after = read_selected()
        log(f"Sau khi lăn {arrow} {YEAR_SCROLL_NOTCHES} nấc: {after or '?'}.")
        return True

    current = read_selected(None if at else img)
    if current is None:
        log("Không đọc được năm đang chọn ở hàng giữa.")
        return False
    move_mouse_to(hwnd, year_x, year_y)
    log(f"Năm đang chọn: {current}; cần chọn {goal}.")
    if current == goal:
        return True

    # Lăn nhiều nấc một lượt cho nhanh: `rate` = số năm thay đổi khi lăn lên 1 nấc. Danh sách
    # năm xếp giảm dần ("----", 2021, 2020, ...) nên đoán lăn lên là năm tăng 1 (lăn xuống là
    # năm giảm); sau mỗi lượt đo lại `rate` từ năm thực tế để lượt sau tính đúng số nấc còn thiếu.
    rate = 1.0
    no_change = 0
    misses = 0
    sent = 0
    while sent < max_scrolls:
        CONTROL.check()
        k = round((goal - current) / rate)
        k = max(-MAX_YEAR_JUMP, min(MAX_YEAR_JUMP, k)) or (1 if goal > current else -1)
        previous = current
        for n in range(abs(k)):
            _send_wheel(1 if k > 0 else -1)
            if n < abs(k) - 1:
                _sleep(0.01)
        sent += abs(k)
        _sleep(0.2)
        current = read_selected()
        if current is None:
            # Lăn quá đầu danh sách về "----": lăn ngược lại 1 nấc rồi đo tiếp.
            misses += 1
            if misses >= 2:
                log("Không đọc được năm sau khi lăn; dừng để tránh chọn sai ngày sinh.")
                return False
            log("Hàng đang chọn về '----' (lăn quá đầu danh sách): lăn ngược lại.")
            _send_wheel(-1 if k > 0 else 1)
            sent += 1
            _sleep(0.2)
            current = read_selected()
            if current is None:
                log("Không đọc được năm sau khi lăn; dừng để tránh chọn sai ngày sinh.")
                return False
            continue
        misses = 0
        if current == goal:
            log(f"Đã chọn đúng năm {goal} ở hàng giữa.")
            return True
        if current == previous:
            # Không nhúc nhích (đang ở cuối danh sách hoặc đoán sai chiều): đổi chiều.
            no_change += 1
            if no_change >= 2:
                log("Lăn cả hai chiều nhưng năm không thay đổi.")
                return False
            rate = -rate
            continue
        no_change = 0
        rate = (current - previous) / k
        log(f"Năm đang chọn: {current} (lăn {abs(k)} nấc {'lên' if k > 0 else 'xuống'}).")
    log(f"Đã lăn {max_scrolls} nấc mà chưa chọn được năm {goal}.")
    return False


def ocr_scroll_to(anchor, target, timeout=30, log=print, dry_run=False, state=None,
                  max_scrolls=60, direction="up", notches=1, abort=()):
    """Tìm chữ `anchor` (vd "2020"), để chuột thật tại đó rồi lăn (`direction`: "up" hoặc
    "down") cho tới khi thấy chữ `target` (vd "2013"). Mỗi lượt lăn liền `notches` nấc rồi
    mới đọc chữ: 1 = lăn chậm từng nấc, số lớn = lăn nhanh. `anchor` rỗng: để chuột
    ở giữa cửa sổ Roblox. Chuột được để nguyên tại chỗ, Roblox được để ở trước.
    `abort`: thấy một chữ trong đó (vd băng lỗi đỏ) thì thôi lăn, ghi state["settings_error"]
    rồi trả về False.
    Trả về True nếu đã thấy `target`."""
    if state is None:
        state = {}
    if anchor:
        hwnd, img, pos = wait_for_text(anchor, timeout, log, state)
        if not pos:
            return False
    else:
        hwnd = _target_window(state)
        if not hwnd:
            log("Không thấy cửa sổ Roblox.")
            return False
        if unminimize_in_background(hwnd):
            state["restored"] = True
        img = capture_window(hwnd)
        pos = (img.width // 2, img.height // 2)
        anchor = "giữa cửa sổ"
    lines = read_lines(img)
    if dry_run:
        return True
    move_mouse_to(hwnd, *pos)
    up = direction == "up"
    if target.isdigit() and notches <= 1:
        # Lăn tới một năm: mặc định lăn nhanh YEAR_SCROLL_NOTCHES nấc/lượt (_safe_notches giảm
        # dần khi gần tới năm cần tìm để không vượt quá).
        notches = YEAR_SCROLL_NOTCHES
    log(f"Đã để chuột tại '{anchor}', lăn {'lên' if up else 'xuống'} tới '{target}'...")
    for _ in range(max_scrolls):
        found = find_text(lines, target)
        if found:
            log(f"Đã thấy '{target}' tại ({found[0]}, {found[1]}).")
            return True
        err = next((t for t in abort if find_text(lines, t)), None)
        if err:
            log(f"Thấy '{err}' trên màn hình: thôi lăn.")
            state["settings_error"] = err
            return False
        n = _safe_notches(lines, target, notches)
        for _ in range(n):
            _send_wheel(1 if up else -1)  # lăn một nấc
            if n > 1:
                _sleep(0.01)
        _sleep(0.4)  # chờ danh sách lăn xong
        lines = read_lines(capture_window(hwnd))
    if find_text(lines, target):
        log(f"Đã thấy '{target}'.")
        return True
    log(f"Lăn {max_scrolls * notches} nấc mà không thấy '{target}'.")
    return False


# Bước --close chờ popup tối đa bấy nhiêu giây; không thấy thì chạy bước tiếp theo (popup
# vẫn được canh tiếp: hiện trễ thì các bước sau tự đóng nó trước khi làm việc của mình).
POPUP_WAIT = 30


def _close_watched_popups(hwnd, img, lines, state, log=print):
    """Nếu đang thấy một popup có trong state["popups"] thì bấm dấu X để đóng.
    Trả về True nếu đã bấm đóng (người gọi nên chụp lại màn hình)."""
    for text in state.get("popups", ()):
        box = find_text_box(lines, text)
        if not box:
            continue
        xpos = find_close_button(img, box)
        if xpos:
            log(f"Popup '{text}' hiện ra: bấm dấu X tại ({xpos[0]}, {xpos[1]}) trước.")
            click_foreground(hwnd, *xpos)
            _sleep(1.0)
            return True
    return False


def ocr_close_popup(text, wait=POPUP_WAIT, log=print, dry_run=False, state=None):
    """Nếu thấy popup có chữ `text` (vd "Stay in the game") thì bấm dấu X ở góc trên-phải
    của nó. Popup không hiện trong `wait` giây thì bỏ qua. Dù thế nào, từ đây về sau các
    bước khác vẫn canh popup này và tự đóng nếu nó hiện ra.
    Trả về False chỉ khi thấy popup mà không đóng được."""
    if state is None:
        state = {}
    hwnd, img, pos = wait_for_text(text, wait, log, state)
    if text not in state.setdefault("popups", []):
        state["popups"].append(text)
    if not pos:
        log("Chưa thấy popup, chạy tiếp (vẫn canh popup ở các bước sau).")
        return True
    for attempt in range(1, 4):
        xpos = find_close_button(img, find_text_box(read_lines(img), text))
        if not xpos:
            log("Không dò được dấu X của popup.")
            return False
        log(f"Dấu X ở ({xpos[0]}, {xpos[1]}).")
        if dry_run:
            return True
        click_foreground(hwnd, *xpos)
        _sleep(1.0)
        try:
            img = capture_window(hwnd)
        except RuntimeError:
            return True
        if not find_text(read_lines(img), text):
            log("Đã đóng popup.")
            return True
        log(f"Lần {attempt}: popup vẫn còn, bấm lại...")
    log("Không đóng được popup.")
    return False


DEFAULT_NAMES = os.path.join(BASE_DIR, "names.txt")


def _used_path(path):
    root, ext = os.path.splitext(path)
    return f"{root}_used{ext}"


def next_name(path):
    """Tên đầu tiên trong file danh sách (mỗi dòng một tên) mà CHƯA có trong file
    *_used.txt, hoặc None nếu hết. (Phòng khi tên đã dùng bị ghi lại vào danh sách,
    vd do trình soạn thảo đang mở file lưu đè nội dung cũ.)"""
    used = set()
    if os.path.exists(_used_path(path)):
        with open(_used_path(path), encoding="utf-8") as f:
            used = {l.strip().lower() for l in f if l.strip()}
    used |= taken_names(path)
    with open(path, encoding="utf-8") as f:
        for line in f:
            name = line.strip()
            if name and name.lower() not in used:
                return name
    return None


def mark_name_used(path, name):
    """Xoá `name` khỏi file danh sách và ghi thêm vào file *_used.txt bên cạnh."""
    with open(path, encoding="utf-8") as f:
        names = [l.strip() for l in f if l.strip()]
    names = [n for n in names if n.lower() != name.lower()]
    with open(path, "w", encoding="utf-8") as f:
        f.write("".join(n + "\n" for n in names))
    with open(_used_path(path), "a", encoding="utf-8") as f:
        f.write(name + "\n")


# Gõ xong vào ô: đọc lại tối đa bấy nhiêu giây chờ chữ gợi ý trong ô biến mất (ô có lúc vẽ chậm).
TYPE_CHECK_WAIT = 2.0


def ocr_find_and_type(text, value, timeout=30, log=print, dry_run=False, state=None,
                      secret=False, then_click=None, before_type=None):
    """Tìm ô có chữ gợi ý `text` (vd "Don't use your real name"), bấm vào rồi gõ `value`.
    `secret`: không in `value` ra log (vd mật khẩu).
    `then_click`: chữ của nút (vd "Create Account#-1") bấm NGAY sau khi gõ xong, không dừng đọc
    lại màn hình (vị trí nút lấy từ ảnh vừa chụp để tìm ô); kiểm tra đã gõ được hay chưa làm SAU
    cú bấm. Bấm được thì ghi state["clicked_ahead"] = then_click.
    `before_type`: hàm gọi một lần, ngay sau khi bấm vào ô và TRƯỚC khi gõ (vd đọc lỗi tên khi
    vừa bấm sang ô mật khẩu); trả về False thì không gõ, hàm này trả về False.
    Luôn dùng chuột/bàn phím thật. Trả về True nếu đã gõ."""
    shown = "*" * len(value) if secret else value
    hwnd, img, pos = wait_for_text(text, timeout, log, state)
    if not pos:
        return False
    if dry_run:
        log(f"Sẽ gõ '{shown}'.")
        return True

    def do_type():
        clear_field()
        type_text(value)

    on_web = bool((state or {}).get("window"))

    button = {}

    def locate(quiet):
        """Chờ form đứng yên rồi tìm lại ô: sau khi gõ tên, Roblox kiểm tra tên (mất ~1-2 giây)
        rồi có thể hiện dòng "Try: ..." làm form bị đẩy xuống, bấm theo tọa độ cũ sẽ trượt."""
        try:
            wait_screen_stable(hwnd, quiet=quiet, timeout=4)
            lines = read_lines(capture_window(hwnd))
        except RuntimeError:
            return None
        return find_text(lines, text)

    def type_and_click():
        do_type()
        # Bấm vào ô mật khẩu là Roblox hiện thêm 3 dòng kiểm tra ("Is not a simple password",
        # "Is at least 8 characters long"...) làm nút bên dưới bị đẩy xuống: phải đọc lại vị trí
        # nút SAU khi gõ (một lượt OCR), rồi bấm luôn. Chỉ coi là đã bấm khi màn hình đổi.
        try:
            wait_screen_stable(hwnd, quiet=0.25, timeout=1.0)
            bpos = find_text(read_lines(capture_window(hwnd)), then_click)
        except RuntimeError:
            bpos = None
        if bpos:
            button["clicked"] = ocr_find_and_click(then_click, 5, "foreground", log, False, state,
                                                   retries=1, known=(hwnd, bpos))

    def is_moved(p):
        return p and (abs(p[0] - pos[0]) > 5 or abs(p[1] - pos[1]) > 5)

    def check_typed():
        """Đọc lại ô sau khi gõ, trong tối đa TYPE_CHECK_WAIT giây (ô có lúc vẽ lại chậm, dòng
        kiểm tra mật khẩu màu đỏ có chữ "at least 8 characters" có thể hiện thoáng qua lúc đang
        gõ). Trả về (True, None, lines) nếu đã gõ; (False, "moved"/"still", lines) nếu tới hết
        giờ chữ `text` vẫn còn (ở chỗ khác / ở nguyên chỗ cũ)."""
        end = _now() + TYPE_CHECK_WAIT
        while True:
            try:
                img_after = capture_window(hwnd)
                lines = read_lines(img_after)
            except RuntimeError:
                img_after, lines = None, []
            # Trong app chỉ nhận dòng ghi ĐÚNG chữ gợi ý: dòng kiểm tra "Is at least 8 characters
            # long" hiện dưới ô mật khẩu có chứa "at least 8 characters" nhưng không phải chữ gợi ý.
            after = find_text(lines, text if on_web or text.startswith("=") else "=" + text)
            if (not secret and find_text(lines, value)) or not after:
                return True, None, lines
            if is_moved(after) and on_web:
                # Trên web: chữ gợi ý còn đó nhưng ở chỗ khác là dòng khác trùng chữ (vd nhãn
                # "Username, email, or phone" phía trên ô), chữ gợi ý trong ô đã mất = đã gõ.
                return True, None, lines
            if _now() >= end:
                if img_after is not None:
                    save_debug(img_after, "type-check-" + text, log)
                return False, ("moved" if is_moved(after) else "still"), lines
            _sleep(0.2)

    # Coi là gõ được nếu đọc thấy chữ đã gõ trong ô, hoặc chữ gợi ý `text` đã biến mất
    # (ô mật khẩu chỉ hiện dấu chấm nên chỉ dựa vào cách thứ hai).
    gate = {"done": before_type is None}

    def gated(fn):
        def run():
            if not gate["done"]:
                gate["done"] = True
                if not before_type():
                    gate["abort"] = True
                    return
            fn()
        return run

    for attempt in range(1, 4):
        # Lần đầu chờ form đứng yên lâu hơn: Roblox đang kiểm tra tên vừa gõ, form có thể còn đổi.
        pos = locate(1.0 if attempt == 1 else 0.6) or pos
        button.pop("clicked", None)
        click_foreground(hwnd, *pos, then=gated(type_and_click if then_click else do_type))
        if gate.get("abort"):
            return False
        if then_click and not button.get("clicked"):
            log(f"Gõ xong nhưng bấm '{then_click}' chưa ăn: để bước sau bấm lại.")
        _sleep(0.15)
        typed, why, lines = check_typed()
        if typed:
            log(f"Đã gõ '{shown}' vào ô '{text}'.")
            if button.get("clicked") and state is not None:
                state["clicked_ahead"] = then_click
            if state is not None:
                # Ảnh vừa đọc để kiểm tra: bước bấm ngay sau (vd "Create Account") dùng lại, khỏi
                # phải chụp + OCR thêm một lượt trước khi bấm.
                state["last_screen"] = (hwnd, lines, _now())
            return True
        if why == "moved":
            log(f"Lần {attempt}: sau {TYPE_CHECK_WAIT:g}s vẫn thấy chữ '{text}' ở chỗ khác (form "
                "bị đẩy, bấm trượt?): tìm lại ô rồi gõ lại...")
        else:
            log(f"Lần {attempt}: sau {TYPE_CHECK_WAIT:g}s vẫn còn chữ gợi ý '{text}' trong ô, "
                "gõ lại...")
    log(f"Không gõ được vào ô '{text}'.")
    return False


# Chữ Roblox hiện dưới ô Username khi tên không dùng được (đã có người dùng, không hợp lệ...).
USERNAME_ERRORS = ["There are errors with the username", "This username is already in use",
                   "Username not appropriate", "Username is already in use",
                   "must be set first"]  # "Username must be set first" (OCR hay đọc sai chữ U)
# Sau khi gõ tên, chờ bấy nhiêu giây để Roblox kiểm tra tên rồi mới đọc lỗi.
NAME_CHECK_WAIT = 3.0


def username_rejected(log=print, state=None, delay=1.0, wait=NAME_CHECK_WAIT - 1.0):
    """Sau khi gõ tên: chờ `delay` giây rồi đọc màn hình thêm tối đa `wait` giây xem Roblox
    có báo lỗi tên không. Lỗi phải hiện liên tục (lỗi cũ của tên trước có thể còn hiện
    thoáng qua). Trả về chữ lỗi đọc được, hoặc None nếu tên dùng được."""
    hwnd = _target_window(state or {})
    if not hwnd:
        return None
    _sleep(delay)
    deadline = _now() + wait
    seen_since = None
    while True:
        try:
            lines = read_lines(capture_window(hwnd))
        except RuntimeError:
            lines = []
        err = next((e for e in USERNAME_ERRORS if find_text(lines, e)), None)
        if err:
            seen_since = seen_since or _now()
            if _now() - seen_since >= 0.8:  # lỗi hiện liên tục: chắc chắn là lỗi của tên này
                return err
        else:
            seen_since = None
        if _now() >= deadline:
            return err
        _sleep(WAIT_POLL)


# Bấm vào ô mật khẩu (ô Username mất focus) là Roblox hiện kết quả kiểm tra tên: tên lỗi thì hiện
# "There are errors with the username" dưới ô Username và "Username must be set first" dưới ô mật
# khẩu; tên dùng được thì hiện các dòng kiểm tra mật khẩu bên dưới.
PASSWORD_CHECKLIST = ["Is not a simple password", "Is at least 8 characters long",
                      "Does not match username"]
# Bấm vào ô mật khẩu rồi mà bấy nhiêu giây không thấy lỗi tên thì coi như tên dùng được.
NAME_BLUR_WAIT = 1.5


def username_error_on_blur(log=print, state=None, wait=NAME_BLUR_WAIT, hold=0.8):
    """Vừa bấm vào ô mật khẩu (chưa gõ): đọc màn hình xem tên vừa gõ có bị báo lỗi không. Trả về
    (lỗi, đã_qua): lỗi = chữ lỗi tên (phải hiện liên tục `hold` giây, lỗi của tên trước có thể
    còn hiện thoáng qua); đã_qua = True nếu thấy các dòng kiểm tra mật khẩu mà không có lỗi tên.
    Chỉ dựa vào chữ, không dựa vào màu."""
    hwnd = _target_window(state or {})
    if not hwnd:
        return None, False
    deadline = _now() + wait
    seen_since = None
    err = None
    while True:
        try:
            lines = read_lines(capture_window(hwnd))
        except RuntimeError:
            lines = []
        err = next((e for e in USERNAME_ERRORS if find_text(lines, e)), None)
        if err:
            seen_since = seen_since or _now()
            if _now() - seen_since >= hold:
                return err, False
            deadline = max(deadline, seen_since + hold + 0.2)  # đang thấy lỗi: đọc cho chắc
        else:
            seen_since = None
            if any(find_text(lines, t) for t in PASSWORD_CHECKLIST):
                return None, True
            if _now() >= deadline:
                return None, False
        _sleep(0.2)


def _taken_path(path):
    root, ext = os.path.splitext(path)
    return f"{root}_taken{ext}"


def taken_names(path=DEFAULT_NAMES):
    """Các tên đã ghi là tồn tại/không dùng được (file *_taken.txt), viết thường."""
    if not os.path.exists(_taken_path(path)):
        return set()
    with open(_taken_path(path), encoding="utf-8") as f:
        return {l.strip().lower() for l in f if l.strip()}


def mark_name_taken(path, name):
    """Ghi `name` vào file *_taken.txt (tên đã tồn tại) và xoá khỏi file danh sách nếu có."""
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            names = [l.strip() for l in f if l.strip()]
        kept = [n for n in names if n.lower() != name.lower()]
        if len(kept) != len(names):
            with open(path, "w", encoding="utf-8") as f:
                f.write("".join(n + "\n" for n in kept))
    with open(_taken_path(path), "a", encoding="utf-8") as f:
        f.write(name + "\n")


def ocr_type_next_name(text, names_path=DEFAULT_NAMES, timeout=30, log=print, dry_run=False,
                       state=None):
    """Gõ tên tiếp theo trong file `names_path` vào ô có chữ `text`. Nếu Roblox báo lỗi tên
    (vd đã tồn tại) thì ghi tên đó vào *_taken.txt rồi gõ tên kế tiếp.
    Gõ được thì chuyển tên đó sang file *_used.txt và nhớ vào state["last_name"]."""
    while True:
        name = next_name(names_path)
        if not name:
            log(f"Hết tên trong {names_path}.")
            return False
        ok = ocr_find_and_type(text, name, timeout, log, dry_run, state)
        if not ok or dry_run:
            return ok
        err = username_rejected(log, state)
        if not err:
            break
        mark_name_taken(names_path, name)
        log(f"✖ Tên '{name}' không dùng được ({err}): đã ghi vào "
            f"{os.path.basename(_taken_path(names_path))}, thử tên kế tiếp.")
    mark_name_used(names_path, name)
    if state is not None:
        state["last_name"] = name
    return True


def last_used_name(names_path=DEFAULT_NAMES):
    """Tên cuối cùng trong file *_used.txt (tài khoản vừa tạo gần nhất), hoặc None."""
    path = _used_path(names_path)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        names = [l.strip() for l in f if l.strip()]
    return names[-1] if names else None


def ocr_type_username(text, names_path=DEFAULT_NAMES, timeout=30, log=print, dry_run=False,
                      state=None):
    """Gõ tên tài khoản vừa tạo (trong lần chạy này, hoặc tên cuối trong *_used.txt)
    vào ô có chữ `text`."""
    name = (state or {}).get("last_name") or last_used_name(names_path)
    if not name:
        log("Không biết tên tài khoản vừa tạo (names_used.txt trống).")
        return False
    if state is not None:
        state["last_name"] = name
    return ocr_find_and_type(text, name, timeout, log, dry_run, state)


# Tiến trình của các trình duyệt hay gặp (để nhận ra cửa sổ trình duyệt sau --open-url).
BROWSER_PROCESSES = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe",
                     "opera_gx.exe", "browser.exe", "coccoc.exe", "vivaldi.exe"}


def _browser_windows():
    """Các cửa sổ trình duyệt chính đang hiện: list (hwnd, tiêu đề). Bỏ các cửa sổ phụ nhỏ
    (Edge có cửa sổ phụ tí hon cùng tiêu đề trang: bắt nhầm nó thì chụp ra ảnh trống)."""
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            title = _window_title(hwnd)
            if title and _process_name(pid.value) in BROWSER_PROCESSES:
                r = wintypes.RECT()
                user32.GetClientRect(hwnd, ctypes.byref(r))
                if (r.right >= 400 and r.bottom >= 300) or user32.IsIconic(hwnd):
                    found.append((hwnd, title))
        return True

    user32.EnumWindows(cb, 0)
    return found


# Cờ mở cửa sổ ẩn danh của từng trình duyệt (theo tên file chạy).
PRIVATE_FLAGS = {"msedge.exe": "--inprivate", "chrome.exe": "--incognito",
                 "brave.exe": "--incognito", "browser.exe": "--incognito",
                 "coccoc.exe": "--incognito", "vivaldi.exe": "--incognito",
                 "opera.exe": "--private", "opera_gx.exe": "--private",
                 "firefox.exe": "-private-window"}
# Mở web bằng cửa sổ ẩn danh (không dùng đăng nhập/gợi ý đã lưu của trình duyệt).
OPEN_PRIVATE = True


def _default_browser_exe():
    """Đường dẫn file chạy của trình duyệt mặc định (đọc registry), hoặc None."""
    import shlex
    import winreg
    try:
        key = r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            prog_id = winreg.QueryValueEx(k, "ProgId")[0]
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"{prog_id}\shell\open\command") as k:
            cmd = winreg.QueryValueEx(k, "")[0]
        exe = shlex.split(cmd, posix=False)[0].strip('"')
        return exe if os.path.exists(exe) else None
    except OSError:
        return None


def _open_private(url, log=print):
    """Mở `url` trong cửa sổ ẩn danh của trình duyệt mặc định. Trả về False nếu không biết
    cách (trình duyệt lạ): người gọi mở theo cách thường."""
    import subprocess
    exe = _default_browser_exe()
    flag = PRIVATE_FLAGS.get(os.path.basename(exe or "").lower())
    if not flag:
        return False
    subprocess.Popen([exe, flag, url])
    log(f"Mở {url} (cửa sổ ẩn danh) ...")
    return True


UPDATED_AGREEMENTS_TITLE = "Updated Agreements"
AGREE_BUTTON_TEXT = "=I Agree"


def _click_updated_agreements_if_present(hwnd, img, lines, log=print):
    """Nếu đang hiện bảng "Updated Agreements" thì bấm nút "I Agree" rồi trả về True."""
    if not find_text(lines, UPDATED_AGREEMENTS_TITLE) and not find_text(lines, AGREE_BUTTON_TEXT):
        zoom_lines = read_lines_zoom(img)
        if not find_text(zoom_lines, UPDATED_AGREEMENTS_TITLE) and not find_text(zoom_lines, AGREE_BUTTON_TEXT):
            return False
        lines = zoom_lines
    pos = find_text(lines, AGREE_BUTTON_TEXT) or find_text(lines, "I Agree")
    if not pos:
        return False
    log(f"Thấy bảng '{UPDATED_AGREEMENTS_TITLE}': bấm 'I Agree' tại ({pos[0]}, {pos[1]})...")
    click_foreground(hwnd, *pos)
    _sleep(0.8)
    return True


def open_url(url, log=print, dry_run=False, state=None, wait=30, title_hint="roblox"):
    """Mở `url` bằng trình duyệt mặc định rồi chờ cửa sổ trình duyệt có tiêu đề chứa
    `title_hint` (ưu tiên cửa sổ đang ở trước). Từ đây về sau các bước làm việc trên cửa sổ
    đó (state["window"]) thay vì Roblox. Trả về True nếu thấy cửa sổ."""
    import webbrowser

    if dry_run:
        log(f"Sẽ mở {url}.")
        return True
    private = OPEN_PRIVATE and _open_private(url, log)
    if not private:
        log(f"Mở {url} ...")
        webbrowser.open(url)
    if state is not None:
        state["private"] = private
    # Trình duyệt mở link ở cửa sổ nó đưa lên trước: chờ cửa sổ đang ở trước có tiêu đề
    # khớp (trang đã tải). Hết giờ mới lấy tạm một cửa sổ trình duyệt khác có tiêu đề khớp.
    deadline = _now() + wait
    hwnd = None
    while _now() < deadline:
        _sleep(0.5)
        fg = user32.GetForegroundWindow()
        matches = {h: t for h, t in _browser_windows() if title_hint in t.lower()}
        if fg in matches:
            hwnd = fg
            break
    else:
        matches = {h: t for h, t in _browser_windows() if title_hint in t.lower()}
        hwnd = next(iter(matches), None)
    if not hwnd:
        log(f"Không thấy cửa sổ trình duyệt nào có tiêu đề chứa '{title_hint}'.")
        return False
    if state is not None:
        state["window"] = hwnd
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    bring_to_front(hwnd)
    log(f"Đã mở trình duyệt: {_window_title(hwnd)}")
    # Chờ nội dung trang hiện ra (form đăng nhập, hoặc trang Security nếu đã đăng nhập) rồi
    # đứng yên hẳn mới đọc vị trí chữ để bấm (trang còn tải thì các ô có thể dời chỗ).
    page = state if state is not None else {"window": hwnd}
    wait_for_any(["Username, email, or phone", "Username/Email/Phone", "Very Secure",
                  "Log Out of All Other"], wait, lambda *_: None, page)
    wait_screen_stable(hwnd)
    try:
        cur_img = capture_window(hwnd)
        if _click_updated_agreements_if_present(hwnd, cur_img, read_lines(cur_img), log):
            wait_screen_stable(hwnd)
    except Exception:
        pass
    if BROWSER_ZOOM_STEPS:
        set_browser_zoom()
        log(f"Phóng to trang web {BROWSER_ZOOM_STEPS} nấc.")
        _sleep(0.5)
        wait_screen_stable(hwnd)
    return True


VK_W = 0x57


def _is_private_window(hwnd):
    """Cửa sổ trình duyệt ẩn danh? (Edge: "[InPrivate]", Chrome: "Incognito", Firefox:
    "Private Browsing"...)"""
    title = _window_title(hwnd).lower()
    return any(k in title for k in ("inprivate", "incognito", "private browsing", "ẩn danh"))


def close_browser_tab(log=print, state=None, title_hint="roblox"):
    """Đóng tab đang mở trên cửa sổ trình duyệt đang làm việc (Ctrl+W), chỉ khi tab đó là
    trang Roblox (tiêu đề cửa sổ chứa `title_hint`), để không đóng nhầm tab khác.
    Luôn trả về True: không đóng được tab cũng không ảnh hưởng các bước sau."""
    hwnd = (state or {}).get("window") or find_browser_window(title_hint)
    if not hwnd or not user32.IsWindow(hwnd):
        log("Không thấy cửa sổ trình duyệt: bỏ qua đóng tab.")
        return True
    if title_hint not in _window_title(hwnd).lower():
        log(f"Tab đang mở không phải trang Roblox ({_window_title(hwnd)}): không đóng.")
        return True
    if (state or {}).get("private") or _is_private_window(hwnd):
        # Cửa sổ ẩn danh: đóng cả cửa sổ. Phiên đăng nhập ẩn danh chỉ hết khi đóng hết cửa sổ
        # ẩn danh; chỉ đóng tab thì lần mở sau vẫn đang đăng nhập tài khoản cũ.
        user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        _sleep(1.0)
        log("Đã đóng cửa sổ ẩn danh.")
        if state is not None:
            state.pop("window", None)
        return True
    if user32.GetForegroundWindow() != hwnd:
        bring_to_front(hwnd)
        _sleep(0.3)
    ctrl_key(VK_W)
    _sleep(0.5)
    log("Đã đóng tab Roblox.")
    if state is not None:
        state.pop("window", None)
    return True


VK_TAB = 0x09


def press_tab_and_type(value, log=print, dry_run=False, state=None, secret=False):
    """Nhấn Tab để sang ô kế tiếp (vd từ ô username sang ô mật khẩu) rồi gõ `value`.
    Dùng ngay sau bước gõ vào ô trước đó, khi trình duyệt vẫn đang có focus ở ô đó."""
    shown = "*" * len(value) if secret else value
    if dry_run:
        log(f"Sẽ nhấn Tab rồi gõ '{shown}'.")
        return True
    hwnd = _target_window(state or {})
    if hwnd and user32.GetForegroundWindow() != hwnd:
        bring_to_front(hwnd)
        _sleep(0.3)
    _send_key(VK_TAB)
    _send_key(VK_TAB, flags=KEYEVENTF_KEYUP)
    _sleep(0.3)
    clear_field()
    type_text(value)
    log(f"Đã nhấn Tab và gõ '{shown}'.")
    return True


MENU_SETTLE = 1.0


def ocr_click_rightmost(text, timeout=30, log=print, dry_run=False, state=None):
    """Bấm biểu tượng ngoài cùng bên phải cùng hàng với chữ `text` (vd bánh răng trên thanh
    đầu trang, lấy mốc là ô "Search"). Trả về True nếu đã bấm và màn hình đổi."""
    hwnd, img, pos = wait_for_text(text, timeout, log, state)
    if not pos:
        return False
    for attempt in range(1, 4):
        icon = find_rightmost_icon(img, find_text_box(read_lines(img), text))
        if not icon:
            log(f"Không thấy biểu tượng nào bên phải '{text}'.")
            return False
        log(f"Biểu tượng ngoài cùng bên phải ở ({icon[0]}, {icon[1]}).")
        if dry_run:
            return True
        base = {}
        click_foreground(hwnd, *icon, on_hover=lambda: base.update(img=capture_window(hwnd)))
        # Ngưỡng thấp: menu nền trắng hiện trên trang nền trắng chỉ làm đổi ít điểm ảnh (chữ).
        changed, after = _wait_screen_change(hwnd, base.get("img", img), CLICK_SETTLE,
                                             threshold=0.0005)
        if changed:
            log("Đã bấm, màn hình đã đổi.")
            # Menu vừa bung ra còn chạy hiệu ứng: bấm ngay vào mục trong menu hay bị hụt
            # (menu đóng mà không làm gì). Chờ một chút cho menu đứng yên.
            _sleep(MENU_SETTLE)
            return True
        img = after
        log(f"Lần {attempt}: màn hình chưa đổi, bấm lại...")
    return False


# Bước --done-if chờ bấy nhiêu giây để xem đã thoát được tài khoản chưa.
DONE_WAIT = 15


def find_browser_window(title_hint="roblox"):
    """Cửa sổ trình duyệt đang mở có tiêu đề chứa `title_hint` (ưu tiên cửa sổ ở trước)."""
    matches = [h for h, t in _browser_windows() if title_hint in t.lower()]
    fg = user32.GetForegroundWindow()
    return fg if fg in matches else (matches[0] if matches else None)


# Bước "click_back": chờ chữ bấy nhiêu giây, không thấy thì làm lại các bước trước đó.
REDO_WAIT = 20  # hộp "Accept Risk" có lúc hiện chậm: chờ đủ lâu rồi mới làm lại
REDO_TIMES = 3


def _click_or_redo(prev_steps, text, timeout, mode, log, dry_run, state, done_texts=()):
    """Bấm chữ `text`; nếu sau REDO_WAIT giây chưa thấy (vd bấm Logout mà hộp xác nhận không
    hiện) thì làm lại các bước bấm `prev_steps` (vd bánh răng -> Logout) rồi tìm lại.
    Thấy một chữ trong `done_texts` (vd trang đăng nhập) thì coi như đã xong, không cần bấm."""
    for attempt in range(1, REDO_TIMES + 1):
        found = wait_for_any([text, *done_texts], REDO_WAIT, log, state)
        if found and found != text:
            log(f"Thấy '{found}': đã xong, không cần bấm '{text}'.")
            return True
        if found:
            return ocr_find_and_click(text, timeout, mode, log, dry_run, state)
        if attempt == REDO_TIMES:
            break
        log(f"↻ Chưa hiện '{text}': làm lại {len(prev_steps)} bước trước (lần {attempt}).")
        for prev in prev_steps:
            CONTROL.check()
            if prev[0] == "click_rightmost":
                ocr_click_rightmost(prev[1], timeout, log, dry_run, state)
            else:
                ocr_find_and_click(prev[1], timeout, mode, log, dry_run, state, retries=1)
    found = wait_for_any([text, *done_texts], timeout, log, state)
    if found and found != text:
        log(f"Thấy '{found}': đã xong, không cần bấm '{text}'.")
        return True
    return bool(found) and ocr_find_and_click(text, timeout, mode, log, dry_run, state)


def type_below_label(label, value, log=print, state=None):
    """Bấm vào ô nhập nằm ngay dưới nhãn `label` (vd "=Password") rồi gõ đè `value`. Dùng khi
    ô không có chữ để tìm (vd ô mật khẩu đã có mật khẩu chỉ hiện dấu chấm): ô nằm giữa nhãn
    và dòng chữ kế tiếp bên dưới (dòng lỗi đỏ hoặc nhãn "Gender")."""
    hwnd, img, pos = wait_for_text(label, 5, log, state)
    if not pos:
        return False
    lines = read_lines(img)
    lx, ly, lw, lh = find_text_box(lines, label)
    below = [b for _, b in lines if b[1] > ly + lh + 5 and abs(b[0] - lx) < 40]
    next_top = min((b[1] for b in below), default=ly + lh + 60)
    x, y = int(lx + 120), int((ly + lh + next_top) / 2)

    def do_type():
        clear_field()
        type_text(value)

    click_foreground(hwnd, x, y, then=do_type)
    log(f"Đã gõ lại vào ô dưới '{label.lstrip('=')}' ({x}, {y}).")
    _sleep(0.3)
    return True


def retype_username_by_error(username, log=print, state=None):
    """Tên vừa gõ bị báo lỗi ("There are errors with the username", "Username must be set first"
    ...): gõ tên khác vào ô Username, không cần đọc lại tên cũ (OCR hay đọc nhầm, và các nút gợi ý
    "Try: ..." ngay dưới có tên gần giống tên cũ, dò theo tên cũ dễ bấm nhầm vào đó). Tìm ô theo
    nhãn "Username" (ô nằm ngay dưới nhãn), không đọc được nhãn thì theo dòng lỗi đỏ ngay dưới ô.
    Bấm vào giữa ô, xoá sạch rồi gõ `username`. Trả về True nếu đã gõ (chữ trong ô đổi sang tên
    mới), None nếu không thấy nhãn lẫn dòng lỗi (người gọi dùng cách khác), False nếu gõ không được."""
    hwnd = _target_window(state or {})
    if not hwnd:
        return None
    for look in range(3):
        try:
            lines = read_lines(capture_window(hwnd))
        except RuntimeError:
            return None
        label = find_text_box(lines, "=Username")
        err = find_text_box(lines, USERNAME_ERRORS[0])
        if label or not err:
            break
        # Chỉ thấy dòng lỗi: ô Username ~48px ngay trên. Form lăn chưa tới đầu thì ô đó bị thanh
        # tiêu đề "Create Account" che (bấm vào là trúng thanh tiêu đề): lăn lên thêm rồi đọc lại.
        titles = [b for t, b in lines if _norm(t) == "createaccount" and b[1] < err[1]]
        header_bottom = max((b[1] + b[3] for b in titles), default=0) + 30
        if err[1] - 48 >= header_bottom:
            break
        if look == 2:
            log("Ô Username bị thanh tiêu đề che, lăn lên vẫn không thấy nhãn 'Username'.")
            return None
        log("Ô Username bị thanh tiêu đề che: lăn lên thêm...")
        wheel_form(state or {}, up=True, notches=5, until="=Username", tries=1)
    if label:
        # Ô Username nằm ngay dưới nhãn "Username": dòng chữ đầu tiên ngay dưới nhãn (cách < 80px,
        # thẳng cột với nhãn) là chữ trong ô (tên cũ) -> bấm vào giữa dòng đó; dòng đó là dòng lỗi
        # thì ô ở giữa nhãn và dòng lỗi; không có dòng nào thì ô cách nhãn ~48px.
        lx, ly, lw, lh = label
        below = sorted((b for t, b in lines if b[1] > ly + lh and abs(b[0] - lx) < 60
                        and b[1] - (ly + lh) < 80), key=lambda b: b[1])
        first = below[0] if below else None
        if first and not any(find_text([(t, b)], e) for t, b in lines if b == first
                             for e in USERNAME_ERRORS):
            x, y = int(lx + 120), int(first[1] + first[3] / 2)
        elif first:
            x, y = int(lx + 120), int((ly + lh + first[1]) / 2)
        else:
            x, y = int(lx + 120), int(ly + lh + 48)
    elif err:
        x, y = int(err[0] + 120), int(err[1] - 48)  # không đọc được nhãn: ô ~60px ngay trên dòng lỗi
    else:
        return None

    def do_type():
        clear_field()
        type_text(username)

    for attempt in range(1, 3):
        click_foreground(hwnd, x, y, then=do_type)
        _sleep(0.3)
        try:
            wait_screen_stable(hwnd, quiet=0.4, timeout=3)
            after = read_lines(capture_window(hwnd))
        except RuntimeError:
            after = []
        if _ocr_name_text(after, username):
            log(f"Đã gõ tên mới '{username}' vào ô Username ({x}, {y}).")
            return True
        log(f"Lần {attempt}: chưa thấy tên mới trong ô Username, thử lại...")
    return False


def _fold_lookalike(s):
    """Chuẩn hoá để so tên với chữ OCR: OCR hay đọc nhầm 1/l/i và 0/o (vd "cuytd1" -> "cuytdl")."""
    return _norm(s).translate(str.maketrans("1i0", "llo"))


def _ocr_name_text(lines, name, min_ratio=0.8):
    """Dòng OCR là tên `name` (cho phép đọc nhầm 1/l/i, 0/o và sai nhẹ vài ký tự). Trả về chữ
    OCR đọc được của dòng đó (để tìm lại bằng find_text "=..."), hoặc None."""
    import difflib
    target = _fold_lookalike(name)
    best = None
    for text, _ in lines:
        t = _fold_lookalike(text)
        if not t:
            continue
        r = 1.0 if t == target else difflib.SequenceMatcher(None, target, t).ratio()
        if r >= min_ratio and (best is None or r > best[0]):
            best = (r, text)
    return best[1] if best else None


def _name_field_ok(lines, name, password):
    """Ô tên đăng nhập có vẻ đúng: KHÔNG thấy mật khẩu hiện dạng chữ (dấu hiệu mật khẩu bị gõ
    nhầm vào ô tên) và có dòng giống `name` (cho phép OCR đọc sai vài ký tự, vd chữ nhỏ trên
    màn hình độ phân giải thấp)."""
    import difflib
    if find_text(lines, "=" + password):
        return False
    target = _norm(name)
    for text, _ in lines:
        t = _norm(text)
        if target in t or difflib.SequenceMatcher(None, target, t).ratio() >= 0.75:
            return True
    return False


def _fix_login_fields(name, password, user_text, pass_text, timeout, log, state, tries=2):
    """Sau khi gõ mật khẩu trên trang đăng nhập web: ô tên phải còn đúng `name`. Nếu mật khẩu
    bị gõ nhầm vào ô tên (cú bấm vào ô Password không ăn), sửa ngay: bấm ô tên (đang chứa mật
    khẩu, hoặc chữ gợi ý `user_text`), xoá, gõ lại tên, bấm ra ngoài, gõ lại mật khẩu vào ô
    `pass_text`. Trả về True nếu cuối cùng ô tên đúng."""
    hwnd = _target_window(state)
    for attempt in range(tries + 1):
        _sleep(0.3)
        img = capture_window(hwnd)
        lines = read_lines(img)
        if _name_field_ok(lines, name, password):
            return True
        zoom = read_lines_zoom(img)  # chữ nhỏ (màn hình độ phân giải thấp): đọc phóng to
        if _name_field_ok(zoom, name, password):
            return True
        if attempt == 0:
            save_debug(img, "login-fields", log)
        if not find_text(lines, "=" + password) and not find_text(zoom, "=" + password):
            # Không đọc ra tên nhưng cũng không thấy mật khẩu lộ chữ trong ô tên: không có
            # bằng chứng gõ nhầm ô (thường chỉ do OCR đọc không ra chữ trong ô). Chạy tiếp;
            # nếu ô thật sự sai thì bấm Sign in sẽ không vào được và làm lại từ bước mở web.
            log(f"Không đọc rõ ô tên đăng nhập, vẫn chạy tiếp.")
            return True
        if attempt == tries:
            break
        log(f"✖ Ô tên đăng nhập không còn '{name}' (mật khẩu bị gõ nhầm ô?): gõ lại "
            f"(lần {attempt + 1}).")
        pos = find_text(lines, "=" + password) or find_text(lines, user_text)
        if not pos:
            break

        def retype_name():
            clear_field()
            type_text(name)

        click_foreground(hwnd, *pos, then=retype_name)
        _sleep(0.8)
        click_page_spot(LOGIN_SPOT, log, state)  # đóng hộp "Use Passkey..." dưới ô tên
        _sleep(0.5)
        lines = read_lines(capture_window(hwnd))
        if find_text(lines, "=Password#2"):
            # Còn chữ gợi ý "Password" trong ô (ngoài dòng nhãn): bấm vào chữ đó.
            ocr_find_and_type(pass_text, password, timeout, log, False, state, secret=True)
        else:
            # Ô Password đã có dấu chấm (không còn chữ gợi ý): bấm ô ngay dưới nhãn.
            type_below_label("=Password", password, log, state)
    log(f"Không sửa được ô tên đăng nhập.")
    return False


# Bấm xong chờ màn hình của bước sau hiện ra bấy nhiêu giây; chưa hiện thì bấm lại.
CONFIRM_WAIT = 6
CONFIRM_CLICKS = 3


# Bảng xác minh người thật của trang web (hiện sau khi bấm Sign in). Tool KHÔNG tự vượt
# bảng này: người dùng tự bấm giữ nút, tool chỉ chờ bảng tắt rồi làm tiếp.
HOLD = [
    "press & hold",
    "press and hold",
    "pres & hold",
    "pres and hold",
    "hold to confirm",
    "nhấn và giữ",
]

HUMAN_CHECK = [
    "verify you're human",
    "confirm you're human",
    "hold the button",
    "reference id",
] + HOLD

HUMAN_WAIT = 180.0
HOLD_EXTRA = 20.0
CLEAR_FRAMES = 4
HOLD_SECONDS = 10.0  # thời gian tự nhấn giữ mỗi lần (giây)
HOLD_TRIES = 8       # số lần tự nhấn giữ tối đa
HUMAN_ROUNDS = 8     # số lượt xử lý bảng xác minh ở bước chờ tạo xong tài khoản
# Hết HUMAN_ROUNDS lượt vẫn chưa qua: tắt hẳn Roblox, mở lại và đăng ký lại CÙNG tài khoản đó,
# tối đa bấy nhiêu lần cho mỗi tài khoản (app.py).
HUMAN_RESTARTS = 5

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
SW_RESTORE = 9
# _now/_sleep: dùng bản định nghĩa ở đầu file (có nghe lệnh tạm dừng/dừng của CONTROL). Không
# định nghĩa lại ở đây: định nghĩa lại sẽ ghi đè cho CẢ module, bấm Dừng không còn tác dụng.


def _beep(kind: Optional[int] = None) -> None:
    try:
        import winsound
        sound_type = kind if kind is not None else winsound.MB_ICONEXCLAMATION
        winsound.MessageBeep(sound_type)
    except Exception:
        pass


def _send_human_check_mouse(flags: int) -> None:
    user32.mouse_event(flags, 0, 0, 0, 0)


def _normalize_pos(pos: Any) -> Optional[Tuple[float, float]]:
    """
    Chuẩn hóa kết quả của find_text về tọa độ tâm (x, y) theo client area.
    Hỗ trợ dạng (x, y) hoặc (x1, y1, x2, y2) hoặc dict có x/y/w/h.
    """
    if not pos:
        return None

    if isinstance(pos, dict):
        if {"x", "y", "width", "height"} <= pos.keys():
            return (pos["x"] + pos["width"] / 2.0, pos["y"] + pos["height"] / 2.0)
        if {"x", "y"} <= pos.keys():
            return (float(pos["x"]), float(pos["y"]))
        return None

    if isinstance(pos, (list, tuple)):
        if len(pos) == 2 and all(isinstance(v, (int, float)) for v in pos):
            return (float(pos[0]), float(pos[1]))
        if len(pos) >= 4 and all(isinstance(v, (int, float)) for v in pos[:4]):
            x1, y1, x2, y2 = pos[:4]
            # Nếu x2 > x1 và y2 > y1 thì coi là bounding box
            if x2 > x1 and y2 > y1:
                return ((x1 + x2) / 2.0, (y1 + y2) / 2.0)
            return (float(x1), float(y1))

    return None


def _focus_window(hwnd: int) -> None:
    """Khôi phục nếu đang minimize và đưa cửa sổ lên trên."""
    if not hwnd:
        return
    try:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        user32.SetForegroundWindow(hwnd)
    except Exception:
        pass


def move_mouse_to_client(hwnd: int, client_x: float, client_y: float) -> None:
    """Đổi tọa độ client của cửa sổ hwnd sang tọa độ màn hình và di chuyển chuột."""
    pt = ctypes.wintypes.POINT(int(round(client_x)), int(round(client_y)))
    if not user32.ClientToScreen(hwnd, ctypes.byref(pt)):
        raise RuntimeError("Không chuyển được tọa độ client sang tọa độ màn hình.")
    user32.SetCursorPos(pt.x, pt.y)


def _find_hold_pos(lines: Any, find_text: Callable, img: Any = None) -> Optional[Tuple[float, float]]:
    for term in HOLD:
        raw_pos = find_text(lines, term)
        norm = _normalize_pos(raw_pos)
        if norm is not None:
            return norm
    # Nếu ảnh gốc OCR đọc sót nút 'Press and hold', thử đọc lại vùng giữa phóng to
    if img is not None and "read_lines_zoom" in globals():
        try:
            zoom_lines = read_lines_zoom(img)
            for term in HOLD:
                raw_pos = find_text(zoom_lines, term)
                norm = _normalize_pos(raw_pos)
                if norm is not None:
                    return norm
        except Exception:
            pass
    return None


def _has_human_check(lines: Any, find_text: Callable) -> bool:
    for term in HUMAN_CHECK:
        if find_text(lines, term):
            return True
    return False


def _move_and_focus_hold(hwnd: int, pos: Tuple[float, float]) -> Tuple[int, int]:
    """Đưa cửa sổ lên trước bằng bring_to_front (kèm AttachThreadInput) và di chuyển
    chuột thật tới tọa độ client `pos` bằng SendInput + SetCursorPos."""
    if "bring_to_front" in globals():
        bring_to_front(hwnd)
    else:
        _focus_window(hwnd)
    _sleep(0.2)

    pt = wintypes.POINT(int(round(pos[0])), int(round(pos[1])))
    if not user32.ClientToScreen(hwnd, ctypes.byref(pt)):
        raise ctypes.WinError(ctypes.get_last_error())

    # Di chuyển chuột vài bước để kích hoạt hover giống người dùng thật
    for i in range(6, -1, -1):
        _send_mouse(0, pt.x - i * 4, pt.y - i * 2)
        _sleep(0.015)
    user32.SetCursorPos(pt.x, pt.y)
    _sleep(0.15)
    return pt.x, pt.y


def _hold_mouse(
    hwnd: int,
    pos: Tuple[float, float],
    hold_seconds: float,
    capture_window: Optional[Callable] = None,
    read_lines: Optional[Callable] = None,
    find_text: Optional[Callable] = None,
    poll_interval: float = 1.0,
) -> None:
    """
    Đưa cửa sổ lên trước, di chuyển chuột tới tâm nút, nhấn giữ trong hold_seconds
    và luôn thả chuột ở khối finally. Nếu truyền đủ hàm OCR thì kiểm tra định kỳ
    để dừng giữ sớm nếu nút đã biến mất.
    """
    _move_and_focus_hold(hwnd, pos)

    _send_mouse(MOUSEEVENTF_LEFTDOWN)
    start = _now()
    try:
        while (_now() - start) < hold_seconds:
            remaining = hold_seconds - (_now() - start)
            _sleep(min(poll_interval, remaining))

            if capture_window and read_lines and find_text:
                try:
                    img = capture_window(hwnd)
                    lines = read_lines(img)
                    if _find_hold_pos(lines, find_text, img=img) is None:
                        break
                except Exception:
                    pass
    finally:
        _send_mouse(MOUSEEVENTF_LEFTUP)


# Dấu X đóng bảng xác minh nằm ở góc trên-trái cửa sổ, cùng chỗ dấu X đóng trang Settings
# (thanh tiêu đề của trang web trong app): vùng dò và điểm bấm mặc định theo tọa độ client.
HUMAN_X_AREA = 60          # dò trong ô vuông 60x60 px ở góc trên-trái
HUMAN_X_DEFAULT = (20, 20)  # không dò được thì bấm đúng chỗ này


def _find_human_check_x(img: Any, lines: Any, hold_pos: Optional[Tuple[float, float]] = None):
    """Dấu X góc trên-trái cửa sổ (như dấu X đóng trang Settings). OCR thường đọc dấu X thành chữ
    "x": lấy chữ "x" nhỏ trong vùng HUMAN_X_AREA ở góc trên-trái; không đọc được thì lấy tâm các nét
    tối trong vùng đó; vẫn không có thì bấm HUMAN_X_DEFAULT. Trả về (x, y) theo tọa độ client."""
    W, H = img.size
    for t, (x, y, w, h) in lines:
        cx, cy = x + w / 2, y + h / 2
        if _norm(t) == "x" and w <= 30 and h <= 30 and cx < HUMAN_X_AREA and cy < HUMAN_X_AREA:
            return int(cx), int(cy)
    gray = img.convert("L")
    px = gray.load()
    xs, ys = [], []
    for yy in range(3, min(HUMAN_X_AREA, H)):
        for xx in range(3, min(HUMAN_X_AREA, W)):
            if px[xx, yy] < 90:
                xs.append(xx)
                ys.append(yy)
    if 8 <= len(xs) <= 400:  # vài nét mảnh của dấu X (không phải cả mảng tối)
        return sum(xs) // len(xs), sum(ys) // len(ys)
    return HUMAN_X_DEFAULT


def close_human_check(hwnd, img, lines, hold_pos, log, capture_window, read_lines, find_text,
                      tries=2) -> bool:
    """Tự nhấn giữ hết lượt mà chưa qua: bấm dấu X góc trên-trái đóng bảng xác minh (về lại form
    tạo tài khoản; bước chờ sau đó tự bấm lại "Create Account"). Trả về True nếu bảng xác minh
    đã tắt."""
    for attempt in range(1, tries + 1):
        CONTROL.check()
        pos = _find_human_check_x(img, lines, hold_pos)
        save_debug(img, "humancheck-x", log)
        log(f"Bấm dấu X góc trái tại ({pos[0]}, {pos[1]}) để đóng bảng xác minh (lần {attempt}).")
        move_mouse_to(hwnd, *pos)
        _sleep(0.3)
        click_foreground(hwnd, *pos)
        _sleep(2.0)
        try:
            img = capture_window(hwnd)
            lines = read_lines(img)
        except (RuntimeError, TypeError, OSError):
            continue
        if not _has_human_check(lines, find_text):
            log("Đã đóng bảng xác minh.")
            return True
        hold_pos = _find_hold_pos(lines, find_text) or hold_pos
    log("Bấm dấu X mà bảng xác minh vẫn còn.")
    return False


def wait_human_check(
    log: Callable[[str], None],
    state: Any,
    target_window: Callable[[Any], int],
    capture_window: Callable[[int], Any],
    read_lines: Callable[[Any], Any],
    find_text: Callable[[Any, str], Any],
    timeout: float = HUMAN_WAIT,
    hold_seconds: float = HOLD_SECONDS,
    hold_tries: int = HOLD_TRIES,
) -> bool:
    _beep()
    log("Đang chờ xác minh người thật...")

    deadline = _now() + timeout
    hold_seen = False
    tries_used = 0
    reported_max_tries = False
    logged_ocr_miss = False
    clear = 0

    while _now() < deadline:
        CONTROL.check()
        _sleep(1.5)

        hwnd = target_window(state)
        if not hwnd:
            clear = 0
            continue

        try:
            img = capture_window(hwnd)
        except (RuntimeError, TypeError, OSError):
            clear = 0
            continue

        lines = read_lines(img)
        hold_pos = _find_hold_pos(lines, find_text, img=img)
        is_hold = hold_pos is not None
        is_check = is_hold or _has_human_check(lines, find_text)

        if is_check and not is_hold and not logged_ocr_miss:
            logged_ocr_miss = True
            ocr_texts = [t for t, _ in lines]
            log(f"Thấy bảng xác minh nhưng chưa bắt được nút hold (OCR: {ocr_texts}).")

        if is_hold and not hold_seen:
            hold_seen = True
            deadline += HOLD_EXTRA
            if hold_tries:
                log(f"Phát hiện 'Press and hold' tại ({int(hold_pos[0])}, {int(hold_pos[1])}) - đang tự nhấn giữ.")
            else:
                try:
                    sx, sy = _move_and_focus_hold(hwnd, hold_pos)
                    log(f"Đã đưa chuột tới ({sx}, {sy}), bắt đầu nhấn giữ 10s...")
                    _send_mouse(MOUSEEVENTF_LEFTDOWN)
                    try:
                        _sleep(10.0)
                    finally:
                        _send_mouse(MOUSEEVENTF_LEFTUP)
                    log("Đã thả chuột sau 10s - nếu chưa qua hãy nhấn giữ thủ công.")
                except Exception as exc:
                    log(f"Không đưa/giữ được chuột tại nút xác minh: {exc}")
            try:
                import winsound
                _beep(winsound.MB_ICONASTERISK)
            except Exception:
                pass

        if is_hold and tries_used < hold_tries:
            tries_used += 1
            log(f"Nhấn giữ lần {tries_used}/{hold_tries} ({hold_seconds:g} giây)...")
            try:
                _hold_mouse(
                    hwnd=hwnd,
                    pos=hold_pos,
                    hold_seconds=hold_seconds,
                    capture_window=capture_window,
                    read_lines=read_lines,
                    find_text=find_text,
                )
            except Exception as exc:
                log(f"Lỗi khi tự nhấn giữ lần {tries_used}: {exc}")
            clear = 0
            continue

        if is_hold and hold_tries and tries_used >= hold_tries and not reported_max_tries:
            reported_max_tries = True
            # Hết lượt tự nhấn giữ: đóng bảng xác minh bằng dấu X góc trái -> về form tạo tài
            # khoản, người gọi (bước chờ tạo xong) tự bấm lại "Create Account".
            log(f"Đã tự nhấn giữ {hold_tries} lần chưa qua: đóng bảng xác minh bằng dấu X góc trái.")
            if close_human_check(hwnd, img, lines, hold_pos, log, capture_window, read_lines,
                                 find_text):
                return True
            log("Không đóng được bảng xác minh - hãy nhấn giữ thủ công.")

        if is_check:
            clear = 0
            continue

        clear += 1
        if clear >= CLEAR_FRAMES:
            log("Bảng xác minh đã tắt, làm tiếp.")
            return True

    log("Hết giờ chờ xác minh người thật.")
    return False

def _expected_after(steps, i):
    """Chữ phải thấy sau khi bấm ở bước `i` (= chữ mà bước kế tiếp sẽ tìm), hoặc None nếu
    bước kế tiếp không tìm chữ trên màn hình."""
    if i + 1 >= len(steps):
        return None
    nxt = steps[i + 1]
    if nxt[0] in ("click", "type", "password", "scroll", "click_once", "type_username") \
            and len(nxt) > 1 and nxt[1]:
        return nxt[1]
    return None


def _confirm_click(text, expect, timeout, mode, log, state):
    """Bấm `text` rồi chưa chắc đã có tác dụng (vd app vừa mở, chưa nhận bấm): chờ chữ `expect`
    của bước sau hiện ra. Chưa hiện mà `text` vẫn còn trên màn hình thì bấm lại. Trả về False
    nếu bấm CONFIRM_CLICKS lần mà màn hình bước sau vẫn không hiện."""
    def grab():
        try:
            return capture_window(_target_window(state))
        except (RuntimeError, TypeError):
            return None

    def wait_expect(wait):
        found = wait_for_any([expect] + HUMAN_CHECK, wait, lambda *_: None, state)
        if found in HUMAN_CHECK:
            if not wait_human_check(log, state, _target_window, capture_window,
                                   read_lines, find_text, hold_tries=0):
                return False
            found = wait_for_any([expect], timeout, log, state)
        return bool(found)

    for attempt in range(1, CONFIRM_CLICKS):
        before = grab()
        if wait_expect(CONFIRM_WAIT):
            return True
        now = grab()
        if now is not None and any(find_text(read_lines(now), t) for t in HUMAN_CHECK):
            return wait_expect(1)  # bảng xác minh vừa hiện
        # Chỉ bấm lại khi màn hình đứng yên hoàn toàn từ lúc bấm và chữ vừa bấm vẫn còn: cú
        # bấm không ăn. Màn hình có đổi (đang tải, vd đang đăng nhập) thì chờ tiếp, không bấm
        # thêm (tránh bấm 2 lần).
        if before is None or now is None or screen_changed(before, now, 0.002) \
                or not find_text(read_lines(now), text):
            break
        log(f"↻ Bấm '{text}' chưa có tác dụng (chưa thấy '{expect}'): bấm lại (lần {attempt}).")
        ocr_find_and_click(text, timeout, mode, log, False, state, retries=1)
    return wait_expect(timeout)


FORM_WHEEL_NOTCHES = 10


def wheel_form(state, up=True, notches=FORM_WHEEL_NOTCHES, until=None, tries=3):
    """Để chuột giữa cửa sổ đang làm việc rồi lăn hẳn lên đầu (hoặc xuống cuối) form.
    `until`: chữ phải thấy sau khi lăn (vd "=Username"): chưa thấy thì lăn thêm (Roblox có lúc
    bỏ bớt nấc lăn gửi quá nhanh), tối đa `tries` lượt. Trả về True nếu thấy (hoặc không có
    `until`)."""
    hwnd = _target_window(state)
    if not hwnd:
        return False
    r = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(r))
    for _ in range(tries if until else 1):
        move_mouse_to(hwnd, r.right // 2, r.bottom // 2)
        _sleep(0.1)  # chuột đứng trên form rồi mới lăn (lăn ngay có thể bị bỏ)
        for _ in range(notches):
            _send_wheel(1 if up else -1)
            _sleep(0.03)
        _sleep(0.6)  # chờ form lăn xong
        if not until:
            return True
        try:
            if find_text(read_lines(capture_window(hwnd)), until):
                return True
        except RuntimeError:
            pass
    return False


def run_steps(steps, timeout=30, mode="foreground", log=print, dry_run=False,
              names_path=DEFAULT_NAMES, username=None, password=None, on_step=None,
              start_at=0, info=None, replace_name=None, on_cookie_charge=None):
    """Chạy lần lượt các bước, dừng ở bước đầu tiên thất bại. Mỗi bước là:
       ("click", chữ)          hoặc một chuỗi: tìm chữ rồi bấm
       ("scroll", từ, đến)     để chuột tại chữ `từ`, lăn tới khi thấy chữ `đến`
       ("type", chữ)           bấm vào ô có chữ đó rồi gõ tên tiếp theo trong `names_path`
       ("password", chữ)       bấm vào ô có chữ đó rồi gõ PASSWORD
       ("close", chữ)          nếu có popup chứa chữ đó thì bấm dấu X để đóng
       ("try", chữ)            bấm chữ đó 1 lần, không được cũng chạy tiếp
       ("done_if", chữ)        thấy chữ đó (trong DONE_WAIT giây) thì dừng, coi như xong;
                               bước "try" ngay trước không có tác dụng thì chạy tiếp ngay
       ("open_url", url)       mở url bằng trình duyệt; các bước sau làm trên trình duyệt
       ("type_username", chữ)  bấm vào ô có chữ đó rồi gõ tên tài khoản vừa tạo
       ("click_rightmost", chữ) bấm biểu tượng ngoài cùng bên phải cùng hàng với chữ đó
       ("click_back", chữ, n)  bấm chữ đó; chưa hiện thì làm lại n bước bấm ngay trước rồi tìm lại
       ("wait", "A|B"[, giây]) chờ chữ A hoặc B hiện ra (không bấm)
       ("close_roblox",)       tắt hẳn app Roblox; ("roblox",) sau đó sẽ mở lại
       ("get_cookie_logout",)  lấy cookie, Bypass Cookie FR, mở Chromium và logout all
       ("password_tab",)       nhấn Tab sang ô kế tiếp rồi gõ PASSWORD
       ("roblox",)             quay lại làm việc trên cửa sổ Roblox
    Nếu Roblox lúc đầu bị thu nhỏ thì thu nhỏ lại khi xong, trừ khi bước cuối là lăn
    (lúc đó Roblox và chuột được để nguyên để bấm tiếp bằng tay).
    `username`: tên gõ ở bước "type"/"type_username" (bỏ trống: lấy từ file `names_path`).
    `password`: mật khẩu (bỏ trống: PASSWORD). `on_step(i, n, step)`: gọi khi bắt đầu mỗi bước.
    `start_at`: bắt đầu từ bước thứ mấy (đếm từ 0) để chạy tiếp sau lỗi; các bước trước đó
    được bỏ qua (bỏ qua bước mở web thì dùng cửa sổ trình duyệt Roblox đang mở).
    `replace_name`: tên vừa bị báo trùng, đang nằm trong ô Username của form đang mở: bước
    gõ tên sẽ lăn lên, gõ đè `username` vào ô đó (dùng khi chạy tiếp từ bước gõ tên).
    `info`: dict, được ghi info["failed_step"] = bước bị lỗi (đếm từ 0); nếu lỗi vì Roblox
    báo tên `username` không dùng được thì có thêm info["name_taken"] = tên đó.
    Tạm dừng/dừng qua CONTROL; khi dừng thì ném StopRequested.
    Trả về True nếu mọi bước đều xong."""
    steps = [("click", s) if isinstance(s, str) else tuple(s) for s in steps]
    password = password or PASSWORD
    state = {}
    if username:
        state["last_name"] = username
    if info is None:
        info = {}

    def name_taken(delay, wait, err=None):
        """Tên vừa gõ (state["check_name"]) có bị Roblox báo lỗi không. Có thì ghi
        info["name_taken"] và cho bước lỗi là bước gõ tên (để người gọi gõ tên khác)."""
        check = state.get("check_name")
        if not check or dry_run:
            return False
        err = err or username_rejected(log, state, delay=delay, wait=wait)
        if not err:
            return False
        log(f"✖ Tên '{check[0]}' không dùng được ({err}).")
        info["name_taken"] = check[0]
        state["fail_at"] = check[1]
        state.pop("check_name", None)
        return True

    # Bước vào Settings (nếu có): trang Settings báo lỗi ở các bước sau đó thì mở lại Roblox rồi
    # quay về bước này (state["goto"]).
    settings_at = next((k for k, s in enumerate(steps) if s[0] == "open_settings"), None)
    ok = True
    i = -1
    while True:
        i = state.pop("goto", i + 1)
        if i >= len(steps):
            break
        step = steps[i]
        in_settings = settings_at is not None and i > settings_at and not dry_run
        if i < start_at:
            # Bỏ qua bước này nhưng giữ đúng cửa sổ đang làm việc (trình duyệt hay Roblox).
            if step[0] == "open_url":
                state["url_step"] = i
                hwnd = find_browser_window()
                if hwnd:
                    state["window"] = hwnd
            elif step[0] == "roblox":
                state.pop("window", None)
            continue
        CONTROL.check()
        info["current_step"] = i
        if on_step:
            on_step(i, len(steps), step)
        log(f"--- Bước {i + 1}/{len(steps)}: {step[0]} {' -> '.join(step[1:])}")
        if step[0] == "year":
            # Hộp ngày sinh mở ra với cột trống ("----"): lăn chọn từng cột trước, rồi chọn
            # năm tại hàng đang chọn (không có chữ mốc năm như thường lệ).
            # ("year", mốc, năm, "only_year"): bỏ qua bước dò cột trống, chỉ chọn năm (chỉ
            # dùng khi chắc chắn tháng/ngày có sẵn; hiện không kịch bản nào dùng).
            only_year = len(step) > 3 and step[3] == "only_year"
            at = None if dry_run or only_year else fill_empty_birthday(timeout, log, state)
            if at is False:
                ok = False
            else:
                ok = ocr_select_birth_year(step[1], step[2], timeout, log, dry_run, state,
                                           at=at)
        elif step[0] == "scroll":
            # ("scroll", từ, đến, "up"/"down"[, số nấc mỗi lượt])
            down = len(step) > 3 and step[3] == "down"
            notches = (int(step[4]) if len(step) > 4
                       else FAST_SCROLL_NOTCHES if down else 1)
            ok = ocr_scroll_to(step[1], step[2], timeout, log, dry_run, state,
                               direction="down" if down else "up", notches=notches,
                               abort=SETTINGS_ERRORS if in_settings else ())
        elif step[0] == "type":
            if username and replace_name and not dry_run:
                # Gõ lại tên vào form đang mở (tên trước bị trùng): ô Username giờ chứa tên
                # cũ chứ không còn chữ gợi ý, và form có thể đã bị đẩy xuống (dòng gợi ý
                # "Try: ..."): lăn lên đầu form, bấm vào ô có tên cũ rồi gõ đè tên mới.
                state["retyping"] = True
                # Lăn tới khi thấy nhãn "Username" (ô Username nằm ngay dưới): lăn chưa đủ thì
                # ô bị thanh tiêu đề che, bấm theo dòng lỗi sẽ trúng thanh tiêu đề.
                if not wheel_form(state, up=True, until="=Username"):
                    log("Lăn lên chưa thấy nhãn 'Username': tìm ô theo dòng lỗi.")
                # Cách chính: thấy dòng "There are errors with the username" là bấm vào ô ngay
                # trên dòng đó gõ tên mới luôn (không cần đọc lại tên cũ).
                done = retype_username_by_error(username, log, state)
                field = "=" + replace_name
                hwnd_f = pos = None
                if done is None:
                    # Không thấy dòng lỗi: tìm ô theo tên cũ như trước.
                    hwnd_f, _, pos = wait_for_text(field, 3, lambda *_: None, state)
                if done is not None:
                    ok = done
                else:
                    # (Không dò tên cũ theo kiểu "gần giống": các nút gợi ý "Try: ..." ngay dưới ô có
                    # tên gần giống tên cũ, dễ bấm nhầm vào đó.)
                    if pos:
                        ok = ocr_find_and_type(field, username, timeout, log, dry_run, state)
                    elif wait_for_any([step[1]], 2, lambda *_: None, state):
                        ok = ocr_find_and_type(step[1], username, timeout, log, dry_run, state)
                    else:
                        # Không đọc ra tên cũ lẫn chữ gợi ý: bấm vào ô ngay dưới nhãn "Username".
                        log(f"Không đọc được tên cũ '{replace_name}': gõ vào ô dưới nhãn Username.")
                        ok = type_below_label("=Username", username, log, state)
                state["check_name"] = (username, i)
            elif username:
                ok = ocr_find_and_type(step[1], username, timeout, log, dry_run, state)
                state["check_name"] = (username, i)
            # (Tên vừa gõ được kiểm tra ở bước mật khẩu: bấm vào ô mật khẩu, chưa gõ, đọc lỗi tên.)
            state.pop("name_ok", None)
            if not username:
                ok = ocr_type_next_name(step[1], names_path, timeout, log, dry_run, state)
        elif step[0] == "try":
            worked = ocr_find_and_click(step[1], timeout, mode, log, dry_run, state, retries=1)
            state["last_try_failed"] = not worked
            if not worked:
                log(f"Bấm '{step[1]}' không có tác dụng, chạy tiếp.")
            ok = True
        elif step[0] == "done_if":
            if state.pop("last_try_failed", False):
                log("Bước trước không có tác dụng: chưa xong, chạy tiếp ngay.")
                ok = True
                continue
            if len(step) > 2:
                # ("done_if", chữ_xong, chữ_chưa_xong): chờ một trong hai chữ hiện ra.
                found = wait_for_any([step[1], step[2]], LAUNCH_WAIT, log, state)
                if found == step[2]:
                    # Thấy chữ "chưa xong" có thể là màn hình đang chuyển: chờ thêm xem chữ
                    # "xong" có hiện ra không rồi mới kết luận.
                    log(f"Thấy '{step[2]}', chờ thêm {DONE_WAIT}s xem có '{step[1]}' không...")
                    found = wait_for_any([step[1]], DONE_WAIT, log, state) or found
                pos = found == step[1]
            else:
                _, _, pos = wait_for_text(step[1], DONE_WAIT, log, state)
            if pos:
                log(f"Thấy '{step[1]}': đã xong, bỏ qua các bước còn lại.")
                break
            log("Chưa xong, chạy tiếp các bước sau.")
            ok = True
        elif step[0] == "wait":
            # "A|B|C": chờ chữ nào hiện trước cũng được.
            wait = int(step[2]) if len(step) > 2 else timeout
            texts = step[1].split("|")
            if in_settings:
                texts += SETTINGS_ERRORS  # băng đỏ lỗi trang Settings: khỏi chờ hết giờ
            pending = state.pop("check_name", None)
            if pending and not dry_run:
                # Lỗi tên có thể hiện trễ (sau khi đã bấm Create Account): canh luôn ở đây.
                texts += USERNAME_ERRORS
            # Xét bảng xác minh TRƯỚC chữ màn hình Home: bảng hiện đè lên app mà chữ phía sau
            # (Home, For you...) vẫn đọc được thì không được coi là đã tạo xong.
            watch = (HUMAN_CHECK if any(k in texts for k in ("Unchecked", "For you", "Home")) else []) + texts
            def pass_human(found):
                """Xử lý bảng xác minh tối đa HUMAN_ROUNDS lượt. Trả về (chữ thấy sau cùng hoặc None,
                True nếu check human không qua: hết giờ chờ hoặc hết lượt mà bảng vẫn còn)."""
                rounds = 0
                while found in HUMAN_CHECK and rounds < HUMAN_ROUNDS:
                    rounds += 1
                    # Xác minh là trạng thái trung gian, chưa chứng minh tài khoản đã tạo xong.
                    # Tự nhấn giữ tối đa HOLD_TRIES lần nếu nút còn hiện / hiện lại; chỉ tiếp tục
                    # khi bảng xác minh tắt.
                    verified = wait_human_check(log, state, _target_window, capture_window,
                                                read_lines, find_text, hold_tries=HOLD_TRIES)
                    if not verified:
                        return None, True
                    found = wait_for_any(watch + ["Create Account#-1"] + HUMAN_CHECK, min(wait, 25),
                                         log, state)
                    if found in HUMAN_CHECK:
                        log(f"Vẫn còn xác minh ({found}): tiếp tục xử lý lượt {rounds + 1}...")
                        continue
                    if found == "Create Account#-1":
                        log("Sau xác minh ra form tạo acc: bấm 'Create Account#-1' để redirect...")
                        if ocr_find_and_click("Create Account#-1", timeout, mode, log, dry_run, state):
                            found = wait_for_any(watch + HUMAN_CHECK, wait, log, state)
                        else:
                            return None, False
                if found in HUMAN_CHECK:
                    # Hết HUMAN_ROUNDS lượt mà bảng xác minh vẫn còn: chưa tạo được tài khoản.
                    return None, True
                return found, False

            found = dry_run or wait_for_any(watch, wait, log, state)
            if pending and found in USERNAME_ERRORS:
                # Lỗi tên phải hiện liên tục mới tính (có thể chỉ thoáng qua lúc Roblox đang kiểm
                # tra tên): hết lỗi thì chờ tiếp màn hình tạo xong (không canh lỗi tên nữa).
                err = username_rejected(log, state, delay=0, wait=1.5)
                if err:
                    found = err
                else:
                    log(f"Lỗi tên '{found}' chỉ hiện thoáng qua: chờ tiếp...")
                    found = wait_for_any([t for t in watch if t not in USERNAME_ERRORS],
                                         wait, log, state)
            found, human_failed = pass_human(found)
            if not human_failed and not found and not dry_run and i > 0 \
                    and steps[i - 1][0] == "click":
                hwnd_cur = _target_window(state)
                if hwnd_cur:
                    try:
                        cur_lines = read_lines(capture_window(hwnd_cur))
                        if find_text(cur_lines, steps[i - 1][1]):
                            log(f"Đang ở màn '{steps[i - 1][1]}' chưa qua: bấm lại rồi chờ tiếp...")
                            if ocr_find_and_click(steps[i - 1][1], timeout, mode, log, dry_run, state):
                                found = wait_for_any(watch, wait, log, state)
                                # Bấm lại có thể làm bảng xác minh hiện ra: xử lý như trên.
                                found, human_failed = pass_human(found)
                    except StopRequested:
                        raise
                    except Exception:
                        pass
            if human_failed and not dry_run:
                # Người gọi (app.py) sẽ tắt hẳn Roblox, mở lại rồi đăng ký lại từ đầu cùng tên/mật khẩu.
                log("✖ Check human không qua (hết giờ chờ hoặc hết lượt xử lý).")
                info["human_failed"] = True
                ok = False
            elif pending and found in USERNAME_ERRORS:
                state["check_name"] = pending
                name_taken(delay=0, wait=0, err=found)
                ok = False
            elif in_settings and found in SETTINGS_ERRORS:
                state["settings_error"] = found
                ok = False
            else:
                ok = bool(found)
        elif step[0] == "dismiss_cookie":
            ok = dry_run or dismiss_cookie_banner(step[1], log, state)
        elif step[0] == "click_if":
            # Có chữ đó (trong vài giây) thì bấm, không có thì bỏ qua; luôn chạy tiếp.
            wait = int(step[2]) if len(step) > 2 else 5
            if wait_for_any([step[1]], wait, lambda *_: None, state):
                ocr_find_and_click(step[1], 5, mode, log, dry_run, state, retries=1)
            else:
                log(f"Không có '{step[1].lstrip('=')}', bỏ qua.")
            ok = True
        elif step[0] == "wait_gone":
            wait = int(step[2]) if len(step) > 2 else timeout
            ok = dry_run or wait_text_gone(step[1], wait, log, state)
        elif step[0] == "close_tab":
            ok = dry_run or close_browser_tab(log, state)
        elif step[0] == "close_window":
            # Bấm dấu X của cửa sổ Roblox, không kill (bản chạy ngầm còn giữ để mở lại nhanh).
            ok = dry_run or close_roblox_window(log)
            state.pop("window", None)
        elif step[0] == "reopen_roblox":
            # Mở lại Roblox mà không tắt bản chạy ngầm trước (đi cùng close_window).
            # ("reopen_roblox", "player"): mở bản Roblox Player cài từ web (vào thẳng Create Account).
            state.pop("window", None)
            if dry_run:
                hwnd = None
            elif len(step) > 1 and step[1] == "player":
                # Vừa bấm X: chờ một chút cho Roblox tắt hẳn rồi mới mở lại (như mở tay).
                log(f"Chờ {PLAYER_REOPEN_DELAY:g} giây sau khi bấm X rồi mới mở lại...")
                _sleep(PLAYER_REOPEN_DELAY)
                hwnd = reopen_roblox_player(log)
            else:
                hwnd = reopen_roblox_keep_background(log)
            if hwnd:
                bring_to_front(hwnd)
            ok = dry_run or bool(hwnd)
        elif step[0] == "close_roblox":
            # ("close_roblox", "kill"): kill thẳng, không gửi lệnh đóng cửa sổ (xem close_roblox)
            ok = dry_run or close_roblox(log, graceful=not (len(step) > 1 and step[1] == "kill"))
        elif step[0] == "get_cookie_logout":
            if dry_run:
                ok = True
            else:
                import cookie_flow
                api_attempt = 0
                ok = False
                while True:
                    CONTROL.check()
                    api_attempt += 1
                    try:
                        res = cookie_flow.run(
                            state.get("last_name") or username,
                            password,
                            log,
                            on_charge=on_cookie_charge,
                        )
                        if res is False:
                            raise RuntimeError("cookie_flow.run trả về False")
                        ok = True
                        break
                    except StopRequested:
                        raise
                    except Exception as exc:
                        log(f"Lỗi get_cookie_logout (lần {api_attempt}): {exc}")
                        log("Tự gọi lại get_cookie_logout sau 2s...")
                        _sleep(2.0)
        elif step[0] == "roblox":
            state.pop("window", None)
            hwnd = find_roblox_window()
            if not hwnd and not dry_run:
                hwnd = open_roblox_and_wait(log)
            if hwnd and not dry_run:
                if user32.IsIconic(hwnd):
                    user32.ShowWindow(hwnd, SW_RESTORE)
                bring_to_front(hwnd)
                _sleep(0.5)
            log("Quay lại cửa sổ Roblox.")
            ok = bool(hwnd) or dry_run
        elif step[0] == "click_menu":
            ok = click_menu_button(timeout, log, dry_run, state)
        elif step[0] == "open_settings":
            ok = open_settings(timeout, mode, log, dry_run, state)
        elif step[0] == "dismiss_popups":
            ok = dismiss_home_popups(timeout, log, dry_run, state)
        elif step[0] == "save_cookie":
            # Đọc .ROBLOSECURITY của tài khoản vừa tạo ngay trên máy (WebView2 bản Store ghi
            # cookie ra đĩa), giải mã rồi ghi vào file. Không cần cổng debug, không gọi BoneVN.
            if dry_run or state.get("cookie_saved"):
                # dry-run, hoặc đã lấy cookie ở lần trước trong cùng tài khoản này: khỏi làm lại
                # (bước save_cookie có thể xuất hiện 2 lần trong flow để thử lại — tránh ghi trùng).
                ok = True
            else:
                import local_cookie
                acc = state.get("last_name") or username
                # timeout đọc (giây) có thể truyền trong step: ("save_cookie", "12"). Lần thử sớm
                # (ngay sau tạo) để ngắn cho khỏi phí thời gian nếu cookie chưa kịp ghi; lần sau
                # (sau khi mở trang Security) để dài hơn vì đó là lần chắc ăn.
                ck_timeout = int(step[1]) if len(step) > 1 else 25
                got = local_cookie.read_roblosecurity(
                    expect_name=acc, timeout=ck_timeout, log=log,
                    should_cancel=lambda: CONTROL.stopped)
                if got:
                    cookie, name = got
                    path = os.path.join(BASE_DIR, "accounts_cookies_v3.txt")
                    local_cookie.save_to_file(path, name, password, cookie)
                    state["cookie_saved"] = True
                    log(f"Đã lấy cookie cho {name} và ghi vào {os.path.basename(path)} "
                        f"(…{cookie[-6:]}).")
                    ok = True
                else:
                    # Không lấy được thì không làm hỏng quy trình: báo rồi chạy tiếp. Flow v3 còn
                    # một bước save_cookie dự phòng ở cuối (trước khi đăng xuất) để thử lại.
                    log("Chưa lấy được cookie cục bộ lần này (cookie có thể chưa ghi xuống đĩa).")
                    ok = True
        elif step[0] == "save_cookie_cdp":
            # Đọc .ROBLOSECURITY SỐNG từ bộ nhớ WebView2 qua CDP (cổng debug đã bật từ lúc Roblox
            # khởi động). Khác save_cookie đọc đĩa: CDP lấy được NGAY cả khi trang Security còn mở
            # (không dính khoá file / flush đĩa / giải mã), nên gọi được TRƯỚC log-out-all mà không
            # cần đóng trang. Chỉ nối CDP ở đây (sau signup) để lúc tạo tài khoản không rớt check human.
            if dry_run or state.get("cookie_saved"):
                ok = True
            else:
                import local_cookie
                acc = state.get("last_name") or username
                port = int(step[1]) if len(step) > 1 else 9222
                ck_timeout = int(step[2]) if len(step) > 2 else 30
                got = local_cookie.read_roblosecurity_cdp(
                    expect_name=acc, port=port, timeout=ck_timeout, log=log,
                    should_cancel=lambda: CONTROL.stopped)
                if got:
                    cookie, name = got
                    path = os.path.join(BASE_DIR, "accounts_cookies_v3.txt")
                    local_cookie.save_to_file(path, name, password, cookie)
                    state["cookie_saved"] = True
                    log(f"Đã lấy cookie (CDP) cho {name} và ghi vào {os.path.basename(path)} "
                        f"(…{cookie[-6:]}).")
                    ok = True
                else:
                    log("Chưa lấy được cookie qua CDP lần này (cổng debug chưa mở / app chưa xong?).")
                    ok = True
        elif step[0] == "close_security_web":
            ok = close_security_web(log, dry_run, state)
        elif step[0] == "local_logout_store":
            ok = local_logout_store(log, dry_run, state)
        elif step[0] == "sign_out_store":
            ok = sign_out_store(log, dry_run, state)
        elif step[0] == "click_once":
            # Bấm 1 lần rồi đi tiếp, không bấm lại kể cả khi màn hình chưa đổi ngay.
            _, _, pos = wait_for_text(step[1], timeout, log, state)
            ok = bool(pos)
            if pos:
                ocr_find_and_click(step[1], 5, mode, log, dry_run, state, retries=1)
        elif step[0] == "click_back":
            done = step[3].split("|") if len(step) > 3 else []
            ok = _click_or_redo(steps[max(i - int(step[2]), 0):i], step[1], timeout, mode, log,
                                dry_run, state, done)
        elif step[0] == "password_tab":
            ok = press_tab_and_type(password, log, dry_run, state, secret=True)
        elif step[0] == "click_rightmost":
            ok = ocr_click_rightmost(step[1], timeout, log, dry_run, state)
        elif step[0] == "open_url":
            state["url_step"] = i
            ok = open_url(step[1], log, dry_run, state)
        elif step[0] == "type_username":
            ok = ocr_type_username(step[1], names_path, timeout, log, dry_run, state)
            state["user_step"] = i
            if ok and not dry_run:
                # Gõ xong, trình duyệt hiện hộp nhỏ "Use Passkey from another device" dưới ô
                # tên: bấm vào ô Password lúc này chỉ làm đóng hộp đó, con trỏ vẫn ở ô tên và
                # mật khẩu bị gõ đè vào tên. Bấm ra ngoài (tiêu đề form) để đóng hộp trước.
                _sleep(0.8)
                click_page_spot(LOGIN_SPOT, log, state)
                _sleep(0.5)
        elif step[0] == "close":
            wait = int(step[2]) if len(step) > 2 else POPUP_WAIT
            ok = ocr_close_popup(step[1], wait, log, dry_run, state)
        elif step[0] == "password":
            if state.get("retyping") and not wait_for_any([step[1]], 2, lambda *_: None, state):
                # Gõ lại tên: ô mật khẩu đã có mật khẩu (không còn chữ gợi ý) và đang báo
                # "Username must be set first": gõ lại mật khẩu vào ô ngay dưới nhãn Password.
                ok = type_below_label("=Password", password, log, state)
            else:
                # Trong app Roblox, bước sau là bấm nút (Create Account): gõ mật khẩu xong đưa chuột
                # bấm nút đó luôn. Không làm khi đang gõ lại tên (phải chờ đọc lỗi tên trước) hay
                # trên web (sau mật khẩu còn kiểm tra ô tên).
                nxt = steps[i + 1] if i + 1 < len(steps) else None
                ahead = (nxt[1] if nxt and nxt[0] == "click" and len(nxt) > 1
                         and not state.get("retyping") and not state.get("window") else None)
                check = None
                if state.get("check_name") and not state.get("window") and not dry_run:
                    def check():
                        # Đã bấm vào ô mật khẩu, CHƯA gõ: tên vừa gõ lỗi thì Roblox hiện "There are
                        # errors with the username" / "Username must be set first" -> đổi tên khác
                        # luôn, không gõ mật khẩu. Gõ lại tên thì chờ lâu hơn (lỗi tên cũ còn sót).
                        bad, passed = username_error_on_blur(
                            log, state, hold=1.2 if state.get("retyping") else 0.8)
                        state["name_ok"] = passed
                        if bad:
                            name_taken(delay=0, wait=0, err=bad)
                            return False
                        log(f"Tên '{state['check_name'][0]}' "
                            + ("dùng được." if passed else "chưa thấy báo lỗi: gõ mật khẩu."))
                        return True
                ok = ocr_find_and_type(step[1], password, timeout, log, dry_run, state,
                                       secret=True, then_click=ahead, before_type=check)
            name = state.get("last_name")
            if ok and not dry_run and state.get("window") and "user_step" in state and name:
                # Trên web: ô tên phải vẫn còn đúng tên (mật khẩu có thể bị gõ nhầm vào ô tên
                # nếu cú bấm vào ô Password không ăn). Sai thì làm lại từ bước gõ tên.
                ok = _fix_login_fields(name, password, steps[state["user_step"]][1], step[1],
                                       timeout, log, state)
            # Gõ mật khẩu xong là bấm Create Account luôn, KHÔNG đứng chờ đọc lỗi tên ở đây: nút
            # Create Account bị khoá khi tên lỗi (bấm cũng vô hại), lỗi tên được bắt ở bước bấm
            # (bấm không được) hoặc bước chờ tạo xong ngay sau đó (có canh USERNAME_ERRORS).
            # Riêng lúc gõ lại tên: lỗi của tên cũ còn hiện một lúc, phải kiểm tra ở đây (chờ lỗi
            # cũ biến mất) để bước sau không tưởng nhầm tên mới cũng bị lỗi.
            if ok and state.get("retyping") and not state.get("name_ok") \
                    and name_taken(delay=1.0, wait=1.5):
                ok = False
        else:
            # Bấm luôn, không đọc lỗi tên trước (đỡ một lượt OCR). Còn chờ kết quả kiểm tra tên
            # thì đọc lỗi tên khi bấm không được; bấm được thì bước chờ sau đó canh lỗi tên.
            if state.pop("clicked_ahead", None) == step[1]:
                # Đã bấm nút này ngay khi gõ xong mật khẩu (bước trước): không bấm lại.
                log(f"Đã bấm '{step[1]}' ngay sau khi gõ mật khẩu.")
                state.pop("last_screen", None)
                continue
            known = None
            last = state.pop("last_screen", None)
            if state.pop("retyping", False):
                # Đã lăn lên đầu form để gõ lại tên: lăn xuống lại cho thấy nút bấm.
                wheel_form(state, up=False)
                last = None  # form vừa lăn: vị trí cũ không còn đúng
            if last and _now() - last[2] < 2.0:
                # Bước trước (gõ mật khẩu) vừa đọc màn hình: thấy nút trong đó thì bấm luôn.
                p = find_text(last[1], step[1])
                if p:
                    known = (last[0], p)
            ok = ocr_find_and_click(step[1], timeout, mode, log, dry_run, state, known=known)
            expect = _expected_after(steps, i)
            if ok and expect and not dry_run:
                ok = _confirm_click(step[1], expect, timeout, mode, log, state)
            if not ok and state.get("check_name"):
                name_taken(delay=0, wait=1.0)
            if not ok and not dry_run and "user_step" in state and "url_step" in state \
                    and i - state["user_step"] <= 2:
                # Bấm đăng nhập mà không vào được (nút còn mờ do ô trống/sai, sai mật
                # khẩu...): làm lại từ bước mở trang đăng nhập (trang mới, ô trống).
                log("Đăng nhập web không thành công: làm lại từ bước mở web.")
                save_debug(capture_window(_target_window(state)), "login-failed", log)
                state["fail_at"] = state["url_step"]
        if not ok and in_settings:
            # Trang Settings hiện băng đỏ "An unknown error occurred." -> không có nút Log Out of
            # All: tắt hẳn Roblox, mở lại (vẫn đăng nhập như lúc vừa tạo xong), tắt popup rồi làm
            # lại từ bước vào Settings.
            err = state.pop("settings_error", None) or settings_error_on_screen(state)
            if err:
                n = state.get("settings_restarts", 0) + 1
                state["settings_restarts"] = n
                if n <= SETTINGS_RESTARTS:
                    log(f"⚠ Trang Settings báo lỗi '{err}': tắt Roblox, mở lại rồi làm lại từ "
                        f"bước {settings_at + 1} (lần {n}/{SETTINGS_RESTARTS}).")
                    if restart_to_home(timeout, log, state):
                        state["goto"] = settings_at
                        continue
                else:
                    log(f"Đã mở lại Roblox {SETTINGS_RESTARTS} lần mà trang Settings vẫn báo lỗi.")
        if not ok:
            info["failed_step"] = state.pop("fail_at", i)
            break
    if state.get("restored") and not dry_run and not (ok and steps[-1][0] == "scroll"):
        hwnd = find_roblox_window()
        if hwnd:
            _sleep(0.5)
            user32.ShowWindow(hwnd, SW_MINIMIZE)  # thu nhỏ lại như lúc đầu
    return ok


class _StepAction(argparse.Action):
    """Gom --text và --scroll vào một danh sách bước, giữ đúng thứ tự gõ trên dòng lệnh."""

    def __call__(self, parser, namespace, values, option_string=None):
        steps = list(getattr(namespace, "steps", None) or [])
        if self.dest in ("scroll", "scroll_down"):
            if ":" not in values:
                parser.error(f"{option_string} cần dạng TỪ:ĐẾN, vd --scroll 2020:2013")
            a, b = (v.strip() for v in values.split(":", 1))
            steps.append(("scroll", a, b, "down" if self.dest == "scroll_down" else "up"))
        elif self.dest in ("password_tab", "roblox"):
            steps.append((self.dest,))
        elif self.dest in ("type", "password", "close", "done_if", "open_url", "type_username",
                           "click_rightmost", "try"):
            steps.append((self.dest, values))
        else:
            steps.append(("click", values))
        namespace.steps = steps


def main():
    parser = argparse.ArgumentParser(description="Bấm nút trong Roblox bằng cách đọc chữ (OCR)")
    parser.set_defaults(steps=None)
    parser.add_argument("--text", action=_StepAction,
                        help="Chữ trên nút cần bấm. Lặp lại nhiều lần để bấm lần lượt, "
                             "vd: --text \"Create Account\" --text \"Date\" (mặc định: Create Account)")
    parser.add_argument("--scroll", action=_StepAction, metavar="TỪ:ĐẾN",
                        help="Để chuột tại chữ TỪ rồi lăn tới khi thấy chữ ĐẾN, vd --scroll 2020:2013. "
                             "Chạy theo đúng thứ tự cùng các --text")
    parser.add_argument("--scroll-down", action=_StepAction, metavar="TỪ:ĐẾN",
                        help="Giống --scroll nhưng lăn xuống thật nhanh (mỗi lượt FAST_SCROLL_NOTCHES nấc "
                             "rồi mới đọc chữ). Bỏ trống TỪ để đặt chuột giữa cửa sổ, "
                             "vd --scroll-down \":Log Out\"")
    parser.add_argument("--type", action=_StepAction, metavar="CHỮ",
                        help="Bấm vào ô có chữ CHỮ rồi gõ tên tiếp theo trong file --names, "
                             "vd --type \"Don't use your real name\"")
    parser.add_argument("--close", action=_StepAction, metavar="CHỮ",
                        help="Nếu hiện popup có chữ CHỮ thì bấm dấu X góc trên-phải để đóng; "
                             f"không hiện trong {POPUP_WAIT} giây thì bỏ qua. "
                             "vd --close \"Stay in the game\"")
    parser.add_argument("--try", action=_StepAction, metavar="CHỮ",
                        help="Bấm chữ CHỮ đúng 1 lần, không bấm lại; không được cũng chạy tiếp "
                             "(và --done-if ngay sau đó sẽ không chờ). vd --try \"Log Out#3\"")
    parser.add_argument("--done-if", action=_StepAction, metavar="CHỮ",
                        help=f"Chờ tối đa {DONE_WAIT} giây: thấy CHỮ thì coi như xong, bỏ qua các bước "
                             "còn lại; không thấy thì chạy tiếp. vd --done-if \"Create Account\"")
    parser.add_argument("--open-url", action=_StepAction, metavar="URL",
                        help="Mở URL bằng trình duyệt mặc định; các bước sau làm trên cửa sổ trình duyệt")
    parser.add_argument("--password-tab", action=_StepAction, nargs=0,
                        help="Nhấn Tab sang ô kế tiếp rồi gõ mật khẩu (PASSWORD). Dùng ngay sau "
                             "--type-username, khi chữ trong ô mật khẩu khó đọc")
    parser.add_argument("--roblox", action=_StepAction, nargs=0,
                        help="Quay lại làm việc trên cửa sổ Roblox (sau các bước trên trình duyệt)")
    parser.add_argument("--click-rightmost", action=_StepAction, metavar="CHỮ",
                        help="Bấm biểu tượng ngoài cùng bên phải cùng hàng với chữ CHỮ, "
                             "vd --click-rightmost Search (bánh răng trên web Roblox)")
    parser.add_argument("--type-username", action=_StepAction, metavar="CHỮ",
                        help="Bấm vào ô có chữ CHỮ rồi gõ tên tài khoản vừa tạo "
                             "(hoặc tên cuối cùng trong names_used.txt)")
    parser.add_argument("--password", action=_StepAction, metavar="CHỮ",
                        help="Bấm vào ô có chữ CHỮ rồi gõ mật khẩu (biến PASSWORD trong code), "
                             "vd --password \"At least 8 characters\"")
    parser.add_argument("--names", default=DEFAULT_NAMES,
                        help="File danh sách tên, mỗi dòng một tên (mặc định: names.txt cạnh script). "
                             "Tên đã gõ được chuyển sang names_used.txt")
    parser.add_argument("--mode", choices=["background", "foreground"], default="foreground",
                        help="foreground: chuột thật, chớp nhanh rồi trả lại (dùng được với Roblox); "
                             "background: bấm ngầm (Roblox Player bỏ qua kiểu này)")
    parser.add_argument("--timeout", type=float, default=30)
    parser.add_argument("--list", action="store_true", help="Chỉ in các chữ đọc được, không bấm")
    parser.add_argument("--save", help="Lưu ảnh chụp cửa sổ ra file (để kiểm tra)")
    args = parser.parse_args()

    enable_dpi_awareness()

    if args.list or args.save:
        hwnd = find_roblox_window()
        if not hwnd:
            sys.exit("Không thấy cửa sổ Roblox.")
        unminimize_in_background(hwnd)
        img = capture_window(hwnd)
        if args.save:
            img.save(args.save)
            print(f"Đã lưu {args.save} ({img.width}x{img.height}).")
        if args.list:
            if is_blank(img):
                print("Ảnh chụp bị trống/đen.")
            for text, (x, y, w, h) in read_lines(img):
                print(f"  ({int(x + w / 2):4d}, {int(y + h / 2):4d})  {text}")
        return

    ok = run_steps(args.steps or ["Create Account"], args.timeout, args.mode, names_path=args.names)
    sys.exit(0 if ok else 2)


if __name__ == "__main__":
    main()
