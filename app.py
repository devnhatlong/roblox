"""
Giao diện tạo tài khoản Roblox tự động (dùng ocr_click.py).

- Tên tài khoản: tăng dần (tiền tố + số), ngẫu nhiên (tiền tố + ký tự ngẫu nhiên)
  hoặc đọc từ file (mỗi dòng một tên).
- Mật khẩu mặc định cho mọi tài khoản.
- Log từng bước, bảng kết quả từng tài khoản.
- Phím tắt toàn cục (bấm được cả khi Roblox đang ở trước):
      F1  Bắt đầu (hoặc tiếp tục nếu đang tạm dừng)
      F2  Tạm dừng / Tiếp tục
      F3  Dừng hẳn

Chạy:  python app.py   (hoặc bấm đúp run_app.bat)
"""
import ctypes
import html
import os
import re
import sys
import threading
import time
from ctypes import wintypes
from datetime import datetime

import qtawesome as qta
from PySide6.QtCore import QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QTextCursor
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QFileDialog, QFrame,
    QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow, QPlainTextEdit,
    QComboBox, QProgressBar, QPushButton, QScrollArea, QSpinBox, QSplitter, QStackedWidget, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

import ocr_click as core
import bonevn_api
import config as bonevn_config

APP_DIR = core.BASE_DIR  # cạnh file .py, hoặc cạnh file .exe khi chạy bản đóng gói
USED_PATH = core._used_path(core.DEFAULT_NAMES)
CREATED_PATH = os.path.join(APP_DIR, "accounts_created.txt")
CREATED_PATH_V2 = os.path.join(APP_DIR, "accounts_created_v2.txt")  # tài khoản tạo bằng kịch bản v2
CREATED_PATH_V3 = os.path.join(APP_DIR, "accounts_created_v3.txt")  # tài khoản tạo bằng kịch bản v3


def created_path(flow):
    if flow is core.V2_FLOW:
        return CREATED_PATH_V2
    if flow in (core.V3_FLOW, core.V4_FLOW):
        return CREATED_PATH_V3
    return CREATED_PATH
TAKEN_PATH = core._taken_path(core.DEFAULT_NAMES)  # names_taken.txt: tên đã tồn tại

def create_step(flow):
    """Bước chờ popup "Stay in the game" sau khi bấm Create Account: qua được bước này là tài
    khoản đã thực sự được tạo."""
    return next(i for i, s in enumerate(flow) if s[0] == "wait" and "Stay in the game" in s[1])


def cookie_step(flow):
    """Bước lấy cookie qua API (có thể đã tính phí), hoặc None nếu kịch bản không có."""
    return next((i for i, s in enumerate(flow) if s[0] == "get_cookie_logout"), None)

C = dict(bg="#0e1016", card="#161922", field="#1d212c", border="#272c39", hover="#232838",
         text="#e7e9f0", muted="#8a91a6", accent="#7c8cff", accent2="#9aa6ff",
         green="#3ecf8e", red="#ff5d6c", amber="#f6b54a")

STEP_NAMES = {
    "click": "Bấm", "scroll": "Lăn", "year": "Chọn năm", "type": "Gõ tên", "password": "Gõ mật khẩu",
    "close": "Đóng popup", "try": "Thử bấm", "done_if": "Kiểm tra", "open_url": "Mở web",
    "type_username": "Gõ tên (web)", "password_tab": "Tab + mật khẩu",
    "click_rightmost": "Bấm biểu tượng", "roblox": "Về Roblox", "click_back": "Bấm xác nhận",
    "close_roblox": "Tắt Roblox", "wait": "Chờ", "close_tab": "Đóng web",
    "click_once": "Bấm 1 lần", "wait_gone": "Chờ tắt",
    "click_if": "Bấm nếu có", "click_menu": "Bấm menu ☰", "dismiss_popups": "Tắt popup",
    "sign_out_store": "Đăng xuất trong app",
    "close_window": "Bấm X cửa sổ Roblox", "reopen_roblox": "Mở lại Roblox",
    "open_settings": "Vào Settings (More / menu ☰)",
    "save_cookie": "Lấy cookie (đọc trên máy)",
    "save_cookie_cdp": "Lấy cookie (CDP, bộ nhớ)",
    "close_security_web": "Đóng trang Security",
    "local_logout_store": "Đăng xuất cục bộ",
"dismiss_cookie": "Tắt thanh cookie",
    "get_cookie_logout": "Lấy cookie, Bypass FR và đăng xuất phiên khác",
}


def step_text(step):
    kind, args = step[0], [a for a in step[1:] if a not in ("up", "down")]
    if kind == "scroll":
        args = list(step[1:3])  # bỏ hướng lăn và số nấc
    elif kind == "click_back":
        args = [step[1]]  # bỏ số bước làm lại và các chữ "đã xong"
    elif kind == "dismiss_cookie":
        args = []
    elif kind == "close_roblox":
        args = []
    elif kind == "year":
        args = list(step[1:3])  # bỏ cờ "only_year"
    if kind in ("click_back", "close", "wait", "wait_gone", "click_if", "close_roblox"):
        args = [a for a in args if not a.isdigit()]  # số giây / số bước, không cần hiện
    # Hiện gọn: bỏ "=" (khớp đúng chữ) và "#số" (chỗ thứ mấy), "A|B" thành "A / B".
    args = [" / ".join(dict.fromkeys(re.sub(r"#-?\d+$", "", p.strip()).lstrip("=")
                                     for p in a.split("|")))
            for a in args]
    return f"{STEP_NAMES.get(kind, kind)}  {' → '.join(args)}".strip()


# ---------------------------------------------------------------- tên tài khoản
def used_names():
    """Tên đã dùng (names_used.txt) và tên đã tồn tại (names_taken.txt), viết thường."""
    names = set()
    for path in (USED_PATH, TAKEN_PATH):
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                names |= {l.strip().lower() for l in f if l.strip()}
    return names


def name_maker(prefix, digits, after):
    """Hàm sinh tên tăng dần kế tiếp (sau số `after`), bỏ qua tên đã dùng/đã tồn tại."""
    counter = [after]

    def make():
        used = used_names()
        while True:
            counter[0] += 1
            name = f"{prefix}{str(counter[0]).zfill(digits)}"
            if name.lower() not in used:
                return name
    return make


def suggest_start(prefix):
    """Số tiếp theo sau số lớn nhất đã dùng/đã tồn tại với tiền tố này."""
    best = 0
    for name in used_names():
        if prefix and name.startswith(prefix.lower()):
            rest = name[len(prefix):]
            if rest.isdigit():
                best = max(best, int(rest))
    return best + 1


def gen_names(prefix, start, count, digits):
    return [f"{prefix}{str(start + i).zfill(digits)}" for i in range(count)]


NAME_CHARS = "abcdefghijklmnopqrstuvwxyz0123456789"  # ký tự cho phần ngẫu nhiên của tên
NAME_MIN, NAME_MAX = 3, 20                           # Roblox: tên dài 3-20 ký tự


def random_name_maker(prefix, lo, hi, taken=()):
    """Hàm sinh tên ngẫu nhiên: tiền tố + từ `lo` đến `hi` ký tự (chữ thường/số) ngẫu nhiên,
    không trùng tên đã dùng/đã tồn tại, tên trong `taken` hay tên đã sinh trước đó.
    `make(used)`: truyền sẵn tập tên đã dùng để khỏi đọc lại file (khi sinh cả loạt).
    Hết tên còn trống (phần ngẫu nhiên quá ngắn) thì báo RuntimeError."""
    import secrets
    seen = {n.lower() for n in taken}
    lo, hi = min(lo, hi), max(lo, hi)

    def make(used=None):
        if used is None:
            used = used_names()  # đọc lại: file được ghi thêm trong lúc chạy
        for _ in range(2000):
            length = lo + secrets.randbelow(hi - lo + 1)
            name = prefix + "".join(secrets.choice(NAME_CHARS) for _ in range(length))
            low = name.lower()
            if low not in used and low not in seen:
                seen.add(low)
                return name
        raise RuntimeError("Hết tên ngẫu nhiên còn trống: hãy tăng số ký tự ngẫu nhiên.")
    return make


def gen_random_names(prefix, count, lo, hi):
    make, used = random_name_maker(prefix, lo, hi), used_names()
    names = []
    for _ in range(count):
        try:
            names.append(make(used))
        except RuntimeError:
            break
    return names


PASSWORD_LENGTH = 12          # độ dài mặc định của mật khẩu ngẫu nhiên (chỉnh được trên giao diện)
PASSWORD_MIN, PASSWORD_MAX = 8, 32  # Roblox cần mật khẩu ít nhất 8 ký tự


def gen_password(length=PASSWORD_LENGTH):
    """Mật khẩu ngẫu nhiên (secrets): chữ thường + chữ hoa + số, có ít nhất 1 ký tự mỗi loại.
    Không dùng ký tự đặc biệt để gõ vào Roblox không bị lỗi bàn phím."""
    import secrets
    import string
    pools = (string.ascii_lowercase, string.ascii_uppercase, string.digits)
    alphabet = "".join(pools)
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(length))
        if all(any(c in pool for c in pw) for pool in pools):
            return pw


def append_line(path, line):
    with open(path, "a", encoding="utf-8") as f:
        f.write(line + "\n")


