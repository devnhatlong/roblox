"""
App nhỏ (Tkinter) để mở Roblox đã cài trên máy và bấm nút "Create Account".

Chạy:  python launcher_app.py   (hoặc bấm đúp run_app.bat)
"""
import threading
import tkinter as tk
from tkinter import ttk

from click_create import BUTTONS, enable_dpi_awareness, launch_roblox, wait_and_click
from ocr_click import ocr_find_and_click


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Roblox Launcher")
        self.resizable(False, False)
        self.aumid = None
        self.busy = False

        frame = ttk.Frame(self, padding=16)
        frame.pack()

        ttk.Label(frame, text="Roblox Launcher", font=("Segoe UI", 14, "bold")).pack(pady=(0, 12))

        self.btn_open = ttk.Button(frame, text="Mở Roblox", width=30, command=self.on_open)
        self.btn_open.pack(pady=4)
        self.btn_create = ttk.Button(frame, text="Bấm Create Account", width=30, command=self.on_create)
        self.btn_create.pack(pady=4)
        self.btn_both = ttk.Button(frame, text="Mở Roblox + Create Account", width=30, command=self.on_both)
        self.btn_both.pack(pady=4)
        self.btn_login = ttk.Button(frame, text="Bấm Log In", width=30, command=self.on_login)
        self.btn_login.pack(pady=(12, 4))
        self.btn_both_login = ttk.Button(frame, text="Mở Roblox + Log In", width=30, command=self.on_both_login)
        self.btn_both_login.pack(pady=4)
        self.buttons = (self.btn_open, self.btn_create, self.btn_both, self.btn_login, self.btn_both_login)

        self.method = tk.StringVar(value="ocr")
        method_row = ttk.LabelFrame(frame, text="Cách tìm nút", padding=6)
        method_row.pack(fill="x", pady=(12, 0))
        ttk.Radiobutton(method_row, text="Đọc chữ (OCR) - không cần ảnh", value="ocr",
                        variable=self.method).pack(anchor="w")
        ttk.Radiobutton(method_row, text="So ảnh (images/*.png)", value="image",
                        variable=self.method).pack(anchor="w")

        # Roblox Player bỏ qua click gửi ngầm (đã thử), nên mặc định tắt.
        self.background = tk.BooleanVar(value=False)
        ttk.Checkbutton(frame, text="Bấm ngầm (thử nghiệm - Roblox Player thường bỏ qua)",
                        variable=self.background).pack(anchor="w", pady=(6, 0))

        conf_row = ttk.Frame(frame)
        conf_row.pack(pady=(10, 0))
        ttk.Label(conf_row, text="Độ khớp ảnh:").pack(side="left")
        self.confidence = tk.DoubleVar(value=0.7)
        ttk.Spinbox(conf_row, from_=0.5, to=0.95, increment=0.05, width=6,
                    textvariable=self.confidence).pack(side="left", padx=6)

        self.status = tk.StringVar(value="Sẵn sàng.")
        ttk.Label(frame, textvariable=self.status, wraplength=280, foreground="#444").pack(pady=(12, 0))

    # ---------- tiện ích ----------
    def set_status(self, text):
        self.after(0, self.status.set, text)

    def run_task(self, func):
        if self.busy:
            return
        self.busy = True
        for b in self.buttons:
            b.state(["disabled"])

        def worker():
            try:
                func()
            except Exception as e:
                self.set_status(f"Lỗi: {e}")
            finally:
                self.after(0, self.finish_task)

        threading.Thread(target=worker, daemon=True).start()

    def finish_task(self):
        self.busy = False
        self.deiconify()
        for b in self.buttons:
            b.state(["!disabled"])

    # ---------- các bước ----------
    def do_open(self):
        self.set_status("Đang mở Roblox...")
        self.aumid = launch_roblox(self.aumid)
        self.set_status(f"Đã mở Roblox ({self.aumid}).")

    def do_click(self, key, timeout):
        label, image = BUTTONS[key]
        if self.method.get() == "ocr":
            mode = "background" if self.background.get() else "foreground"
            if ocr_find_and_click(label, timeout, mode, log=self.set_status):
                self.set_status(f"Đã bấm {label} (OCR, {'ngầm' if mode == 'background' else 'chuột thật'}).")
            else:
                self.set_status(f"Không thấy chữ '{label}' trong cửa sổ Roblox.")
            return
        if not image.exists():
            self.set_status(f"Chưa có ảnh nút {label}: hãy chụp và lưu vào images/{image.name}.")
            return
        # Thu nhỏ app để không che nút trong cửa sổ Roblox.
        self.after(0, self.iconify)
        self.set_status(f"Đang tìm nút {label} (tối đa {timeout} giây)...")
        try:
            conf = float(self.confidence.get())
        except (tk.TclError, ValueError):
            conf = 0.7
        if wait_and_click(label, str(image), timeout, conf):
            self.set_status(f"Đã bấm {label}.")
        else:
            self.set_status(f"Không thấy nút {label}. Thử giảm độ khớp hoặc chụp lại images/{image.name}.")

    def do_create(self, timeout):
        self.do_click("create", timeout)

    def on_login(self):
        self.run_task(lambda: self.do_click("login", timeout=15))

    def on_both_login(self):
        def both():
            self.do_open()
            self.do_click("login", timeout=60)
        self.run_task(both)

    def on_open(self):
        self.run_task(self.do_open)

    def on_create(self):
        self.run_task(lambda: self.do_create(timeout=15))

    def on_both(self):
        def both():
            self.do_open()
            self.do_create(timeout=60)
        self.run_task(both)


if __name__ == "__main__":
    enable_dpi_awareness()
    App().mainloop()
