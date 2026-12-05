"""
Mở Roblox đã cài trên máy (bản Microsoft Store, không cần mở trang Store),
chờ cửa sổ Roblox hiện ra rồi bấm nút "Create Account" hoặc "Log In".

Cách dùng:
    python click_create.py
    python click_create.py --button login   # bấm nút Log In
    python click_create.py --confidence 0.7
    python click_create.py --no-launch      # Roblox đã mở sẵn, chỉ bấm Create Account
"""
import argparse
import ctypes
import subprocess
import sys
import time
from pathlib import Path

import pyautogui

# Kéo chuột vào góc trên-trái màn hình để dừng script khẩn cấp.
pyautogui.FAILSAFE = True

BASE_DIR = Path(__file__).resolve().parent
CREATE_IMAGE = BASE_DIR / "images" / "create.png"
LOGIN_IMAGE = BASE_DIR / "images" / "login.png"

# Tên nút -> (nhãn hiển thị, ảnh mặc định)
BUTTONS = {
    "create": ("Create Account", CREATE_IMAGE),
    "login": ("Log In", LOGIN_IMAGE),
}

# AppUserModelID mặc định của Roblox bản Microsoft Store (dùng khi không dò được).
DEFAULT_AUMID = "ROBLOXCORPORATION.ROBLOX_55nm5eh3cm0pr!App"
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def enable_dpi_awareness():
    """Trên Windows có scale 125%/150%, cần bật DPI awareness để tọa độ khớp."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def find_roblox_aumid():
    """Dò AppUserModelID của Roblox đã cài, qua lệnh PowerShell Get-StartApps."""
    cmd = [
        "powershell", "-NoProfile", "-Command",
        "(Get-StartApps | Where-Object { $_.Name -like '*Roblox*' -and $_.AppID -like '*!*' } "
        "| Select-Object -First 1).AppID",
    ]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=15,
                             creationflags=NO_WINDOW).stdout.strip()
        return out or None
    except Exception:
        return None


def launch_roblox(aumid=None):
    """Mở thẳng ứng dụng Roblox đã cài (giống bấm Open trong menu Start). Trả về AppID đã dùng."""
    aumid = aumid or find_roblox_aumid() or DEFAULT_AUMID
    subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{aumid}"])
    return aumid


def find_button(image, confidence):
    """Trả về tọa độ tâm nút, hoặc None nếu không thấy."""
    try:
        return pyautogui.locateCenterOnScreen(image, confidence=confidence, grayscale=True)
    except pyautogui.ImageNotFoundException:
        return None


def wait_and_click(name, image, timeout, confidence):
    """Chờ tối đa `timeout` giây cho nút xuất hiện rồi bấm. Trả về True nếu đã bấm."""
    image = Path(image)
    if not image.exists():
        print(f"[{name}] Không có file ảnh {image}.")
        return False

    print(f"[{name}] Đang tìm nút (tối đa {timeout:g} giây)...")
    deadline = time.time() + timeout
    while time.time() < deadline:
        pos = find_button(str(image), confidence)
        if pos:
            print(f"[{name}] Đã thấy nút tại ({int(pos.x)}, {int(pos.y)}). Đang bấm...")
            pyautogui.click(pos)
            return True
        time.sleep(0.5)

    print(f"[{name}] Không thấy nút sau {timeout:g} giây.")
    return False


def main():
    parser = argparse.ArgumentParser(description="Mở Roblox và bấm Create Account hoặc Log In")
    parser.add_argument("--button", choices=BUTTONS, default="create", help="Nút cần bấm: create hoặc login")
    parser.add_argument("--image", default=None, help="Ảnh nút (mặc định theo --button)")
    parser.add_argument("--timeout", type=float, default=60, help="Số giây chờ nút xuất hiện")
    parser.add_argument("--confidence", type=float, default=0.8, help="Độ khớp ảnh 0-1 (giảm xuống nếu không tìm thấy)")
    parser.add_argument("--no-launch", action="store_true", help="Không mở Roblox (đã mở sẵn)")
    args = parser.parse_args()
    label, default_image = BUTTONS[args.button]
    image = args.image or str(default_image)

    enable_dpi_awareness()

    if args.no_launch:
        print("Bỏ qua bước mở Roblox. Bắt đầu tìm sau 3 giây...")
        time.sleep(3)
    else:
        print("Đang mở Roblox...")
        aumid = launch_roblox()
        print(f"Đã mở Roblox ({aumid}).")

    if wait_and_click(label, image, args.timeout, args.confidence):
        print("Xong.")
    else:
        print("Gợi ý: chụp lại ảnh nút hoặc giảm --confidence (vd 0.7).")
        sys.exit(2)


if __name__ == "__main__":
    main()