# ---------------------------------------------------------------- phím tắt toàn cục
class HotkeyThread(QThread):
    """Đăng ký F1/F2/F3 bằng RegisterHotKey: nhận được cả khi cửa sổ khác đang ở trước."""
    pressed = Signal(int)
    failed = Signal(str)

    KEYS = {1: 0x70, 2: 0x71, 3: 0x72}  # F1, F2, F3

    def run(self):
        u32 = ctypes.WinDLL("user32")
        u32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND,
                                    wintypes.UINT, wintypes.UINT]
        self._tid = ctypes.windll.kernel32.GetCurrentThreadId()
        registered = []
        for hid, vk in self.KEYS.items():
            if u32.RegisterHotKey(None, hid, 0x4000, vk):  # MOD_NOREPEAT
                registered.append(hid)
            else:
                self.failed.emit(f"F{hid}")
        msg = wintypes.MSG()
        while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312:  # WM_HOTKEY
                self.pressed.emit(int(msg.wParam))
        for hid in registered:
            u32.UnregisterHotKey(None, hid)

    def quit_loop(self):
        tid = getattr(self, "_tid", None)
        if tid:
            ctypes.windll.user32.PostThreadMessageW(tid, 0x0012, 0, 0)  # WM_QUIT
        self.wait(1000)


# ---------------------------------------------------------------- luồng chạy quy trình
class RunWorker(QThread):
    log = Signal(str)
    step = Signal(int, int, str)
    account_started = Signal(int)          # số dòng trong bảng
    account_finished = Signal(int, str)    # dòng, "ok" | "created" | "fail" | "stopped" | "taken"
    account_added = Signal(str)            # tên mới thêm vào cuối bảng (thay cho tên đã tồn tại)
    cookie_cost = Signal(int, int)         # dòng, chi phí API mới (VND)
    balance_refresh = Signal()            # tải lại số dư sau khi gọi API
    password_set = Signal(int, str)        # dòng, mật khẩu dùng cho tài khoản ở dòng đó
    done = Signal(str, int, int)           # kết quả, dòng dừng lại, bước dừng lại (-1: không có)

    def __init__(self, accounts, password, timeout, delay, stop_on_error, auto_retry,
                 offset=0, start_at=0, make_name=None, flow=None, random_every=0,
                 password_length=PASSWORD_LENGTH):
        """`accounts`: các tên cần chạy; tên đầu tiên ứng với dòng `offset` trong bảng và
        chạy từ bước `start_at` (để chạy tiếp sau lỗi). `make_name()`: sinh thêm tên mới khi
        một tên bị báo đã tồn tại (chế độ tăng dần), để vẫn đủ số tài khoản.
        `random_every` > 0: mật khẩu ngẫu nhiên, cứ tạo xong bấy nhiêu tài khoản thì sinh mật
        khẩu mới; `password` lúc đó là mật khẩu cho tài khoản đầu tiên (chạy tiếp: mật khẩu đã
        gõ cho tài khoản đang dở), None thì sinh mới."""
        super().__init__()
        self.accounts, self.password = list(accounts), password
        self.random_every = random_every
        self.password_length = password_length
        self._pw_created = 0  # số tài khoản đã tạo xong với mật khẩu hiện tại
        self.timeout, self.delay, self.stop_on_error = timeout, delay, stop_on_error
        self.auto_retry, self.offset, self.start_at = auto_retry, offset, start_at
        self.make_name = make_name
        self.flow = flow or core.DEFAULT_FLOW
        self.create_step = create_step(self.flow)
        self.cookie_step = cookie_step(self.flow)
        self._created = False
        self._name = None

    def _mark_created(self):
        if not self._created:
            self._created = True
            append_line(USED_PATH, self._name)
            path = created_path(self.flow)
            append_line(path, f"{self._name}:{self.password}")
            self._pw_created += 1
            self.log.emit(f"✔ Đã tạo tài khoản {self._name} (lưu vào {os.path.basename(path)})")

    def _next_password(self, fresh):
        """Mật khẩu ngẫu nhiên: sinh mới khi chưa có, hoặc khi mật khẩu hiện tại đã dùng đủ
        `random_every` tài khoản. Chỉ đổi lúc bắt đầu một tài khoản mới (`fresh`), không đổi
        giữa chừng (chạy tiếp sau lỗi, hay gõ tên khác vào form đang mở vì tên bị trùng)."""
        if not self.random_every:
            return
        if self.password is None or (fresh and self._pw_created >= self.random_every):
            self.password = gen_password(self.password_length)
            self._pw_created = 0
            self.log.emit(f"🔑 Mật khẩu ngẫu nhiên mới, dùng cho {self.random_every} tài khoản "
                          "tiếp theo (ghi kèm tên trong file tài khoản đã tạo).")

    def _restart_roblox(self):
        """Tắt hẳn Roblox (kill) rồi mở lại, thử mở thêm một lần nếu lần đầu không lên."""
        core.close_roblox(self.log.emit, settle=0, graceful=False)
        core._sleep(1.0)
        if core.open_roblox_and_wait(self.log.emit):
            return True
        self.log.emit("Roblox chưa mở lại được: thử mở lần nữa...")
        core._sleep(3.0)
        return bool(core.open_roblox_and_wait(self.log.emit))

    def _on_step(self, i, n, step):
        if i > self.create_step:
            self._mark_created()
        self.step.emit(i, n, step_text(step))

    def run(self):
        core.CONTROL.reset()
        core._last_reopen = None  # bản Roblox mở lại gần nhất (v3 chuyển sang Roblox Player)
        result, last_row, last_step = "finished", -1, -1
        next_start = self.start_at
        replace = None  # tên vừa bị trùng, đang nằm trong ô Username của form đang mở
        cdp = self.flow is core.V4_FLOW
        if cdp:
            # Cổng debug WebView2 phải bật TRƯỚC khi Roblox khởi động -> bật env rồi mở lại Roblox
            # ngay đây (đầu run). Env giữ nguyên suốt run nên các lần local_logout_store mở lại Roblox
            # sau đó vẫn kèm cổng debug. Tắt env ở finally để trả máy về bình thường.
            self.log.emit("Bật cổng debug WebView2 (9222) và mở lại Roblox để lấy cookie qua CDP...")
            core.enable_webview_debug(9222)
            core.relaunch_with_debug(9222, self.log.emit)
        try:
            k = -1
            while k + 1 < len(self.accounts):
                k += 1
                name = self.accounts[k]
                row = self.offset + k
                start, next_start = next_start, 0
                replace_name, replace = replace, None
                core.CONTROL.check()
                # Chạy tiếp từ sau bước tạo tài khoản: tài khoản này đã được tạo và ghi lại rồi.
                self._name, self._created = name, start > self.create_step
                self._next_password(fresh=not start and not replace_name)
                self.password_set.emit(row, self.password)
                self.account_started.emit(row)
                self.log.emit(f"=== Tài khoản {row + 1}: {name}"
                              + (f"  (chạy tiếp từ bước {start + 1})" if start else ""))
                attempts = 0
                human_restarts = 0
                total_cookie_cost = 0
                while True:
                    info = {}
                    def report_cookie_charge(amount, api_called, row=row):
                        nonlocal total_cookie_cost
                        total_cookie_cost += amount
                        self.cookie_cost.emit(row, total_cookie_cost)
                        if api_called:
                            self.balance_refresh.emit()
                    try:
                        ok = core.run_steps(self.flow, timeout=self.timeout,
                                            mode="foreground", log=self.log.emit, username=name,
                                            password=self.password, on_step=self._on_step,
                                            start_at=start, info=info,
                                            replace_name=replace_name if start else None,
                                            on_cookie_charge=report_cookie_charge)
                    except core.StopRequested:
                        last_row, last_step = row, info.get("current_step", start)
                        self.account_finished.emit(row, "created" if self._created else "stopped")
                        raise
                    except Exception as e:  # lỗi bất ngờ: ghi log, coi như bước này lỗi
                        self.log.emit(f"Lỗi: {e}")
                        ok = False
                        info.setdefault("failed_step", info.get("current_step", start))
                    if ok:
                        # Kịch bản kết thúc ngay ở bước chờ tạo xong (v2): vẫn ghi là đã tạo.
                        self._mark_created()
                    if info.get("human_failed"):
                        # Check human HUMAN_ROUNDS lượt vẫn chưa qua: tắt hẳn Roblox, mở lại (về màn
                        # Create Account) rồi đăng ký lại từ bước đầu với CÙNG tên và mật khẩu. Env cổng
                        # debug v4 vẫn còn bật nên Roblox mở lại vẫn kèm cổng. Hết lượt thì vẫn tắt/mở
                        # lại để tài khoản kế tiếp bắt đầu từ màn sạch, còn tài khoản này tính là lỗi.
                        retry = human_restarts < core.HUMAN_RESTARTS
                        if retry:
                            human_restarts += 1
                            self.log.emit(f"⟲ Check human {core.HUMAN_ROUNDS} lần chưa qua: tắt hẳn "
                                          f"Roblox, mở lại và đăng ký lại {name} "
                                          f"(lần {human_restarts}/{core.HUMAN_RESTARTS})")
                        else:
                            self.log.emit(f"✖ Đã đăng ký lại {name} {core.HUMAN_RESTARTS} lần vẫn không "
                                          "qua check human: bỏ tài khoản này, tắt/mở lại Roblox.")
                        try:
                            self._restart_roblox()
                        except core.StopRequested:
                            last_row, last_step = row, 0
                            self.account_finished.emit(row, "stopped")
                            raise
                        if not retry:
                            break
                        start, replace_name, attempts = 0, None, 0
                        continue
                    if (self.cookie_step is not None
                            and info.get("failed_step") == self.cookie_step):
                        break  # API có thể đã tính phí: không tự gửi lại
                    if (ok or "name_taken" in info or attempts >= self.auto_retry
                            or "failed_step" not in info):
                        break
                    attempts += 1
                    start = info["failed_step"]
                    self.log.emit(f"↻ Thử lại bước {start + 1} (lần {attempts}/{self.auto_retry})")
                if "name_taken" in info:
                    # Tên đã tồn tại: ghi lại, rồi tên kế tiếp gõ đè vào form đang mở.
                    append_line(TAKEN_PATH, name)
                    self.account_finished.emit(row, "taken")
                    self.log.emit(f"Ghi '{name}' vào {os.path.basename(TAKEN_PATH)} (đã tồn tại).")
                    if self.make_name:
                        try:
                            extra = self.make_name()
                        except RuntimeError as e:
                            self.log.emit(f"Lỗi: {e}")
                        else:
                            self.accounts.append(extra)
                            self.account_added.emit(extra)
                    if k + 1 < len(self.accounts):
                        self.log.emit(f"→ Đổi sang tên kế tiếp: {self.accounts[k + 1]}")
                        next_start = info["failed_step"]
                        replace = name
                        continue
                    self.log.emit("Không còn tên nào để thử.")
                    result = "error"
                    break
                status = "ok" if ok else ("created" if self._created else "fail")
                self.account_finished.emit(row, status)
                if not ok:
                    last_row, last_step = row, info.get("failed_step", -1)
                    if self.stop_on_error:
                        self.log.emit("Dừng vì tài khoản này bị lỗi.")
                        result = "error"
                        break
                if k < len(self.accounts) - 1 and self.delay:
                    core._sleep(self.delay)
        except core.StopRequested:
            result = "stopped"
        finally:
            if cdp:
                core.disable_webview_debug()
                self.log.emit("Đã tắt cổng debug WebView2 (trả máy về bình thường).")
        self.done.emit(result, last_row, last_step)


