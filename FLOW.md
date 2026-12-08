# Luồng hoạt động: Lấy API key → Danh sách tài khoản → Get Cookie → Mở Chromium

Tài liệu này mô tả luồng chính của tool theo đúng code hiện tại. Bốn bước:

1. **Lấy / lưu API key**
2. **Nạp danh sách tài khoản** (`user:pass`)
3. **Chờ get cookie** (`.ROBLOSECURITY`) qua API BoneVN
4. **Mở Chromium đăng nhập sẵn** bằng cookie

Sơ đồ tổng quát:

```
[API Key] ──save──> settings.ini
                         │
[user:pass list] ────────┤
                         ▼
                 BoneVNAPI.GetCookies()
          submit order → poll → tải kết quả
                         │  (chờ ở đây)
                         ▼
                 CookieAccount.Cookie
                         │
                         ▼
                 CookieBrowser.Open()
            mở Chromium + set cookie + vào Roblox
```

---

## Bước 1 — Lấy / lưu API key

| Thành phần | Vị trí |
|---|---|
| Ô nhập + nút Save | [MainForm.cs:66](MainForm.cs#L66) `SaveKeyButton_Click` |
| Nơi lưu | [Settings.cs:15](Settings.cs#L15) `Settings.ApiKey` → `settings.ini` cạnh exe |
| Đọc khi khởi động | [MainForm.cs:16](MainForm.cs#L16) nạp vào `ApiKeyBox` |

Khi bấm **Save Key**: key được trim và ghi vào `settings.ini`. Nếu có key thì gọi
`RefreshBalance()` để hiển thị số dư ví.

```csharp
Settings.ApiKey = ApiKeyBox.Text.Trim();          // ghi settings.ini
if (BoneVNAPI.HasKey) _ = RefreshBalance();        // kiểm tra số dư
```

Key được gửi trong header `X-API-Key` ở mọi request ([BoneVNAPI.cs:71](BoneVNAPI.cs#L71)).

> ⚠️ Key lưu dạng **plaintext** trong `settings.ini`. Đây là key của người dùng,
> không in ra log, không gửi đi đâu ngoài `api.bonevn.net`.

---

## Bước 2 — Nạp danh sách tài khoản

Hai cách đưa `user:pass` vào ô nhập lớn (`InputBox`):

| Cách | Vị trí | Ghi chú |
|---|---|---|
| Gõ tay | — | Mỗi dòng một `user:pass` |
| Import file `.txt` | [MainForm.cs:75](MainForm.cs#L75) `ImportButton_Click` | Nối nội dung file vào ô nhập |
| Nạp cookie có sẵn | [MainForm.cs:96](MainForm.cs#L96) `LoadCookiesButton_Click` | Bỏ qua API, không tốn phí |

Khi bấm **Get Cookies**, từng dòng được tách thành `CookieAccount`
([MainForm.cs:174](MainForm.cs#L174)): phần trước dấu `:` đầu tiên là `Username`,
phần còn lại là `Password` (mật khẩu có thể chứa `:`). Dòng không có `:` bị bỏ qua.

Danh sách hiện ngay lên `ResultsList` với trạng thái `pending` trước khi gọi API.

---

## Bước 3 — Chờ get cookie (BoneVN `getcookie`)

Toàn bộ logic ở [BoneVNAPI.cs:98](BoneVNAPI.cs#L98) `GetCookies(...)`. Hàm **block
đến khi order xong hoặc timeout** (mặc định 10 phút) — đây là bước "chờ":

1. **Submit** — `POST /v1/orders` với `{ service: "getcookie", accounts: [...] }`,
   kèm header `X-API-Key` và `Idempotency-Key`. Trả về `order_id`.
   ([BoneVNAPI.cs:123](BoneVNAPI.cs#L123))
2. **Poll** — cứ 3 giây `GET /v1/orders/{id}`, đọc `status` + `processed/total`,
   báo tiến độ qua callback `progress`. Dừng khi `completed` hoặc `failed`.
   ([BoneVNAPI.cs:164](BoneVNAPI.cs#L164))
3. **Tải kết quả** — `GET /v1/orders/{id}/results`, mỗi item lấy cookie qua
   `ExtractCookie` (tìm chuỗi bắt đầu `_|WARNING`). ([BoneVNAPI.cs:199](BoneVNAPI.cs#L199))

Kết quả gom vào `OrderResult`:

- `Cookies` — map `account → .ROBLOSECURITY`
- `Failed` / `Skipped` — các tài khoản không lấy được
- `Charged` / `ChargedAmount` — phí thực tế (VND)

UI nhận lại kết quả ở [MainForm.cs:208](MainForm.cs#L208): gán `Acc.Cookie`, đổi
`Status` thành `OK` / lý do lỗi, cập nhật cột chi phí, rồi `RefreshBalance()`.

Tiến độ hiển thị qua `SetStatus` (callback `progress`), ví dụ `Order completed: 5/5`.

---

## Bước 4 — Mở Chromium đăng nhập sẵn

Khi chọn một tài khoản **đã có cookie** và bấm **Open Browser (Cookie Login)**
([MainForm.cs:274](MainForm.cs#L274)) → gọi [CookieBrowser.cs:61](CookieBrowser.cs#L61)
`CookieBrowser.Open(...)`:

1. **EnsureChromium** — lần đầu tự tải Chromium (~150MB) qua `BrowserFetcher`, báo
   % qua `downloadPercent` → thanh `DownloadProgress`. ([CookieBrowser.cs:26](CookieBrowser.cs#L26))
2. **Launch** — mở Chromium `Headless = false` kèm `StealthPlugin`
   (PuppeteerExtraSharp), cửa sổ 880×740. ([CookieBrowser.cs:70](CookieBrowser.cs#L70))
3. **Set cookie** — `SetCookieAsync` cookie `.ROBLOSECURITY` cho domain `.roblox.com`,
   `HttpOnly + Secure`, hạn 1 năm. ([CookieBrowser.cs:83](CookieBrowser.cs#L83))
4. **Điều hướng** — mở URL (mặc định trang security `.../my/account#!/security`),
   timeout navigation không fatal — cửa sổ vẫn mở. ([CookieBrowser.cs:96](CookieBrowser.cs#L96))
5. **Dọn dẹp best-effort** — tự bấm *Decline All* banner cookie, và *Log Out of All
   Other Sessions* nếu có. ([CookieBrowser.cs:99](CookieBrowser.cs#L99))

Trả về `BrowserSession { Browser, Page }` — cửa sổ **không bị đóng** để còn tự động
hóa tiếp qua `AutomationForm` ([MainForm.cs:288](MainForm.cs#L288)).

---

## Các thao tác phụ với cookie

| Nút | Vị trí | Chức năng |
|---|---|---|
| Copy Cookie | [MainForm.cs:295](MainForm.cs#L295) | Chép `.ROBLOSECURITY` ra clipboard |
| Export... | [MainForm.cs:305](MainForm.cs#L305) | Lưu tất cả cookie ra file `username:cookie` |
| Load Cookies | [MainForm.cs:96](MainForm.cs#L96) | Nạp lại cookie từ file, không gọi API |

---

## Tóm tắt điều kiện chuyển bước

- **Bước 3 chạy được** khi: `BoneVNAPI.HasKey == true` và có ≥1 dòng `user:pass` hợp lệ.
- **Bước 4 chạy được** khi: tài khoản đang chọn có `Acc.HasCookie == true`.
- Mỗi bước thất bại đều hiện `MessageBox` và không làm hỏng danh sách đang có.
