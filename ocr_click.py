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
    python ocr_click.py --list                 # chỉ in ra các chữ đọc được, không bấm
"""
import argparse
import ctypes
import os
import re
import sys
import time
from ctypes import wintypes

from PIL import Image

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# Mật khẩu gõ vào ở bước --password.
PASSWORD = "123456kl"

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


def enable_dpi_awareness():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


# ---------------------------------------------------------------- tìm cửa sổ
def _process_name(pid):
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value.rsplit("\\", 1)[-1].lower()
        return ""
    finally:
        kernel32.CloseHandle(h)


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
        name = _process_name(pid.value)
        title = _window_title(hwnd)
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
    target, index = _split_index(target)
    targets = [_norm(t) for t in TEXT_ALIASES.get(target.lower().strip(), [target])]
    exact = [b for t in targets for text, b in lines if _norm(text) == t]
    partial = [b for t in targets for text, b in lines if t in _norm(text)]
    for group in (exact, partial):
        group = sorted(set(group), key=lambda b: (b[1], b[0]))  # từ trên xuống
        if index is None:
            pick = group[0] if group else None
        elif index > 0:
            pick = group[index - 1] if len(group) >= index else None
        else:
            pick = group[index] if len(group) >= -index else None
        if pick:
            x, y, w, h = pick
            return int(x + w / 2), int(y + h / 2)
    return None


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


def _send_key(vk=0, scan=0, flags=0):
    inp = _INPUT(type=1)
    inp.ki.wVk, inp.ki.wScan, inp.ki.dwFlags = vk, scan, flags
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))


def select_all():
    """Nhấn Ctrl+A (để chữ gõ sau đó thay hết chữ cũ trong ô)."""
    _send_key(VK_CONTROL)
    _send_key(VK_A)
    _send_key(VK_A, flags=KEYEVENTF_KEYUP)
    _send_key(VK_CONTROL, flags=KEYEVENTF_KEYUP)


def type_text(text, delay=0.05):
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


def click_foreground(hwnd, x, y, then=None):
    """Đưa Roblox lên trước, bấm bằng chuột thật, rồi trả lại cửa sổ và chuột như cũ.
    `then`: hàm gọi ngay sau khi bấm, lúc Roblox vẫn đang có focus (vd để gõ chữ)."""
    prev_win = user32.GetForegroundWindow()
    prev_mouse = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(prev_mouse))
    pt = wintypes.POINT(x, y)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    if not bring_to_front(hwnd):
        print("Cảnh báo: không đưa được Roblox lên trước.")
    time.sleep(0.3)
    # Đi chuột vài bước tới nút (để Roblox thấy chuột "hover"), dừng một chút rồi nhấn-giữ-nhả.
    for i in range(6, -1, -1):
        _send_mouse(0, pt.x - i * 4, pt.y - i * 2)
        time.sleep(0.02)
    time.sleep(0.15)
    _send_mouse(MOUSEEVENTF_LEFTDOWN)
    time.sleep(0.12)
    _send_mouse(MOUSEEVENTF_LEFTUP)
    time.sleep(0.3)
    if then:
        then()
        time.sleep(0.2)
    user32.SetCursorPos(prev_mouse.x, prev_mouse.y)
    if prev_win and prev_win != hwnd:
        bring_to_front(prev_win)


# ---------------------------------------------------------------- quy trình chính
def wait_for_text(text, timeout, log=print, state=None):
    """Chờ tối đa `timeout` giây cho chữ `text` xuất hiện trong cửa sổ Roblox.
    Nếu Roblox đang thu nhỏ thì khôi phục (không lấy focus) và ghi state["restored"] = True.
    Trả về (hwnd, img, (x, y)), hoặc (hwnd, None, None) nếu hết giờ."""
    if state is None:
        state = {}
    deadline = time.time() + timeout
    warned_blank = False
    hwnd = None
    while time.time() < deadline:
        hwnd = find_roblox_window()
        if not hwnd:
            log("Chưa thấy cửa sổ Roblox...")
            time.sleep(1)
            continue
        if user32.IsIconic(hwnd):
            log("Roblox đang thu nhỏ: khôi phục ở dưới cùng (không lấy focus)...")
            if unminimize_in_background(hwnd):
                state["restored"] = True
        try:
            img = capture_window(hwnd)
        except RuntimeError:
            time.sleep(1)
            continue
        if is_blank(img):
            if not warned_blank:
                log("Ảnh chụp cửa sổ Roblox bị trống/đen, đang thử lại...")
                warned_blank = True
            time.sleep(1)
            continue
        pos = find_text(read_lines(img), text)
        if pos:
            log(f"Thấy '{text}' tại ({pos[0]}, {pos[1]}) trong cửa sổ Roblox.")
            return hwnd, img, pos
        time.sleep(1)
    log(f"Không thấy chữ '{text}' sau {timeout:g} giây.")
    return hwnd, None, None


def ocr_find_and_click(text, timeout=30, mode="background", log=print, dry_run=False, state=None):
    """Chờ chữ `text` xuất hiện trong cửa sổ Roblox rồi bấm.
    Trả về True nếu đã bấm (hoặc đã thấy, khi dry_run)."""
    hwnd, img, pos = wait_for_text(text, timeout, log, state)
    if not pos:
        return False
    if dry_run:
        return True
    # Bấm rồi chụp lại màn hình. Coi là bấm được nếu chữ biến mất/đổi chỗ, hoặc
    # màn hình đổi rõ rệt (vd mở danh sách chọn ngày mà chữ "Date" vẫn nằm yên).
    # Nếu không đổi gì (vd cú bấm đầu chỉ làm Roblox nhận focus) -> bấm lại.
    for attempt in range(1, 4):
        if mode == "background":
            click_background(hwnd, *pos)
        else:
            click_foreground(hwnd, *pos)
        time.sleep(1.5)
        try:
            after_img = capture_window(hwnd)
        except RuntimeError:
            log(f"Đã bấm '{text}' ({mode}), cửa sổ đã thay đổi.")
            return True
        after = find_text(read_lines(after_img), text)
        moved = not after or abs(after[0] - pos[0]) > 5 or abs(after[1] - pos[1]) > 5
        if moved or screen_changed(img, after_img):
            log(f"Đã bấm '{text}' ({mode}), màn hình đã đổi.")
            return True
        log(f"Lần {attempt}: màn hình chưa đổi, bấm lại...")
    log(f"Đã bấm '{text}' 3 lần nhưng màn hình không đổi.")
    return False


def ocr_scroll_to(anchor, target, timeout=30, log=print, dry_run=False, state=None,
                  max_scrolls=60, direction="up"):
    """Tìm chữ `anchor` (vd "2020"), để chuột thật tại đó rồi lăn từng nấc (`direction`:
    "up" hoặc "down") cho tới khi thấy chữ `target` (vd "2013"). `anchor` rỗng: để chuột
    ở giữa cửa sổ Roblox. Chuột được để nguyên tại chỗ, Roblox được để ở trước.
    Trả về True nếu đã thấy `target`."""
    if state is None:
        state = {}
    if anchor:
        hwnd, img, pos = wait_for_text(anchor, timeout, log, state)
        if not pos:
            return False
    else:
        hwnd = find_roblox_window()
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
    log(f"Đã để chuột tại '{anchor}', lăn {'lên' if up else 'xuống'} tới '{target}'...")
    for _ in range(max_scrolls):
        found = find_text(lines, target)
        if found:
            log(f"Đã thấy '{target}' tại ({found[0]}, {found[1]}).")
            return True
        _send_wheel(1 if up else -1)  # lăn một nấc
        time.sleep(0.4)  # chờ danh sách lăn xong
        lines = read_lines(capture_window(hwnd))
    if find_text(lines, target):
        log(f"Đã thấy '{target}'.")
        return True
    log(f"Lăn {max_scrolls} nấc mà không thấy '{target}'.")
    return False


DEFAULT_NAMES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "names.txt")


def next_name(path):
    """Tên đầu tiên còn lại trong file danh sách (mỗi dòng một tên), hoặc None nếu hết."""
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                return line.strip()
    return None


def mark_name_used(path, name):
    """Xoá `name` khỏi file danh sách và ghi thêm vào file *_used.txt bên cạnh."""
    with open(path, encoding="utf-8") as f:
        names = [l.strip() for l in f if l.strip()]
    if name in names:
        names.remove(name)
    with open(path, "w", encoding="utf-8") as f:
        f.write("".join(n + "\n" for n in names))
    root, ext = os.path.splitext(path)
    with open(f"{root}_used{ext}", "a", encoding="utf-8") as f:
        f.write(name + "\n")


def ocr_find_and_type(text, value, timeout=30, log=print, dry_run=False, state=None,
                      secret=False):
    """Tìm ô có chữ gợi ý `text` (vd "Don't use your real name"), bấm vào rồi gõ `value`.
    `secret`: không in `value` ra log (vd mật khẩu).
    Luôn dùng chuột/bàn phím thật. Trả về True nếu đã gõ."""
    shown = "*" * len(value) if secret else value
    hwnd, img, pos = wait_for_text(text, timeout, log, state)
    if not pos:
        return False
    if dry_run:
        log(f"Sẽ gõ '{shown}'.")
        return True

    def do_type():
        select_all()
        time.sleep(0.05)
        type_text(value)

    # Coi là gõ được nếu đọc thấy chữ đã gõ trong ô, hoặc chữ gợi ý `text` đã biến mất
    # (ô mật khẩu chỉ hiện dấu chấm nên chỉ dựa vào cách thứ hai).
    for attempt in range(1, 4):
        click_foreground(hwnd, *pos, then=do_type)
        time.sleep(1.0)
        try:
            lines = read_lines(capture_window(hwnd))
        except RuntimeError:
            lines = []
        if (not secret and find_text(lines, value)) or not find_text(lines, text):
            log(f"Đã gõ '{shown}' vào ô '{text}'.")
            return True
        log(f"Lần {attempt}: chưa thấy chữ trong ô, thử lại...")
    log(f"Không gõ được vào ô '{text}'.")
    return False


def ocr_type_next_name(text, names_path=DEFAULT_NAMES, timeout=30, log=print, dry_run=False,
                       state=None):
    """Gõ tên tiếp theo trong file `names_path` vào ô có chữ `text`.
    Gõ xong thì chuyển tên đó sang file *_used.txt."""
    name = next_name(names_path)
    if not name:
        log(f"Hết tên trong {names_path}.")
        return False
    ok = ocr_find_and_type(text, name, timeout, log, dry_run, state)
    if ok and not dry_run:
        mark_name_used(names_path, name)
    return ok


def run_steps(steps, timeout=30, mode="foreground", log=print, dry_run=False,
              names_path=DEFAULT_NAMES):
    """Chạy lần lượt các bước, dừng ở bước đầu tiên thất bại. Mỗi bước là:
       ("click", chữ)          hoặc một chuỗi: tìm chữ rồi bấm
       ("scroll", từ, đến)     để chuột tại chữ `từ`, lăn tới khi thấy chữ `đến`
       ("type", chữ)           bấm vào ô có chữ đó rồi gõ tên tiếp theo trong `names_path`
       ("password", chữ)       bấm vào ô có chữ đó rồi gõ PASSWORD
    Nếu Roblox lúc đầu bị thu nhỏ thì thu nhỏ lại khi xong, trừ khi bước cuối là lăn
    (lúc đó Roblox và chuột được để nguyên để bấm tiếp bằng tay).
    Trả về True nếu mọi bước đều xong."""
    steps = [("click", s) if isinstance(s, str) else tuple(s) for s in steps]
    state = {}
    ok = True
    for i, step in enumerate(steps):
        log(f"--- Bước {i + 1}/{len(steps)}: {step[0]} {' -> '.join(step[1:])}")
        if step[0] == "scroll":
            ok = ocr_scroll_to(step[1], step[2], timeout, log, dry_run, state,
                               direction=step[3] if len(step) > 3 else "up")
        elif step[0] == "type":
            ok = ocr_type_next_name(step[1], names_path, timeout, log, dry_run, state)
        elif step[0] == "password":
            ok = ocr_find_and_type(step[1], PASSWORD, timeout, log, dry_run, state, secret=True)
        else:
            ok = ocr_find_and_click(step[1], timeout, mode, log, dry_run, state)
        if not ok:
            break
    if state.get("restored") and not dry_run and not (ok and steps[-1][0] == "scroll"):
        hwnd = find_roblox_window()
        if hwnd:
            time.sleep(0.5)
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
        elif self.dest in ("type", "password"):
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
                        help="Giống --scroll nhưng lăn xuống. Bỏ trống TỪ để đặt chuột giữa cửa sổ, "
                             "vd --scroll-down \":Log Out\"")
    parser.add_argument("--type", action=_StepAction, metavar="CHỮ",
                        help="Bấm vào ô có chữ CHỮ rồi gõ tên tiếp theo trong file --names, "
                             "vd --type \"Don't use your real name\"")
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