# ---------------------------------------------------------------- tiện ích giao diện
def card(title=None, icon=None):
    frame = QFrame()
    frame.setObjectName("card")
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(18, 16, 18, 18)
    lay.setSpacing(12)
    if title:
        row = QHBoxLayout()
        row.setSpacing(8)
        if icon:
            ic = QLabel()
            ic.setPixmap(qta.icon(icon, color=C["accent"]).pixmap(16, 16))
            row.addWidget(ic)
        lab = QLabel(title)
        lab.setObjectName("cardTitle")
        row.addWidget(lab)
        row.addStretch()
        lay.addLayout(row)
    return frame, lay


def field_label(text):
    lab = QLabel(text)
    lab.setObjectName("fieldLabel")
    return lab


def spin(lo, hi, value, suffix=""):
    s = QSpinBox()
    s.setRange(lo, hi)
    s.setValue(value)
    if suffix:
        s.setSuffix(suffix)
    s.setButtonSymbols(QSpinBox.NoButtons)
    # Chỉ gõ được số; số ngoài khoảng [lo, hi] hoặc ô để trống thì tự đưa về số gần nhất.
    s.setCorrectionMode(QSpinBox.CorrectToNearestValue)
    s.setToolTip(f"Nhập số từ {lo} đến {hi}")
    return s


def with_unit(widget, unit):
    """Ô nhập số kèm đơn vị (giây, lần...) đứng bên ngoài, bên phải ô."""
    box = QWidget()
    row = QHBoxLayout(box)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(8)
    row.addWidget(widget, 1)
    lab = QLabel(unit)
    lab.setObjectName("hint")
    row.addWidget(lab)
    return box


STYLE = f"""
* {{ font-family: 'Segoe UI Variable Text', 'Segoe UI'; font-size: 10pt; color: {C['text']}; }}
QMainWindow, #root {{ background: {C['bg']}; }}
#card {{ background: {C['card']}; border: 1px solid {C['border']}; border-radius: 14px; }}
#cardTitle {{ font-size: 10.5pt; font-weight: 600; }}
#fieldLabel {{ color: {C['muted']}; font-size: 9pt; }}
#title {{ font-size: 17pt; font-weight: 700; }}
#subtitle {{ color: {C['muted']}; }}
#hint {{ color: {C['muted']}; font-size: 9pt; }}
#preview {{ color: {C['accent2']}; font-size: 9pt; }}
#bigNumber {{ font-size: 15pt; font-weight: 700; }}
QLineEdit, QSpinBox {{
    background: {C['field']}; border: 1px solid {C['border']}; border-radius: 9px;
    padding: 6px 10px; min-height: 22px; selection-background-color: {C['accent']};
}}
QScrollArea {{ background: transparent; }}
#resumeBox {{ background: #221d12; border: 1px solid #5a4723; border-radius: 10px; }}
#resumeBox QLabel {{ background: transparent; }}
QComboBox {{
    background: {C['field']}; border: 1px solid {C['border']}; border-radius: 9px; padding: 6px 10px;
}}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{
    background: {C['field']}; border: 1px solid {C['border']}; selection-background-color: {C['hover']};
    outline: none; padding: 4px;
}}
QHeaderView, QTableCornerButton::section {{ background: {C['card']}; border: none; }}
QLineEdit:focus, QSpinBox:focus {{ border: 1px solid {C['accent']}; }}
QLineEdit:disabled, QSpinBox:disabled {{ color: {C['muted']}; }}
QPushButton {{
    background: {C['field']}; border: 1px solid {C['border']}; border-radius: 9px; padding: 8px 14px;
}}
QPushButton:hover {{ background: {C['hover']}; }}
QPushButton:disabled {{ color: #59607a; background: #181b24; }}
QPushButton#seg {{ border-radius: 8px; padding: 7px 12px; background: transparent; border: none;
                   color: {C['muted']}; }}
QPushButton#seg:checked {{ background: {C['hover']}; color: {C['text']}; font-weight: 600; }}
#segBox {{ background: {C['field']}; border: 1px solid {C['border']}; border-radius: 10px; }}
QPushButton#start {{ background: {C['accent']}; border: none; color: #0e1016; font-weight: 700; }}
QPushButton#start:hover {{ background: {C['accent2']}; }}
QPushButton#start:disabled {{ background: #2b3150; color: #6c7396; }}
QPushButton#pause {{ color: {C['amber']}; font-weight: 600; }}
QPushButton#stop {{ color: {C['red']}; font-weight: 600; }}
QPushButton#flat {{ background: transparent; border: none; padding: 4px; }}
QPushButton#flat:hover {{ background: {C['hover']}; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 5px; border: 1px solid {C['border']};
                        background: {C['field']}; }}
QCheckBox::indicator:checked {{ background: {C['accent']}; border: 1px solid {C['accent']}; }}
QProgressBar {{ background: {C['field']}; border: none; border-radius: 4px; height: 8px; }}
QProgressBar::chunk {{ background: {C['accent']}; border-radius: 4px; }}
QProgressBar#stepBar::chunk {{ background: {C['green']}; }}
QPlainTextEdit {{
    background: #0b0d12; border: 1px solid {C['border']}; border-radius: 10px; padding: 8px;
    font-family: 'Cascadia Mono', Consolas; font-size: 9.5pt;
}}
QTableWidget {{ background: transparent; border: none; gridline-color: transparent; }}
QTableWidget::item {{ padding: 4px; border-bottom: 1px solid {C['border']}; }}
QTableWidget::item:selected {{ background: {C['hover']}; }}
QHeaderView::section {{ background: transparent; color: {C['muted']}; border: none;
                        border-bottom: 1px solid {C['border']}; padding: 6px 4px; font-size: 9pt; }}
QSplitter::handle {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {C['border']}; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QToolTip {{ background: {C['field']}; color: {C['text']}; border: 1px solid {C['border']}; }}
"""


