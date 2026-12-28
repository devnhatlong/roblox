# API Roblox — ghi từ log thực tế (bản Microsoft Store, 25/12/2026)

Tài liệu này ghi lại các API bắt được khi chạy v3 trên bản Microsoft Store, lấy từ:
- **netlog** (`netlog/*.jsonl`): request của **trang web nhúng** (WebView2) — bắt được tham số + response đầy đủ.
- **log client** (`%LOCALAPPDATA%\RobloxPCGDK\logs\*.log`): request **native của app** — chỉ thấy URL + mã trạng thái, không thấy body.

> Ghi chú độ tin cậy:
> - **[Bắt đủ]**: có cả tham số gửi và response thật.
> - **[Chỉ URL]**: lấy từ log client, không có body.
> - **[Chưa bắt]**: biết là có nhưng chưa ghi được request — cần xác minh thêm.

---

## 0. Pattern chung: CSRF token (x-csrf-token)

Mọi API ghi dữ liệu (POST/PATCH/DELETE) của Roblox đều cần header `x-csrf-token`. Cách lấy:

1. Gửi request **không token** (hoặc token cũ) → server trả **403** kèm header `x-csrf-token: <token mới>`.
2. Gửi lại đúng request đó **với token vừa nhận** → mới được xử lý.

Bằng chứng (từ netlog, endpoint `/v2/captcha`):

| Lần | req `x-csrf-token` | mã | resp header `x-csrf-token` |
|-----|--------------------|----|----------------------------|
| 1 | `MsbHgG5AkVcF` (cũ) | 403 | `pIyizNx2Y0jp` (mới) |
| 2 | `pIyizNx2Y0jp` (mới) | 403 | *(không trả lại)* → token hợp lệ, 403 lần này là lý do khác (cần challenge) |

Token đổi theo phiên, sống vài phút. Luôn bắt từ response 403 đầu tiên.

---

## 1. Tạo tài khoản (signup) — native

### `POST https://auth.roblox.com/v2/signup/linked` **[Chỉ URL]**

Bản Microsoft Store tạo tài khoản **liên kết Xbox** (khác bản web dùng `/v2/signup`).

- **Trước khi qua check human** → `403`:
  ```json
  {"errors":[{"code":0,"message":"Challenge is required to authorize the request"}]}
  ```
  App đọc 403 này rồi mở trang check human (mục 3).
- **Sau khi qua check human** → kỳ vọng `200` + Set-Cookie `.ROBLOSECURITY` (tài khoản đăng nhập luôn). Trong log client chỉ thấy `Security cookie value changed` + `rbxuid=<userId>` mới.

> Body gửi (tên, mật khẩu, ngày sinh, token Xbox, redemptionToken của captcha) đi qua HTTP native, **không bắt được** trong WebView. Muốn lấy phải chặn ở tầng native (proxy HTTPS) — bản Store khó vì file nằm trong `WindowsApps`.

### `POST https://auth.roblox.com/v1/external/login` **[Chỉ URL]**

Bắt tay đăng nhập Xbox lúc mở app. Quan sát thấy `400 Bad Request` / `401` khi chưa có phiên — là bình thường trong lúc khởi động.

---

## 2. Check human (captcha) — PerimeterX, trong WebView2

Roblox dùng **PerimeterX** (thấy rõ `px-cloud.net`, `captcha.px-cdn.net`, `client.perimeterx.net`).

> ⚠️ **Quan trọng:** nếu WebView2 mở kèm `--remote-debugging-port`, PerimeterX phát hiện trình duyệt bị điều khiển và **đánh rớt check human dù verify tay** (xem log `CaptchaV2_AbrFailed`, không bao giờ có `challengeCompleted`). Khi tạo tài khoản KHÔNG được bật cổng debug.

### `GET https://www.roblox.com/challenge/cdn/hybrid` **[Bắt đủ]**

Trang HTML chứa captcha, nhúng vào app. → `200`.

Query chính: `challenge-type=generic`, `app-type=windows`, `challenge-metadata-json=<base64>`, `generic-challenge-type=captchav2`.

`challenge-metadata-json` giải base64 ra:
```json
{
  "challengeId": "us-central-ff4b5c71-64b9-44fa-99ba-0d25f9fc78ef",
  "redemptionToken": "",
  "sharedParameters": {
    "shouldAnalyze": false,
    "genericChallengeId": "us-central-ff4b5c71-64b9-44fa-99ba-0d25f9fc78ef",
    "useContinueMode": false,
    "renderNativeChallenge": false,
    "delayParameters": null,
    "eligibleMethods": []
  },
  "mode": "CAPTCHA_MODE_INVALID",
  "actionType": "ACTION_TYPE_WEB_SIGNUP"
}
```

### `POST https://apis.roblox.com/v2/captcha` **[Bắt đủ]**

Khởi tạo captcha cho một `challenge_id`.

- **Header:** `x-csrf-token`, `content-type: application/json;charset=UTF-8`, `referer: https://www.roblox.com/`
- **Body gửi:**
  ```json
  {"challenge_id":"us-central-fb676ffd-1bcc-447c-997b-d845a40dff19"}
  ```
