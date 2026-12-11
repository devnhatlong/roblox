# Roblox – Mở Roblox và bấm "Create Account"

Dự án mở thẳng ứng dụng Roblox đã cài trên máy (giống bấm **Open** trong menu Start, không cần mở Microsoft Store), chờ cửa sổ Roblox hiện ra rồi bấm nút **Create Account**.

Roblox tự vẽ giao diện riêng nên Windows UI Automation không "thấy" được nút. Vì vậy dự án tìm nút bằng cách so khớp ảnh trên màn hình (`pyautogui` + `opencv`).

## Cấu trúc

```
Roblox/
├── launcher_app.py     # App có giao diện (nên dùng)
├── run_app.bat         # Bấm đúp để chạy app
├── click_create.py     # Bản dòng lệnh, đồng thời chứa các hàm dùng chung
├── requirements.txt    # Thư viện cần cài
├── images/
│   └── create.png      # Ảnh nút Create Account
└── README.md
```

## 1. Cài đặt

Cần Python 3.9 trở lên. Mở PowerShell trong thư mục `D:\Project\Roblox`:

```powershell
pip install -r requirements.txt
```

## 2. Dùng app (khuyên dùng)

Bấm đúp `run_app.bat` hoặc chạy `python launcher_app.py`. App có 3 nút:

- **Mở Roblox**: mở Roblox đã cài trên máy.
- **Bấm Create Account**: tìm nút Create Account trong cửa sổ Roblox rồi bấm. App tự thu nhỏ khi tìm để không che nút.
- **Mở Roblox + Create Account**: làm cả hai, chờ tối đa 60 giây cho Roblox mở.
- **Bấm Log In** / **Mở Roblox + Log In**: giống trên nhưng bấm nút Log In (cần ảnh `images/login.png`).

Ô **Độ khớp ảnh** mặc định 0.7. Giảm xuống nếu không tìm thấy nút.

### Đọc chữ (OCR) và bấm ngầm

Mặc định app dùng **Đọc chữ (OCR)**: chụp cửa sổ Roblox, dùng bộ đọc chữ có sẵn của Windows tìm chữ "Create Account" / "Log In" rồi bấm. Không cần ảnh nút.

Roblox bị che hoặc thu nhỏ vẫn **tìm được nút** (app chụp thẳng nội dung cửa sổ Roblox). Khi bấm, app đưa Roblox lên khoảng nửa giây, bấm bằng chuột thật, rồi trả lại cửa sổ và vị trí chuột cũ. Nếu Roblox đang thu nhỏ thì bấm xong app thu nhỏ lại.

**Bấm ngầm** (không đụng chuột thật) đã thử và **Roblox Player bỏ qua**: Roblox đọc chuột thật nên không nhận click gửi ngầm. Tùy chọn này vẫn để lại nhưng mặc định tắt.

Dòng lệnh:

```powershell
python ocr_click.py --text "Sign In"                     # tìm cả "Log In"/"Sign In"
python ocr_click.py --text "Create Account"
python ocr_click.py --list                               # chỉ xem tool đọc được chữ gì
```

## 3. Dùng dòng lệnh

```powershell
python click_create.py --confidence 0.7
```

Script mở Roblox, chờ tối đa 60 giây cho nút Create Account rồi bấm.

| Tham số | Mặc định | Ý nghĩa |
|---|---|---|
| `--button` | `create` | Nút cần bấm: `create` (Create Account) hoặc `login` (Log In) |
| `--image` | theo `--button` | Ảnh nút (`images/create.png` hoặc `images/login.png`) |
| `--timeout` | `60` | Số giây chờ nút xuất hiện |
| `--confidence` | `0.8` | Độ khớp ảnh (0–1) |
| `--no-launch` | | Không mở Roblox (đã mở sẵn), chỉ bấm Create Account |

**Dừng khẩn cấp:** kéo chuột vào góc trên-trái màn hình.

## Chụp lại ảnh nút

Nếu đổi kích thước cửa sổ Roblox hoặc scale màn hình mà không tìm thấy nút:

1. Mở Roblox đến màn hình có nút **Create Account**.
2. Nhấn `Win + Shift + S`, chọn vừa sát nút.
3. Mở Paint, dán (`Ctrl + V`), lưu đè `images\create.png`.

## Lỗi thường gặp

- **Không mở được Roblox:** chạy `Get-StartApps | Where-Object Name -like '*Roblox*'` trong PowerShell để xem AppID, rồi sửa `DEFAULT_AUMID` trong `click_create.py`.
- **Không tìm thấy nút:** chụp lại ảnh hoặc giảm độ khớp.
- **Bấm lệch:** thường do scale màn hình. Script đã bật DPI awareness; nếu vẫn lệch, chụp lại ảnh.

## Lưu ý

Dự án chỉ bấm một nút. Không dùng để tự động điền form đăng ký, vượt captcha hay tạo tài khoản hàng loạt, vì việc đó vi phạm điều khoản của Roblox.


## Lấy cookie sau khi tạo tài khoản

Trong giao diện `app.py`, nhập **BoneVN API key** trước khi bấm Bắt đầu. Key được lưu
trong `settings.ini` cạnh app (không đưa lên Git). Sau khi đăng ký thành công, app ghi
`accounts_created.txt` rồi tắt Roblox. App gọi BoneVN `getcookie` cho đúng tài khoản vừa
tạo, lưu kết quả vào `accounts_cookies.txt`. Sau đó app gọi `bypasscookie` với
`options.region = "FR"`, lưu cookie mới vào `accounts_bypass_cookies.txt`, rồi mở Chromium
bằng cookie mới và vào trang Security
và bấm **Log Out of All Other Sessions**. App đóng Chromium sau khi xác nhận đăng xuất, rồi mở lại Roblox.

API BoneVN có thể tính phí. Khi bước này lỗi, app không tự gọi lại API. Nếu đã nhận
cookie, chạy tiếp sẽ dùng cookie đã lưu; kết quả Bypass FR cũng được dùng lại nếu đã lưu.
Bản EXE mang sẵn Chromium, nên máy khách không cần tải riêng. Khi chạy từ mã nguồn,
Chromium dùng `D:\Temp\Codex\ms-playwright`; `run_app.bat` dùng Python tại `D:\Python312`.

Nếu cookie đưa Chromium về màn Login, app thử đăng nhập bằng username/password vừa tạo.
Khi Roblox yêu cầu CAPTCHA hoặc xác minh, hoàn tất trực tiếp trong cửa sổ Chromium
trong 2 phút. Nếu vẫn không vào được trang Security, ảnh chẩn đoán được lưu ở `debug/`
cạnh EXE; không ghi cookie hoặc mật khẩu vào log.

Giao diện hiển thị số dư BoneVN cạnh API key và cột **Phí API** cho từng tài khoản.
Cột này cộng phí thực tế của Get Cookie và Bypass Cookie FR; số dư được cập nhật sau mỗi lệnh API.

Bảng tài khoản hiển thị 50 dòng mỗi trang; dùng nút Trước/Sau hoặc nhập số trang. Khi chạy, bảng tự chuyển đến trang chứa tài khoản hiện tại; trạng thái và phí được giữ khi đổi trang.