# ---------------------------------------------------------------- cửa sổ chính
class MainWindow(QMainWindow):
    balance_updated = Signal(str, str)  # API key snapshot, display text
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Roblox Auto Creator")
        self.setWindowIcon(qta.icon("fa6s.robot", color=C["accent"]))
        self.resize(1200, 830)
        self.setMinimumSize(980, 640)
        self._code_mtime = self._code_time()  # để biết code bị sửa sau khi app đã mở
        self.worker = None
        self.balance_updated.connect(self._on_balance_updated)
        self.accounts = []
        self.row_passwords = {}  # dòng -> mật khẩu đã dùng (để chạy tiếp giữ đúng mật khẩu)
        self.table_names = []
        self.table_status = {}
        self.table_cost = {}
        self.page_size = 50
        self.started_at = None

        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(22, 18, 22, 20)
        outer.setSpacing(16)
        outer.addLayout(self._build_header())

        body = QHBoxLayout()
        body.setSpacing(16)
        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 6, 0)
        left.setSpacing(14)
        left.addWidget(self._build_accounts_card())
        left.addWidget(self._build_options_card())
        left.addStretch()
        left_w = QWidget()
        left_w.setObjectName("root")
        left_w.setLayout(left)
        scroll = QScrollArea()
        scroll.setWidget(left_w)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        left_col = QVBoxLayout()
        left_col.setSpacing(14)
        left_col.addWidget(scroll, 1)
        left_col.addWidget(self._build_controls_card())
        left_box = QWidget()
        left_box.setLayout(left_col)
        left_box.setFixedWidth(390)
        body.addWidget(left_box)
        body.addLayout(self._build_right_side(), 1)
        outer.addLayout(body, 1)

        self.clock = QTimer(self)
        self.clock.setInterval(1000)
        self.clock.timeout.connect(self._tick)
        self.hotkeys = HotkeyThread()
        self.hotkeys.pressed.connect(self.on_hotkey)
        self.hotkeys.failed.connect(lambda k: self.log(f"Không đăng ký được phím tắt {k} "
                                                       "(có app khác đang dùng)."))
        self.hotkeys.start()

        self._refresh_preview()
        self._set_state("idle")
        self.log("Sẵn sàng. F1 bắt đầu · F2 tạm dừng/tiếp tục · F3 dừng.")
        self._refresh_balance()
        core.ROBLOX_VARIANT = "player" if self.script_v2.isChecked() else "store"
        if not core.find_roblox_window():
            self.log("Chưa thấy cửa sổ Roblox: khi bấm Bắt đầu sẽ tự mở Roblox.")

    # ------------------------------------------------------------ dựng giao diện
    def _build_header(self):
        row = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(qta.icon("fa6s.robot", color=C["accent"]).pixmap(34, 34))
        row.addWidget(logo)
        col = QVBoxLayout()
        col.setSpacing(0)
        t = QLabel("Roblox Auto Creator")
        t.setObjectName("title")
        s = QLabel("Tạo tài khoản và đăng xuất tự động bằng cách đọc chữ trên màn hình")
        s.setObjectName("subtitle")
        col.addWidget(t)
        col.addWidget(s)
        row.addLayout(col)
        row.addStretch()
        self.elapsed = QLabel("")
        self.elapsed.setObjectName("hint")
        row.addWidget(self.elapsed)
        row.addSpacing(10)
        self.pill = QLabel()
        self.pill.setAlignment(Qt.AlignCenter)
        self.pill.setMinimumWidth(130)
        row.addWidget(self.pill)
        return row

    def _build_accounts_card(self):
        frame, lay = card("Tài khoản", "fa6s.user-plus")

        seg_box = QFrame()
        seg_box.setObjectName("segBox")
        seg = QHBoxLayout(seg_box)
        seg.setContentsMargins(3, 3, 3, 3)
        seg.setSpacing(3)
        self.mode_group = QButtonGroup(self)
        for i, (text, icon) in enumerate((("Tăng dần", "fa6s.arrow-up-1-9"),
                                          ("Từ file", "fa6s.file-lines"))):
            b = QPushButton(qta.icon(icon, color=C["muted"], color_on=C["text"]), f" {text}")
            b.setObjectName("seg")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            self.mode_group.addButton(b, i)
            seg.addWidget(b)
        self.mode_group.button(0).setChecked(True)
        lay.addWidget(seg_box)

        self.mode_stack = QStackedWidget()
        # --- tăng dần
        inc = QWidget()
        g = QGridLayout(inc)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(4)
        # Đã lưu (kể cả để trống: tên ngẫu nhiên không cần tiền tố) thì dùng đúng giá trị đó;
        # chưa lưu lần nào mới dùng tiền tố mặc định.
        self._saved_prefix = (bonevn_config.get("NamePrefix").strip()
                              if bonevn_config.has("NamePrefix") else "moichoigamema")
        self.prefix = QLineEdit(self._saved_prefix)
        self.prefix.setPlaceholderText("Tiền tố, vd moichoigamema")
        self.start_no = spin(0, 9_999_999, suggest_start(self._saved_prefix))
        self.count = spin(1, 10_000, 1000)
        self.digits = spin(1, 10, 4)
        suggest = QPushButton(qta.icon("fa6s.wand-magic-sparkles", color=C["accent2"]), "")
        suggest.setObjectName("flat")
        suggest.setToolTip("Lấy số tiếp theo sau số lớn nhất đã dùng (names_used.txt)")
        suggest.clicked.connect(lambda: self.start_no.setValue(suggest_start(self.prefix.text())))
        self._suggest = suggest
        self._start_label = field_label("Bắt đầu từ")
        self._digits_label = field_label("Số chữ số")
        g.addWidget(field_label("Tiền tố"), 0, 0, 1, 3)
        g.addWidget(self.prefix, 1, 0, 1, 3)
        g.addWidget(self._start_label, 2, 0)
        g.addWidget(field_label("Số lượng"), 2, 1)
        g.addWidget(self._digits_label, 2, 2)
        start_row = QHBoxLayout()
        start_row.setSpacing(2)
        start_row.addWidget(self.start_no)
        start_row.addWidget(suggest)
        g.addLayout(start_row, 3, 0)
        g.addWidget(self.count, 3, 1)
        g.addWidget(self.digits, 3, 2)
        self.random_name = QCheckBox("Tên ngẫu nhiên")
        self.random_name.setToolTip(
            "Tên = tiền tố + một số ký tự ngẫu nhiên (chữ thường, số), vd lolotica7k2q. "
            "Bỏ trống tiền tố để cả tên đều ngẫu nhiên. Không trùng tên đã dùng/đã tồn tại.")
        self.random_name.setChecked(bonevn_config.get("RandomName") == "1")
        g.setRowMinimumHeight(4, 6)
        g.addWidget(self.random_name, 5, 0, 1, 3)
        self.name_min = spin(1, NAME_MAX, int(bonevn_config.get("NameMin") or 6))
        self.name_max = spin(1, NAME_MAX, int(bonevn_config.get("NameMax") or 10))
        tip = ("Số ký tự ngẫu nhiên của mỗi tên (không tính tiền tố), chọn ngẫu nhiên trong "
               f"khoảng này. Cả tên (tiền tố + phần ngẫu nhiên) phải dài {NAME_MIN}-{NAME_MAX} ký tự.")
        len_row = QHBoxLayout()
        len_row.setSpacing(8)
        self._name_opts = [field_label("Độ dài"), self.name_min, field_label("đến"),
                           self.name_max, field_label("ký tự")]
        for w in self._name_opts:
            w.setToolTip(tip)
            if isinstance(w, QSpinBox):
                w.setFixedWidth(70)
            len_row.addWidget(w)
        len_row.addStretch()
        g.addLayout(len_row, 6, 0, 1, 3)
        self.mode_stack.addWidget(inc)
        # --- từ file
        filew = QWidget()
        fl = QVBoxLayout(filew)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(6)
        fl.addWidget(field_label("File danh sách (mỗi dòng một tên)"))
        frow = QHBoxLayout()
        self.file_path = QLineEdit(core.DEFAULT_NAMES)
        self.file_path.setReadOnly(True)
        browse = QPushButton(qta.icon("fa6s.folder-open", color=C["text"]), "")
        browse.setToolTip("Chọn file")
        browse.clicked.connect(self._browse)
        frow.addWidget(self.file_path)
        frow.addWidget(browse)
        fl.addLayout(frow)
        self.skip_used = QCheckBox("Bỏ qua tên đã dùng")
        self.skip_used.setToolTip("Bỏ qua tên có trong names_used.txt (đã dùng) và "
                                  "names_taken.txt (đã tồn tại)")
        self.skip_used.setChecked(True)
        fl.addWidget(self.skip_used)
        self.mode_stack.addWidget(filew)
        lay.addWidget(self.mode_stack)

        self.preview = QLabel()
        self.preview.setObjectName("preview")
        self.preview.setWordWrap(True)
        lay.addWidget(self.preview)

        lay.addSpacing(4)
        pw_title = QHBoxLayout()
        pw_title.setSpacing(8)
        ic = QLabel()
        ic.setPixmap(qta.icon("fa6s.key", color=C["accent"]).pixmap(14, 14))
        pw_title.addWidget(ic)
        pw_label = field_label("Mật khẩu mặc định")
        pw_label.setToolTip("Dùng chung cho mọi tài khoản, trừ khi tích Mật khẩu ngẫu nhiên")
        pw_title.addWidget(pw_label)
        pw_title.addStretch()
        lay.addLayout(pw_title)
        self.password = QLineEdit(core.PASSWORD)
        self.password.setEchoMode(QLineEdit.Password)
        self._eye = QAction(qta.icon("fa6s.eye", color=C["muted"]), "Hiện/ẩn", self.password)
        self._eye.triggered.connect(self._toggle_password)
        self.password.addAction(self._eye, QLineEdit.TrailingPosition)
        lay.addWidget(self.password)
        self.random_pw = QCheckBox("Mật khẩu ngẫu nhiên")
        self.random_pw.setToolTip("Mật khẩu gồm chữ thường, chữ hoa, số. Mật khẩu của từng tài "
                                  "khoản được ghi kèm tên trong file tài khoản đã tạo.")
        self.random_pw.setChecked(bonevn_config.get("RandomPassword") == "1")
        self.pw_every = spin(1, 10_000, int(bonevn_config.get("PasswordEvery") or 1))
        self.pw_every.setToolTip("Tạo xong bấy nhiêu tài khoản thì đổi sang mật khẩu mới "
                                 "(1 = mỗi tài khoản một mật khẩu)")
        self.pw_len = spin(PASSWORD_MIN, PASSWORD_MAX,
                           int(bonevn_config.get("PasswordLength") or PASSWORD_LENGTH))
        self.pw_len.setToolTip(f"Số ký tự của mật khẩu ngẫu nhiên ({PASSWORD_MIN}-{PASSWORD_MAX}; "
                               "Roblox cần ít nhất 8)")
        # Các dòng ngắn xếp thẳng cột: cột bên trái rộng cố định, một dòng dài sẽ đẩy cả khung
        # bị cắt mép.
        lay.addWidget(self.random_pw)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(6)
        self._pw_opts = []
        for r, (text, box, unit) in enumerate((("Đổi sau mỗi", self.pw_every, "tài khoản"),
                                               ("Độ dài", self.pw_len, "ký tự"))):
            box.setFixedWidth(80)
            lab, un = field_label(text), field_label(unit)
            grid.addWidget(lab, r, 0)
            grid.addWidget(box, r, 1)
            grid.addWidget(un, r, 2)
            self._pw_opts += [lab, box, un]
        grid.setColumnStretch(3, 1)
        lay.addLayout(grid)
        self.pw_len.valueChanged.connect(lambda v: bonevn_config.set("PasswordLength", str(v)))
        self.random_pw.toggled.connect(self._on_random_pw)
        self.pw_every.valueChanged.connect(
            lambda v: bonevn_config.set("PasswordEvery", str(v)))
        lay.addWidget(field_label("BoneVN API key"))
        self.bonevn_key = QLineEdit(bonevn_config.get_api_key())
        self.bonevn_key.setEchoMode(QLineEdit.Password)
        self.bonevn_key.editingFinished.connect(self._save_bonevn_key)
        lay.addWidget(self.bonevn_key)
        balance_row = QHBoxLayout()
        self.balance_label = QLabel("Số dư BoneVN: —")
        self.balance_label.setObjectName("hint")
        balance_row.addWidget(self.balance_label, 1)
        refresh_balance = QPushButton("↻ Cập nhật")
        refresh_balance.setObjectName("flat")
        refresh_balance.clicked.connect(self._save_bonevn_key)
        balance_row.addWidget(refresh_balance)
        lay.addLayout(balance_row)

        self.mode_group.idClicked.connect(self._on_mode)
        self.prefix.textChanged.connect(lambda *_: self._refresh_preview())
        self.prefix.editingFinished.connect(self._save_prefix)
        for w in (self.start_no, self.count, self.digits):
            w.valueChanged.connect(lambda *_: self._refresh_preview())
        self.skip_used.toggled.connect(lambda *_: self._refresh_preview())
        self.random_name.toggled.connect(self._on_random_name)
        self.name_min.valueChanged.connect(lambda v: self._on_name_len("NameMin", v))
        self.name_max.valueChanged.connect(lambda v: self._on_name_len("NameMax", v))
        self.inputs = [seg_box, self.mode_stack, self.password, self.bonevn_key,
                       self.random_pw, self.pw_every, self.pw_len]
        self._on_random_pw(self.random_pw.isChecked(), save=False)
        self._on_random_name(self.random_name.isChecked(), save=False)
        return frame

    def _on_random_name(self, on, save=True):
        if save:
            bonevn_config.set("RandomName", "1" if on else "0")
            self._refresh_preview()
        self.prefix.setPlaceholderText("Tiền tố (để trống: cả tên ngẫu nhiên)" if on
                                       else "Tiền tố, vd moichoigamema")
        for w in (self._start_label, self.start_no, self._suggest,
                  self._digits_label, self.digits):
            w.setEnabled(not on)
        for w in self._name_opts:
            w.setVisible(on)

    def _on_name_len(self, key, value):
        """Lưu độ dài tên ngẫu nhiên; giữ tối thiểu <= tối đa."""
        bonevn_config.set(key, str(value))
        if key == "NameMin" and value > self.name_max.value():
            self.name_max.setValue(value)
        elif key == "NameMax" and value < self.name_min.value():
            self.name_min.setValue(value)
        self._refresh_preview()

    def _on_random_pw(self, on, save=True):
        if save:
            bonevn_config.set("RandomPassword", "1" if on else "0")
        self.password.setEnabled(not on)
        self.password.setPlaceholderText("Đang dùng mật khẩu ngẫu nhiên" if on else "")
        for w in self._pw_opts:
            w.setEnabled(on)

    def _build_options_card(self):
        frame, lay = card("Tùy chọn", "fa6s.sliders")
        g = QGridLayout()
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(4)
        self.timeout = spin(1, 1000, 1000)
        self.delay = spin(1, 600, 3)
        self.auto_retry = spin(1, 5, 1)
        self.auto_retry.setToolTip("Bước nào lỗi thì tự chạy lại bước đó bấy nhiêu lần trước khi báo lỗi")
        g.addWidget(field_label("Chờ mỗi bước tối đa"), 0, 0)
        g.addWidget(field_label("Nghỉ giữa 2 tài khoản"), 0, 1)
        g.addWidget(with_unit(self.timeout, "giây"), 1, 0)
        g.addWidget(with_unit(self.delay, "giây"), 1, 1)
        g.addWidget(field_label("Tự thử lại bước lỗi"), 2, 0)
        g.addWidget(with_unit(self.auto_retry, "lần"), 3, 0)
        lay.addLayout(g)
        self.stop_on_error = QCheckBox("Dừng khi một tài khoản bị lỗi")
        self.stop_on_error.setChecked(True)
        self.keep_front = QCheckBox("Giữ Roblox ở trước khi chạy")
        self.keep_front.setChecked(core.STAY_IN_FRONT)
        self.script_v2 = QCheckBox("Kịch bản v2 (Roblox Player)")
        self.script_v2.setToolTip("Dùng Roblox Player cài từ web, không dùng bản Microsoft Store. "
                                  "Tạo tài khoản rồi đăng xuất ngay trong app; không lấy cookie "
                                  "nên không cần BoneVN API key.")
        self.script_v3 = QCheckBox("Kịch bản v3 (Microsoft Store, không lấy cookie)")
        self.script_v3.setToolTip("Chạy trên bản Microsoft Store. Tạo xong thì tắt popup, đăng xuất "
                                  "mọi phiên khác trong Settings → Security, rồi đăng xuất ngay trong "
                                  "app (More → Log Out) về màn Create Account, không tắt game. Không "
                                  "lấy cookie (muốn lấy cookie thì dùng v4).")
        self.script_v4 = QCheckBox("Kịch bản v4 (Store, lấy cookie qua CDP)")
        self.script_v4.setToolTip("Như v3 nhưng lấy cookie SỐNG từ bộ nhớ WebView2 qua cổng debug "
                                  "(CDP). App tự bật cổng debug và mở lại Roblox lúc bắt đầu chạy, "
                                  "tắt lúc dừng. Lấy được cookie TRƯỚC 'Log Out of All Other "
                                  "Sessions' (lúc còn giá trị), chỉ cần vào Security MỘT lần. Cổng "
                                  "debug chỉ mở suông lúc signup (không nối CDP) nên không rớt check "
                                  "human. Ghi vào accounts_cookies_v3.txt.")
        self._script_boxes = [self.script_v2, self.script_v3, self.script_v4]
        # Mỗi lúc chỉ một kịch bản: nếu cấu hình cũ bật nhiều thì ưu tiên theo thứ tự v2 > v3 > v4.
        self.script_v2.setChecked(bonevn_config.get("ScriptV2") == "1")
        # Mặc định bật v3 nếu người dùng chưa từng chọn kịch bản nào.
        v3_default = bonevn_config.get("ScriptV3") == "1" or not bonevn_config.has("ScriptV3")
        self.script_v3.setChecked(v3_default and not self.script_v2.isChecked())
        # "ScriptV3Cdp": khoá cũ của v4 (lúc còn tên v3-CDP).
        v4_on = (bonevn_config.get("ScriptV4") == "1" if bonevn_config.has("ScriptV4")
                 else bonevn_config.get("ScriptV3Cdp") == "1")
        self.script_v4.setChecked(v4_on and not self.script_v2.isChecked()
                                  and not self.script_v3.isChecked())
        for b in self._script_boxes:
            b.toggled.connect(lambda on, box=b: self._on_script_toggled(box, on))
        lay.addWidget(self.stop_on_error)
        lay.addWidget(self.keep_front)
        lay.addWidget(self.script_v2)
        lay.addWidget(self.script_v3)
        lay.addWidget(self.script_v4)
        self.inputs += [self.timeout, self.delay, self.auto_retry, self.stop_on_error,
                        self.keep_front, self.script_v2, self.script_v3, self.script_v4]
        return frame

    def _current_flow(self):
        if self.script_v2.isChecked():
            return core.V2_FLOW
        if self.script_v4.isChecked():
            return core.V4_FLOW
        if self.script_v3.isChecked():
            return core.V3_FLOW
        return core.DEFAULT_FLOW

    def _on_script_toggled(self, box, on):
        """Tích một kịch bản thì bỏ tích các kịch bản kia (mỗi lúc chỉ chạy một flow)."""
        if on:
            for other in self._script_boxes:
                if other is not box and other.isChecked():
                    other.blockSignals(True)
                    other.setChecked(False)
                    other.blockSignals(False)
        bonevn_config.set("ScriptV2", "1" if self.script_v2.isChecked() else "0")
        bonevn_config.set("ScriptV3", "1" if self.script_v3.isChecked() else "0")
        bonevn_config.set("ScriptV4", "1" if self.script_v4.isChecked() else "0")
        flow = self._current_flow()
        core.ROBLOX_VARIANT = "player" if flow is core.V2_FLOW else "store"
        self._hide_resume()  # số bước của các kịch bản khác nhau: bỏ điểm chạy tiếp cũ
        if flow is core.V2_FLOW:
            self.log("Đã chọn kịch bản v2 (Roblox Player).")
        elif flow is core.V4_FLOW:
            self.log("Đã chọn kịch bản v4 (Store, lấy cookie qua CDP — trước log-out-all).")
        elif flow is core.V3_FLOW:
            self.log("Đã chọn kịch bản v3 (Microsoft Store, không lấy cookie).")
        else:
            self.log("Đã chọn kịch bản gốc (Roblox Microsoft Store).")

    def _build_controls_card(self):
        frame, lay = card()
        row = QHBoxLayout()
        row.setSpacing(8)
        self.btn_start = QPushButton(qta.icon("fa6s.play", color="#0e1016"), "  Bắt đầu")
        self.btn_start.setObjectName("start")
        self.btn_pause = QPushButton(qta.icon("fa6s.pause", color=C["amber"]), "  Tạm dừng")
        self.btn_pause.setObjectName("pause")
        self.btn_stop = QPushButton(qta.icon("fa6s.stop", color=C["red"]), "  Dừng")
        self.btn_stop.setObjectName("stop")
        for b, key in ((self.btn_start, "F1"), (self.btn_pause, "F2"), (self.btn_stop, "F3")):
            b.setMinimumHeight(42)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(f"Phím tắt: {key}")
            row.addWidget(b, 3 if b is self.btn_start else 2)
        self.btn_start.clicked.connect(self.start_or_resume)
        self.btn_pause.clicked.connect(self.toggle_pause)
        self.btn_stop.clicked.connect(self.stop)
        lay.addLayout(row)
        keys = QLabel("F1  Bắt đầu   ·   F2  Tạm dừng / Tiếp tục   ·   F3  Dừng")
        keys.setObjectName("hint")
        keys.setAlignment(Qt.AlignCenter)
        lay.addWidget(keys)
        return frame

    def _build_right_side(self):
        col = QVBoxLayout()
        col.setSpacing(14)

        # --- tiến độ
        frame, lay = card("Tiến độ", "fa6s.chart-simple")
        top = QHBoxLayout()
        self.acc_label = QLabel("0 / 0")
        self.acc_label.setObjectName("bigNumber")
        self.cur_name = QLabel("—")
        self.cur_name.setObjectName("subtitle")
        top.addWidget(self.acc_label)
        top.addSpacing(10)
        top.addWidget(self.cur_name)
        top.addStretch()
        self.stats = QLabel()
        self.stats.setObjectName("hint")
        top.addWidget(self.stats)
        lay.addLayout(top)
        self.acc_bar = QProgressBar()
        self.acc_bar.setTextVisible(False)
        self.acc_bar.setFixedHeight(8)
        lay.addWidget(self.acc_bar)
        step_row = QHBoxLayout()
        self.step_label = QLabel("Chưa chạy")
        self.step_label.setObjectName("hint")
        step_row.addWidget(self.step_label)
        step_row.addStretch()
        self.step_count = QLabel("")
        self.step_count.setObjectName("hint")
        step_row.addWidget(self.step_count)
        lay.addLayout(step_row)
        self.step_bar = QProgressBar()
        self.step_bar.setObjectName("stepBar")
        self.step_bar.setTextVisible(False)
        self.step_bar.setFixedHeight(6)
        lay.addWidget(self.step_bar)
        lay.addWidget(self._build_resume_box())
        col.addWidget(frame)

        split = QSplitter(Qt.Vertical)
        split.setChildrenCollapsible(False)

        # --- bảng kết quả
        frame, lay = card("Danh sách tài khoản", "fa6s.list-check")
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["#", "Tài khoản", "Trạng thái", "Phí API"])
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setFocusPolicy(Qt.NoFocus)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.Stretch)
        h.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        h.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        lay.addWidget(self.table)
        page_row = QHBoxLayout()
        self.page_range = QLabel("0–0 / 0")
        self.page_range.setObjectName("hint")
        page_row.addWidget(self.page_range)
        page_row.addStretch()
        self.page_prev = QPushButton("‹ Trước")
        self.page_prev.setObjectName("flat")
        self.page_next = QPushButton("Sau ›")
        self.page_next.setObjectName("flat")
        self.page_select = QSpinBox()
        self.page_select.setRange(1, 1)
        self.page_select.setFixedWidth(70)
        self.page_total = QLabel("/ 1")
        self.page_total.setObjectName("hint")
        self.page_prev.clicked.connect(lambda: self.page_select.setValue(self.page_select.value() - 1))
        self.page_next.clicked.connect(lambda: self.page_select.setValue(self.page_select.value() + 1))
        self.page_select.valueChanged.connect(self._render_page)
        for widget in (self.page_prev, QLabel("Trang"), self.page_select,
                       self.page_total, self.page_next):
            page_row.addWidget(widget)
        lay.addLayout(page_row)
        # nút mở file các tài khoản đã tạo (tên:mật khẩu), đặt trên hàng tiêu đề của thẻ
        open_btn = QPushButton(qta.icon("fa6s.file-lines", color=C["muted"]),
                               " Tài khoản đã tạo")
        open_btn.setObjectName("flat")
        open_btn.setToolTip(f"Mở {os.path.basename(CREATED_PATH)}, hoặc "
                            f"{os.path.basename(CREATED_PATH_V2)} / "
                            f"{os.path.basename(CREATED_PATH_V3)} khi tích Kịch bản v2 / v3, v4 "
                            "(mỗi dòng: tên:mật khẩu)")
        open_btn.clicked.connect(self._open_created)
        tools = QHBoxLayout()
        tools.addStretch()
        tools.addWidget(open_btn)
        lay.itemAt(0).layout().addLayout(tools)
        split.addWidget(frame)

        # --- log
        frame, lay = card("Log", "fa6s.terminal")
        tools = QHBoxLayout()
        tools.addStretch()
        copy_btn = QPushButton(qta.icon("fa6s.copy", color=C["muted"]), "")
        copy_btn.setObjectName("flat")
        copy_btn.setToolTip("Chép log")
        copy_btn.clicked.connect(lambda: QApplication.clipboard().setText(self.log_view.toPlainText()))
        clear_btn = QPushButton(qta.icon("fa6s.trash-can", color=C["muted"]), "")
        clear_btn.setObjectName("flat")
        clear_btn.setToolTip("Xoá log")
        clear_btn.clicked.connect(lambda: self.log_view.clear())
        tools.addWidget(copy_btn)
        tools.addWidget(clear_btn)
        # đặt nút công cụ lên hàng tiêu đề của thẻ
        lay.itemAt(0).layout().addLayout(tools)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(5000)
        lay.addWidget(self.log_view)
        split.addWidget(frame)
        split.setSizes([260, 340])
        col.addWidget(split, 1)
        return col

    def _build_resume_box(self):
        """Khung hiện khi bị lỗi/dừng giữa chừng: chọn bước để chạy tiếp tài khoản đang dở."""
        self.resume_box = QFrame()
        self.resume_box.setObjectName("resumeBox")
        lay = QVBoxLayout(self.resume_box)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        top = QHBoxLayout()
        ic = QLabel()
        ic.setPixmap(qta.icon("fa6s.triangle-exclamation", color=C["amber"]).pixmap(16, 16))
        top.addWidget(ic)
        self.resume_msg = QLabel()
        self.resume_msg.setWordWrap(True)
        top.addWidget(self.resume_msg, 1)
        close = QPushButton(qta.icon("fa6s.xmark", color=C["muted"]), "")
        close.setObjectName("flat")
        close.setToolTip("Bỏ qua, không chạy tiếp")
        close.clicked.connect(self._hide_resume)
        top.addWidget(close)
        lay.addLayout(top)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(field_label("Chạy tiếp từ bước"))
        self.resume_step = QComboBox()
        self.resume_step.setMaxVisibleItems(15)
        row.addWidget(self.resume_step, 1)
        back = QPushButton(qta.icon("fa6s.backward-step", color=C["text"]), " Lùi 1 bước")
        back.clicked.connect(lambda: self.resume_step.setCurrentIndex(
            max(self.resume_step.currentIndex() - 1, 0)))
        row.addWidget(back)
        go = QPushButton(qta.icon("fa6s.rotate-right", color="#0e1016"), " Chạy tiếp (F1)")
        go.setObjectName("start")
        go.setCursor(Qt.PointingHandCursor)
        go.clicked.connect(self.resume_run)
        row.addWidget(go)
        lay.addLayout(row)
        self.resume = None
        self.resume_box.hide()
        return self.resume_box

    def _show_resume(self, row, step):
        flow = self._current_flow()
        if step >= len(flow):
            return
        self.resume = (row, step)
        self.resume_step.clear()
        for i, s in enumerate(flow):
            self.resume_step.addItem(f"{i + 1}.  {step_text(s)}")
        self.resume_step.setCurrentIndex(step)
        self.resume_msg.setText(
            f"<b>{html.escape(self.accounts[row])}</b> dừng ở bước <b>{step + 1}</b>: "
            f"{html.escape(step_text(flow[step]))}. Chọn bước rồi bấm Chạy tiếp "
            "(tài khoản này chạy tiếp từ bước đó, rồi tới các tài khoản sau).")
        self.resume_box.show()

    def _hide_resume(self):
        self.resume = None
        self.resume_box.hide()

    def resume_run(self):
        if self.state != "idle" or not self.resume:
            return
        row, _ = self.resume
        self._warn_if_code_changed()
        self._start_worker(self.accounts[row:], offset=row,
                           start_at=self.resume_step.currentIndex())

    # ------------------------------------------------------------ tài khoản
    def _on_mode(self, idx):
        self.mode_stack.setCurrentIndex(idx)
        self._refresh_preview(True)

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Chọn file tài khoản", APP_DIR,
                                              "Text (*.txt);;Tất cả (*.*)")
        if path:
            self.file_path.setText(path)
            self._refresh_preview()

    def _load_accounts(self):
        if self.mode_group.checkedId() == 0:
            prefix = self.prefix.text().strip()
            if self._random_name_error():
                return [], 0
            if self.random_name.isChecked():
                return gen_random_names(prefix, self.count.value(), self.name_min.value(),
                                        self.name_max.value()), 0
            return gen_names(prefix, self.start_no.value(), self.count.value(),
                             self.digits.value()), 0
        path = self.file_path.text()
        if not os.path.exists(path):
            return [], 0
        with open(path, encoding="utf-8") as f:
            names = [l.strip() for l in f if l.strip()]
        names = list(dict.fromkeys(names))  # bỏ trùng, giữ thứ tự
        skipped = 0
        if self.skip_used.isChecked():
            used = used_names()
            kept = [n for n in names if n.lower() not in used]
            skipped, names = len(names) - len(kept), kept
        return names, skipped

    def _random_name_error(self):
        """Lỗi cấu hình tên ở chế độ Tăng dần (None nếu hợp lệ)."""
        prefix = self.prefix.text().strip()
        if not self.random_name.isChecked():
            return None if prefix else "Nhập tiền tố."
        if not re.fullmatch(r"[A-Za-z0-9_]*", prefix):
            return "Tiền tố chỉ được gồm chữ, số và dấu _."
        shortest = len(prefix) + self.name_min.value()
        longest = len(prefix) + self.name_max.value()
        if shortest < NAME_MIN or longest > NAME_MAX:
            return (f"Tên dài {shortest}-{longest} ký tự: Roblox cần {NAME_MIN}-{NAME_MAX} ký tự "
                    "(tiền tố + phần ngẫu nhiên).")
        return None

    def _refresh_preview(self, fill_table=True):
        names, skipped = self._load_accounts()
        random_mode = self.mode_group.checkedId() == 0 and self.random_name.isChecked()
        if not names:
            self.preview.setText("Chưa có tài khoản nào." if self.mode_group.checkedId() == 1
                                 else self._random_name_error() or "Không sinh được tên nào.")
        elif random_mode:
            short = (f"  ·  chỉ sinh được {len(names)}/{self.count.value()} tên, "
                     "hãy tăng số ký tự" if len(names) < self.count.value() else "")
            self.preview.setText(f"{len(names)} tài khoản ngẫu nhiên, vd:  "
                                 f"{', '.join(names[:3])}{short}")
        else:
            span = names[0] if len(names) == 1 else f"{names[0]}  →  {names[-1]}"
            extra = f"  ·  bỏ qua {skipped} tên đã dùng" if skipped else ""
            self.preview.setText(f"{len(names)} tài khoản:  {span}{extra}")
        if fill_table and not self.worker:
            self._fill_table(names)
            if hasattr(self, "resume_box"):
                self._hide_resume()  # đổi danh sách tài khoản: không chạy tiếp lần trước nữa

    def _fill_table(self, names):
        self.table_names = list(names)
        self.table_status = {}
        self.table_cost = {}
        pages = max(1, (len(self.table_names) + self.page_size - 1) // self.page_size)
        self.page_select.setRange(1, pages)
        self.page_select.setValue(1)
        self._render_page()

    def _visible_row(self, index):
        start = (self.page_select.value() - 1) * self.page_size
        if start <= index < min(start + self.page_size, len(self.table_names)):
            return index - start
        return None

    def _render_page(self, *_):
        start = (self.page_select.value() - 1) * self.page_size
        end = min(start + self.page_size, len(self.table_names))
        self.table.setUpdatesEnabled(False)
        try:
            self.table.setRowCount(end - start)
            for local, index in enumerate(range(start, end)):
                self.table.setItem(local, 0, QTableWidgetItem(str(index + 1)))
                self.table.setItem(local, 1, QTableWidgetItem(self.table_names[index]))
                self._set_row_status(index, self.table_status.get(index, "wait"))
                amount = self.table_cost.get(index)
                cost_text = "—" if amount is None else f"{amount:,} ₫".replace(",", ".")
                self.table.setItem(local, 3, QTableWidgetItem(cost_text))
        finally:
            self.table.setUpdatesEnabled(True)
        pages = self.page_select.maximum()
        self.page_total.setText(f"/ {pages}")
        self.page_range.setText(f"{start + 1}–{end} / {len(self.table_names)}"
                                if self.table_names else "0–0 / 0")
        self.page_prev.setEnabled(self.page_select.value() > 1)
        self.page_next.setEnabled(self.page_select.value() < pages)

    def _set_row_status(self, row, status):
        self.table_status[row] = status
        local = self._visible_row(row)
        if local is None:
            return
        icon, color, label = {
            "wait": ("fa6s.clock", C["muted"], "Chờ"),
            "run": ("fa6s.circle-play", C["accent"], "Đang chạy"),
            "ok": ("fa6s.circle-check", C["green"], "Xong"),
            "created": ("fa6s.triangle-exclamation", C["amber"], "Đã tạo, chưa thoát"),
            "fail": ("fa6s.circle-xmark", C["red"], "Lỗi"),
            "stopped": ("fa6s.circle-stop", C["muted"], "Đã dừng"),
            "taken": ("fa6s.user-xmark", C["amber"], "Tên đã tồn tại"),
        }[status]
        item = QTableWidgetItem(qta.icon(icon, color=color), f" {label}")
        item.setForeground(QColor(color if status != "wait" else C["muted"]))
        self.table.setItem(local, 2, item)

    def _open_created(self):
        """Mở file tài khoản đã tạo của kịch bản đang chọn bằng trình soạn thảo mặc định."""
        path = created_path(self._current_flow())
        if not os.path.exists(path):
            self.log(f"Chưa có tài khoản nào được tạo ({os.path.basename(path)}).")
            return
        os.startfile(path)

    def _save_bonevn_key(self):
        bonevn_config.set_api_key(self.bonevn_key.text().strip())
        self._refresh_balance()

    def _save_prefix(self):
        prefix = self.prefix.text().strip()
        if prefix == self._saved_prefix:
            return
        bonevn_config.set("NamePrefix", prefix)
        self._saved_prefix = prefix
        self.start_no.setValue(suggest_start(prefix))

    def _refresh_balance(self):
        key = self.bonevn_key.text().strip()
        if not key:
            self.balance_label.setText("Số dư BoneVN: nhập API key")
            return
        self.balance_label.setText("Số dư BoneVN: đang tải...")

        def work():
            try:
                result = bonevn_api.get_balance()
                if result.ok:
                    amount = f"{result.balance:,}".replace(",", ".")
                    display = f"Số dư BoneVN: {amount} {result.currency}"
                else:
                    display = f"Số dư BoneVN: không tải được ({result.error})"
                self.balance_updated.emit(key, display)
            except Exception:
                try:
                    self.balance_updated.emit(key, "Số dư BoneVN: không tải được")
                except RuntimeError:
                    pass

        threading.Thread(target=work, daemon=True, name="BoneVNBalance").start()

    def _on_balance_updated(self, key, display):
        if self.bonevn_key.text().strip() == key:
            self.balance_label.setText(display)

    def _toggle_password(self):
        hidden = self.password.echoMode() == QLineEdit.Password
        self.password.setEchoMode(QLineEdit.Normal if hidden else QLineEdit.Password)
        self._eye.setIcon(qta.icon("fa6s.eye-slash" if hidden else "fa6s.eye", color=C["muted"]))

    # ------------------------------------------------------------ log
    def log(self, text):
        stamp = datetime.now().strftime("%H:%M:%S")
        color = C["text"]
        if text.startswith("==="):
            color = C["accent2"]
        elif text.startswith("---"):
            color = C["muted"]
        elif text.startswith("Đã dừng"):
            color = C["amber"]
        elif text.startswith("✔") or text.startswith("Đã "):
            color = C["green"]
        elif re.search(r"Không |Lỗi|không có tác dụng|thất bại|Dừng", text):
            color = C["amber"] if "không có tác dụng" in text else C["red"]
        weight = "600" if text.startswith(("===", "✔")) else "400"
        self.log_view.appendHtml(
            f'<span style="color:#5b6278">{stamp}</span>&nbsp;&nbsp;'
            f'<span style="color:{color}; font-weight:{weight}">{html.escape(text)}</span>')
        self.log_view.moveCursor(QTextCursor.End)

    # ------------------------------------------------------------ trạng thái
    def _set_state(self, state):
        self.state = state
        text, color, bg = {
            "idle": ("●  Sẵn sàng", C["muted"], "#1b1f2a"),
            "running": ("●  Đang chạy", C["green"], "#12291f"),
            "paused": ("❚❚  Tạm dừng", C["amber"], "#2c2412"),
            "stopping": ("●  Đang dừng…", C["red"], "#2c1418"),
        }[state]
        self.pill.setText(text)
        self.pill.setStyleSheet(f"color:{color}; background:{bg}; border:1px solid {color};"
                                f"border-radius:13px; padding:5px 14px; font-weight:600;")
        running = state in ("running", "paused", "stopping")
        for w in self.inputs:
            w.setEnabled(not running)
        if not running:
            # Bật lại xong: ô mật khẩu / tuỳ chọn mật khẩu ngẫu nhiên theo đúng ô tích.
            self._on_random_pw(self.random_pw.isChecked(), save=False)
            self._on_random_name(self.random_name.isChecked(), save=False)
        self.btn_start.setEnabled(state == "idle")
        self.btn_pause.setEnabled(state in ("running", "paused"))
        self.btn_pause.setText("  Tiếp tục" if state == "paused" else "  Tạm dừng")
        self.btn_pause.setIcon(qta.icon("fa6s.play" if state == "paused" else "fa6s.pause",
                                        color=C["amber"]))
        self.btn_stop.setEnabled(state in ("running", "paused"))

    def _tick(self):
        if self.started_at is None or self.state == "paused":
            return  # đang tạm dừng: đồng hồ đứng yên
        secs = int(time.time() - self.started_at - core.CONTROL.paused_total + self._paused_base)
        self.elapsed.setText(f"⏱ {secs // 3600:02d}:{secs % 3600 // 60:02d}:{secs % 60:02d}")

    def _update_stats(self):
        done = sum(1 for s in self.results.values() if s == "ok")
        made = sum(1 for s in self.results.values() if s == "created")
        fail = sum(1 for s in self.results.values() if s == "fail")
        taken = sum(1 for s in self.results.values() if s == "taken")
        self.stats.setText(f"✔ {done}   ⚠ {made}   ✖ {fail}"
                           + (f"   ⊘ {taken} tên đã tồn tại" if taken else ""))

    # ------------------------------------------------------------ điều khiển
    def on_hotkey(self, hid):
        if hid == 1:
            if self.state == "idle" and self.resume:
                self.resume_run()  # đang có khung chạy tiếp: F1 = chạy tiếp
            else:
                self.start_or_resume()
        elif hid == 2:
            self.toggle_pause()
        elif hid == 3:
            self.stop()

    @staticmethod
    def _code_time():
        if getattr(sys, "frozen", False):
            return 0  # bản .exe: code không đổi được
        return max(os.path.getmtime(p) for p in (core.__file__, os.path.abspath(__file__)))

    def _warn_if_code_changed(self):
        """Python chỉ đọc code lúc mở app: code sửa sau đó thì app vẫn chạy bản cũ."""
        if self._code_time() > self._code_mtime:
            self.log("Lỗi: code đã được cập nhật nhưng app vẫn chạy bản cũ. "
                     "Hãy đóng app rồi mở lại để dùng bản mới.")

    def start_or_resume(self):
        if self.state == "paused":
            self.toggle_pause()
            return
        if self.state != "idle":
            return
        self._warn_if_code_changed()
        self._save_prefix()
        names, _ = self._load_accounts()
        if not names:
            error = self._random_name_error() if self.mode_group.checkedId() == 0 else None
            self.log(f"Lỗi: {error}" if error else "Không có tài khoản nào để chạy.")
            return
        if not self.random_pw.isChecked() and not self.password.text():
            self.log("Hãy nhập mật khẩu (hoặc tích Mật khẩu ngẫu nhiên).")
            return
        self.accounts = names
        self.results = {}
        self.row_passwords = {}
        self._fill_table(names)
        self.acc_bar.setRange(0, len(names))
        self.acc_bar.setValue(0)
        self.acc_label.setText(f"0 / {len(names)}")
        self._update_stats()
        self.log(f"Bắt đầu {len(names)} tài khoản.")
        self._start_worker(names)

    def _start_worker(self, names, offset=0, start_at=0):
        """Chạy `names` (tên đầu ứng với dòng `offset` của bảng, bắt đầu từ bước `start_at`)."""
        flow = self._current_flow()
        if cookie_step(flow) is not None and not self.bonevn_key.text().strip():
            self.log("Cần nhập BoneVN API key trước khi bắt đầu.")
            return
        self._hide_resume()
        core.STAY_IN_FRONT = self.keep_front.isChecked()
        core.ROBLOX_VARIANT = "player" if flow is core.V2_FLOW else "store"
        if flow is core.V2_FLOW:
            self.log("Kịch bản v2: chạy trên Roblox Player"
                     + (f" ({core.find_roblox_player_exe()})." if core.find_roblox_player_exe()
                        else " — CHƯA tìm thấy RobloxPlayerBeta.exe!"))
        self._paused_base = core.CONTROL.paused_total
        self.started_at = time.time()
        self.clock.start()
        self._tick()
        make_name = None
        if self.mode_group.checkedId() == 0 and self.random_name.isChecked():
            # Tên ngẫu nhiên: tên đã tồn tại thì sinh thêm một tên ngẫu nhiên khác.
            make_name = random_name_maker(self.prefix.text().strip(), self.name_min.value(),
                                          self.name_max.value(), taken=self.accounts)
        elif self.mode_group.checkedId() == 0 and self.accounts:
            # Tăng dần: tên đã tồn tại thì sinh thêm tên sau số lớn nhất trong bảng.
            prefix, nums = self.prefix.text().strip(), []
            for n in self.accounts:
                if n.lower().startswith(prefix.lower()) and n[len(prefix):].isdigit():
                    nums.append(int(n[len(prefix):]))
            if prefix and nums:
                make_name = name_maker(prefix, self.digits.value(), max(nums))
        bonevn_config.set_api_key(self.bonevn_key.text().strip())
        random_every = self.pw_every.value() if self.random_pw.isChecked() else 0
        if random_every:
            # Chạy tiếp tài khoản đang dở: giữ đúng mật khẩu đã gõ cho nó.
            password = self.row_passwords.get(offset) if start_at else None
        else:
            password = self.password.text()
        self.worker = RunWorker(names, password, self.timeout.value(),
                                self.delay.value(), self.stop_on_error.isChecked(),
                                self.auto_retry.value(), offset=offset, start_at=start_at,
                                make_name=make_name, flow=flow, random_every=random_every,
                                password_length=self.pw_len.value())
        self.worker.password_set.connect(self.row_passwords.__setitem__)
        self.worker.log.connect(self.log)
        self.worker.account_added.connect(self.on_account_added)
        self.worker.step.connect(self.on_step)
        self.worker.account_started.connect(self.on_account_started)
        self.worker.account_finished.connect(self.on_account_finished)
        self.worker.cookie_cost.connect(self.on_cookie_cost)
        self.worker.balance_refresh.connect(self._refresh_balance)
        self.worker.done.connect(self.on_done)
        self._set_state("running")
        if start_at:
            self.log(f"Chạy tiếp {names[0]} từ bước {start_at + 1}.")
        self.worker.start()

    def toggle_pause(self):
        if self.state == "running":
            core.CONTROL.pause()
            self._set_state("paused")
            self.log("Tạm dừng (F2 hoặc F1 để tiếp tục). Bước đang dở sẽ dừng ở chỗ chờ kế tiếp.")
        elif self.state == "paused":
            core.CONTROL.resume()
            self._set_state("running")
            self.log("Tiếp tục.")

    def stop(self):
        if self.state in ("running", "paused"):
            core.CONTROL.stop()
            self._set_state("stopping")
            self.log("Đang dừng...")

    def on_step(self, i, n, text):
        self.step_bar.setRange(0, n)
        self.step_bar.setValue(i + 1)
        self.step_count.setText(f"Bước {i + 1}/{n}")
        self.step_label.setText(text)

    def on_account_started(self, i):
        self.cur_name.setText(self.accounts[i])
        self.acc_label.setText(f"{i + 1} / {len(self.accounts)}")
        self._set_row_status(i, "run")
        self.page_select.setValue(i // self.page_size + 1)
        local = self._visible_row(i)
        if local is not None:
            self.table.scrollToItem(self.table.item(local, 1))

    def on_account_added(self, name):
        """Thêm tên mới vào cuối bảng (thay cho một tên đã tồn tại)."""
        self.accounts.append(name)
        self.table_names.append(name)
        row = len(self.accounts) - 1
        pages = max(1, (len(self.table_names) + self.page_size - 1) // self.page_size)
        self.page_select.setMaximum(pages)
        self._set_row_status(row, "wait")
        self._render_page()
        self.acc_bar.setRange(0, len(self.accounts))
        self.acc_label.setText(f"{len(self.results)} / {len(self.accounts)}")

    def on_cookie_cost(self, row, amount):
        self.table_cost[row] = amount
        local = self._visible_row(row)
        if local is not None:
            self.table.setItem(local, 3, QTableWidgetItem(f"{amount:,} ₫".replace(",", ".")))

    def on_account_finished(self, i, status):
        self.results[i] = status
        self._set_row_status(i, status)
        self.acc_bar.setValue(len(self.results))
        self._update_stats()

    def on_done(self, result, row, step):
        self.clock.stop()
        self._tick()
        self.log({"finished": "Hoàn tất.", "stopped": "Đã dừng.",
                  "error": "Đã dừng vì có lỗi."}[result])
        self.step_label.setText({"finished": "Hoàn tất", "stopped": "Đã dừng",
                                 "error": "Dừng vì lỗi"}[result])
        self.worker = None
        core.CONTROL.reset()
        self._set_state("idle")
        # Tăng dần: đặt sẵn số bắt đầu cho lần chạy sau, nhưng giữ bảng kết quả vừa chạy.
        self.start_no.blockSignals(True)
        self.start_no.setValue(suggest_start(self.prefix.text()))
        self.start_no.blockSignals(False)
        self._refresh_preview(fill_table=False)
        if result in ("error", "stopped") and row >= 0 and step >= 0:
            self._show_resume(row, step)
        self.activateWindow()

    def closeEvent(self, event):
        if self.worker:
            core.CONTROL.stop()
            self.worker.wait(5000)
        self.hotkeys.quit_loop()
        super().closeEvent(event)


def dark_palette():
    from PySide6.QtGui import QPalette
    pal = QPalette()
    for role, color in ((QPalette.Window, C["bg"]), (QPalette.Base, C["card"]),
                        (QPalette.AlternateBase, C["field"]), (QPalette.Button, C["field"]),
                        (QPalette.Text, C["text"]), (QPalette.WindowText, C["text"]),
                        (QPalette.ButtonText, C["text"]), (QPalette.Highlight, C["accent"]),
                        (QPalette.PlaceholderText, C["muted"])):
        pal.setColor(role, QColor(color))
    return pal


def checkmark_style():
    """Dấu ✓ trong ô check: stylesheet của Qt chỉ nhận ảnh từ file, nên vẽ icon ra file PNG."""
    import tempfile
    path = os.path.join(tempfile.gettempdir(), "roblox_tool_check.png")
    qta.icon("fa6s.check", color="#ffffff").pixmap(32, 32).save(path)
    url = path.replace("\\", "/")
    return f"QCheckBox::indicator:checked {{ image: url({url}); }}\n"


def selftest():
    """`--selftest`: thử OCR (vd trong bản .exe) rồi ghi kết quả ra selftest.txt cạnh app."""
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (420, 90), "white")
    ImageDraw.Draw(img).text((20, 25), "Create Account", fill="black",
                             font=ImageFont.truetype("arial.ttf", 36))
    try:
        result = f"OK: {[t for t, _ in core.read_lines(img)]}"
    except Exception as e:
        result = f"LỖI: {e!r}"
    with open(os.path.join(APP_DIR, "selftest.txt"), "w", encoding="utf-8") as f:
        f.write(result + "\n")


def main():
    if "--selftest-browser" in sys.argv:
        import cookie_flow
        from playwright.sync_api import sync_playwright
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = cookie_flow.CHROMIUM_PATH
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    headless=True, **cookie_flow.chromium_launch_kwargs(playwright)
                )
                browser.close()
            result = "OK"
        except Exception as exc:
            result = f"ERROR: {exc}"
        with open(os.path.join(APP_DIR, "selftest_browser.txt"), "w", encoding="utf-8") as file:
            file.write(result + "\n")
        return
    if "--selftest" in sys.argv:
        selftest()
        return
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setPalette(dark_palette())
    app.setStyleSheet(STYLE + checkmark_style())
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
