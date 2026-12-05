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
    python ocr_click.py --list                 # chỉ in ra các chữ đọc được, không bấm
"""
import argparse
import ctypes
import re
import sys
import time
from ctypes import wintypes

from PIL import Image

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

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


def find_text(lines, target):
    """Tìm dòng khớp `target` (hoặc chữ tương đương trong TEXT_ALIASES). Ưu tiên khớp
    nguyên dòng (để "Log In" không trúng "Log in to Roblox"), sau đó mới tới dòng có chứa.
    Trả về tâm (x, y) hoặc None."""
    targets = [_norm(t) for t in TEXT_ALIASES.get(target.lower().strip(), [target])]
    exact = [b for t in targets for text, b in lines if _norm(text) == t]
    partial = [b for t in targets for text, b in lines if t in _norm(text)]
    for group in (exact, partial):
        if group:
            x, y, w, h = group[0]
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


class _INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("mi", _MOUSEINPUT), ("_pad", ctypes.c_byte * 32)]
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


def click_foreground(hwnd, x, y):
    """Đưa Roblox lên trước, bấm bằng chuột thật, rồi trả lại cửa sổ và chuột như cũ."""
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
    user32.SetCursorPos(prev_mouse.x, prev_mouse.y)
    if prev_win and prev_win != hwnd:
        bring_to_front(prev_win)


# ---------------------------------------------------------------- quy trình chính
def ocr_find_and_click(text, timeout=30, mode="background", log=print, dry_run=False):
    """Chờ tối đa `timeout` giây cho chữ `text` xuất hiện trong cửa sổ Roblox rồi bấm.
    Trả về True nếu đã bấm (hoặc đã thấy, khi dry_run)."""
    deadline = time.time() + timeout
    restored = False
    warned_blank = False
    while time.time() < deadline:
        hwnd = find_roblox_window()
        if not hwnd:
            log("Chưa thấy cửa sổ Roblox...")
            time.sleep(1)
            continue
        if user32.IsIconic(hwnd):
            if mode == "background":
                log("Roblox đang thu nhỏ: khôi phục ở dưới cùng (không lấy focus)...")
                restored = unminimize_in_background(hwnd) or restored
            else:
                log("Roblox đang thu nhỏ: khôi phục để đọc chữ...")
                restored = unminimize_in_background(hwnd) or restored

        img = capture_window(hwnd)
        if is_blank(img):
            if not warned_blank:
                log("Ảnh chụp cửa sổ Roblox bị trống/đen, đang thử lại...")
                warned_blank = True
            time.sleep(1)
            continue

        pos = find_text(read_lines(img), text)
        if pos:
            log(f"Thấy '{text}' tại ({pos[0]}, {pos[1]}) trong cửa sổ Roblox.")
            if dry_run:
                return True
            # Bấm rồi đọc lại màn hình: nếu chữ vẫn nằm đúng chỗ cũ tức là chưa
            # chuyển màn hình (vd cú bấm đầu chỉ làm Roblox nhận focus) -> bấm lại.
            for attempt in range(1, 4):
                if mode == "background":
                    click_background(hwnd, *pos)
                else:
                    click_foreground(hwnd, *pos)
                time.sleep(1.5)
                after = find_text(read_lines(capture_window(hwnd)), text)
                if not after or abs(after[0] - pos[0]) > 5 or abs(after[1] - pos[1]) > 5:
                    log(f"Đã bấm '{text}' ({mode}), màn hình đã chuyển.")
                    break
                log(f"Lần {attempt}: màn hình chưa đổi, bấm lại...")
            else:
                log(f"Đã bấm '{text}' 3 lần nhưng màn hình không đổi.")
                return False
            if restored:
                time.sleep(0.5)
                user32.ShowWindow(hwnd, SW_MINIMIZE)  # thu nhỏ lại như lúc đầu
            return True
        time.sleep(1)

    log(f"Không thấy chữ '{text}' sau {timeout:g} giây.")
    return False


def main():
    parser = argparse.ArgumentParser(description="Bấm nút trong Roblox bằng cách đọc chữ (OCR)")
    parser.add_argument("--text", default="Create Account", help="Chữ trên nút cần bấm")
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

    ok = ocr_find_and_click(args.text, args.timeout, args.mode)
    sys.exit(0 if ok else 2)


if __name__ == "__main__":
    main()