- **Response khi token sai** → `403`:
  ```json
  {"errors":[{"code":0,"message":"XSRF token invalid"}]}
  ```
- **Response khi token đúng (cần hiện captcha)** → `403`, trả cấu hình PerimeterX:
  ```json
  {
    "appId": "PXbf8PROpW",
    "jsClientSrc": "https://client.perimeterx.net/PXbf8PROpW/main.min.js",
    "firstPartyEnabled": false,
    "vid": "740b33a1-f09a-11f1-b9c7-06a106b0b39d",
    "uuid": "ed2cba80-004d-11f2-a1a3-5d9882d81fe2",
    "hostUrl": "https://collector-PXbf8PROpW.perimeterx.net",
    "blockScript": "https://captcha.px-cdn.net/PXbf8PROpW/captcha.js?a=c&u=<uuid>&v=<vid>&m=0&b=<base64 url>&h=<base64 method>",
    "altBlockScript": "https://captcha.px-cloud.net/PXbf8PROpW/captcha.js?..."
  }
  ```
  App dùng config này để tải và hiện captcha. Người dùng giải xong, PerimeterX cấp `redemptionToken` → app gắn vào request signup (mục 1).

### `POST https://apis.roblox.com/account-security-service/v1/metrics/record` **[Bắt đủ]**

Chỉ là **đo đạc/telemetry** của luồng captcha (không cần cho logic), nhưng hữu ích để **biết captcha đang ở bước nào**.

- **Body gửi** (ví dụ các mốc):
  ```json
  {"name":"event_captcha_v2","value":1,"labelValues":{"event_type":"CaptchaV2_ChallengeInitialized","application_type":"windows","action_type":"ACTION_TYPE_WEB_SIGNUP"}}
  {"name":"event_generic_hybrid","value":1,"labelValues":{"hybrid_target":"challengeDisplayed","challenge_type":"captchav2"}}
  ```
- **Response** → `200 {}`

Các `event_type` quan sát được, theo thứ tự:
`CaptchaV2_ChallengeInitialized` → `CaptchaV2_AbrLoaded` → `CaptchaV2_ChallengeDisplayed` → (**thành công**) `CaptchaV2_...Completed` / (**thất bại**) `CaptchaV2_AbrFailed`.

> Dấu hiệu rớt check human: có `CaptchaV2_AbrFailed` lặp lại và **không** có mốc `challengeCompleted`.

---

## 3. Đăng xuất — native

### `POST https://auth.roblox.com/v1/xbox-live/disconnect` **[Chỉ URL]**

Gọi khi bấm **Log Out** trong app (More → Log Out). Ngắt liên kết Xbox, sau đó app `restartLuaApp` và về trang Create Account. Quan sát thấy Set-Cookie (đổi cookie theo dõi) kèm theo.

### `POST https://auth.roblox.com/v1/logoutfromallsessionsandreauthenticate` **[Bắt đủ]**

Đăng xuất mọi phiên khác (Settings → Security → "Log Out of All Other Sessions"). Bắt được bằng ReqScope ngày 25/12 trên tài khoản đã tạo (cổng debug bật *sau* khi tạo nên không ảnh hưởng captcha).

- **Header:**
  - `Cookie: .ROBLOSECURITY=<cookie>`
  - `x-csrf-token: <token>` (lấy qua handshake CSRF ở mục 1)
  - `content-type: application/json;charset=UTF-8`
- **Body gửi:**
  ```json
  {"secureAuthenticationIntent": null}
  ```
- **Response:** `200` — body rỗng `{}`. Đăng xuất thành công, **không cần captcha** (tài khoản vừa tạo, chưa bật 2SV).

> Gọi được **chỉ bằng cookie + csrf**, không cần trình duyệt/OCR. Thay thế cho chuỗi click Settings → Security → Log Out.
> Lưu ý: tên endpoint có đuôi `andreauthenticate` — với tài khoản **đã bật 2SV**, Roblox có thể trả 403 kèm challenge, lúc đó `secureAuthenticationIntent` phải điền token re-auth. Tài khoản bulk mới tạo thì trả 200 thẳng.

### `POST https://apis.roblox.com/v2/captcha` **[Bắt đủ — không hữu ích để gọi]**

Endpoint này **không phải** để "gọi cho nhanh"; nó là bước server trả về **cấu hình PerimeterX** cho trang để tải script chống bot.

- **Body gửi:** `{"challenge_id": "us-central-<uuid>"}`
- **Response (403):** `{"appId":"PXbf8PROpW","jsClientSrc":"https://client.perimeterx.net/PXbf8PROpW/main.min.js","firstPartyEnabled":false,"vid":"...","uuid":"...","hostUrl":"https://collector-PXbf8PROpW.perimeterx.net","blockScript":"https://captcha.px-cdn.net/...","altBlockScript":"https://captcha.px-cloud.net/..."}`
- Gọi thẳng chỉ nhận lại config bot-detection — **không sinh token, không bỏ qua được gì**. Các mã 403 `/v2/captcha` lúc 21:23 trong log là **signup đang rớt captcha vì cổng debug bật** (đúng lại kết luận: debug làm rớt check human).

---

## 4. Xác thực cookie — gọi API trực tiếp

### `GET https://users.roblox.com/v1/users/authenticated` **[Chuẩn, chưa bắt trong log này]**

Dùng để kiểm tra một cookie `.ROBLOSECURITY` thuộc tài khoản nào.

- **Header:** `Cookie: .ROBLOSECURITY=<giá trị cookie>`
- **Response (chuẩn Roblox):**
  ```json
  {"id": 12290041553, "name": "<username>", "displayName": "<tên hiển thị>"}
  ```
- Cookie sai/hết hạn → `401 {"errors":[{"code":0,"message":"Authorization has been denied for this request."}]}`

> `.ROBLOSECURITY` đọc được từ WebView2 (dài ~1195 ký tự). Đây là thứ cần để gọi mọi API thay cho đăng nhập. Giữ bí mật, không commit.

---

## 5. Các API khác thấy trong log (tham khảo, [Chỉ URL])

| Endpoint | Khi nào | Mã quan sát |
|----------|---------|-------------|
| `GET users.roblox.com/v1/users/authenticated/app-launch-info` | mở app | 401 (chưa đăng nhập) / 200 |
| `GET users.roblox.com/v1/users/authenticated/roles` | sau đăng nhập | — |
| `POST apis.roblox.com/challenge-dialog-service/v1/dialogs` | luồng challenge | 401 / 200 |
| `GET apis.roblox.com/discovery-api/v2/home-page` | vào Home | — |
| `GET contacts.roblox.com/v1/user/get-tags` | Home | — |
| `GET accountsettings.roblox.com/v1/email` | Settings | — |
| `GET economy.roblox.com/v1/users/<id>/currency` | hiện Robux | 401 khi chưa auth |

---

## Tóm tắt một vòng tạo tài khoản (v3, Store)

```
1. mở app → external/login (Xbox)                         [native]
2. POST /v2/signup/linked → 403 "Challenge is required"   [native]
3. mở trang /challenge/cdn/hybrid (captcha PerimeterX)    [webview]
   - POST /v2/captcha (CSRF → PX config)                  [webview]
   - người dùng giải → redemptionToken
   - metrics: challengeDisplayed → challengeCompleted     [webview]
4. POST /v2/signup/linked (kèm redemptionToken) → 200     [native]
   → Set-Cookie .ROBLOSECURITY, rbxuid mới
5. (đăng xuất) POST /v1/logoutfromallsessionsandreauthenticate → 200  [API, cookie+csrf]
6. More → Log Out → xbox-live/disconnect → về Create Account       [native]
```

---

## Lấy cookie `.ROBLOSECURITY` ngay trên máy (không cần cổng debug, không cần BoneVN)

Bản **Microsoft Store (GDK)** chạy `RobloxPlayerBeta.exe` trong
`C:\Program Files\WindowsApps\ROBLOXCorporation.RobloxGDK_*`, và ghi dữ liệu WebView2 ra đĩa tại:

```
%LOCALAPPDATA%\Roblox\UniversalApp\WebView2\EBWebView\
  ├─ Default\Network\Cookies     (SQLite, bảng `cookies`, cột `encrypted_value`)
  └─ Local State                 (os_crypt.encrypted_key)
```

- Cookie mã hóa **AES-256-GCM**, tiền tố `v10`: `[0:3]=b"v10"`, `[3:15]=nonce (12B)`, phần còn lại = ciphertext+tag.
- Khóa AES = `Local State` → `os_crypt.encrypted_key` (base64) → bỏ 5 byte đầu `DPAPI` → **CryptUnprotectData** (DPAPI, theo tài khoản Windows hiện tại) → 32 byte.
- DB bị Roblox khóa khi đang chạy → **copy ra temp rồi đọc** (chế độ rollback journal, dữ liệu đã commit nằm trong file `Cookies` chính).
- Chromium ghi cookie xuống đĩa **trễ vài giây** → đọc có thử lại; xác thực bằng `GET users.roblox.com/v1/users/authenticated` để chắc đúng tài khoản vừa tạo.
- Phải đọc **sau khi tạo xong, TRƯỚC khi Log Out** (đăng xuất xóa `.ROBLOSECURITY` khỏi DB).

> ⚠️ Khác với cổng debug WebView2: đọc file trên đĩa **không** đụng vào tiến trình đang chạy nên **không** làm PerimeterX rớt check human.

Cài đặt trong code: `local_cookie.py` (giải mã + ghi file) và bước `("save_cookie",)` (ghi
`username:password:cookie` vào `accounts_cookies_v3.txt`). **Đã bỏ khỏi `V3_FLOW`** (2026-12-28) vì
thực tế không lấy được cookie theo cách đọc đĩa; lấy cookie dùng kịch bản v4 (`V4_FLOW`, đọc qua CDP —
bước `save_cookie_cdp`). Gói GDK trong
`%LOCALAPPDATA%\Packages\ROBLOXCorporation.RobloxGDK_*` **không** chứa file Cookies — dữ liệu
nằm ở `UniversalApp\WebView2` nói trên.
