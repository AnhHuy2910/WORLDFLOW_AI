# Phase 8 — Browser UI Verification (Read-only)

## Kết luận môi trường

| Hạng mục | Kết quả |
| --- | --- |
| Hệ điều hành / shell | Windows, PowerShell |
| Browser binary | Microsoft Edge và Google Chrome được cài đặt |
| Browser automation runtime | NOT AVAILABLE: Node.js, Playwright, Selenium và Puppeteer không được tìm thấy trong PATH/project test files |
| Ứng dụng WordFlow local | NOT AVAILABLE: không có listener trên `127.0.0.1:8000` |
| Browser/viewport sử dụng | Không có; không mở hoặc điều khiển browser |
| Ảnh chụp màn hình | Không có |
| Database/configuration | Không kết nối database, không gọi API, không đọc `.env` |

Có các tiến trình Chrome/Edge khác đang chạy; không tiến trình nào bị điều khiển hoặc dừng. Không khởi động backend vì không có test application/database target đã được xác nhận an toàn. Không thử mở `index.html` trực tiếp vì cách đó không xác minh được API/game runtime.

## Kết quả từng trường hợp

`NOT RUN` nghĩa là expected behavior được ghi theo contract/source nhưng không được quan sát runtime trên browser. Không có trường hợp UI runtime nào được đánh dấu PASS.

| Trường hợp | Expected behavior | Actual runtime behavior | Trạng thái |
| --- | --- | --- | --- |
| Stable cluster 0 + `do_not_push_hint` | Neutral | Không quan sát được | NOT RUN |
| Stable cluster 1 + `proactive_optional_hint` | Prominent optional | Không quan sát được | NOT RUN |
| Stable cluster 2 + `keep_hint_available` | Subtle optional | Không quan sát được | NOT RUN |
| Thiếu stable cluster | Neutral fallback | Không quan sát được | NOT RUN |
| Strategy không hợp lệ | Neutral fallback | Không quan sát được | NOT RUN |
| Cluster/strategy không khớp | Neutral fallback | Không quan sát được | NOT RUN |
| Raw cluster khác stable cluster | Strategy theo stable cluster | Không quan sát được | NOT RUN |
| Active và `hint_used: false` | CTA hiển thị | Không quan sát được | NOT RUN |
| Game không active | CTA ẩn | Không quan sát được | NOT RUN |
| `hint_used: true` | CTA ẩn | Không quan sát được | NOT RUN |
| Thiếu `hint_used` hoặc status | Không tự cấp quyền; CTA ẩn | Không quan sát được | NOT RUN |
| Render game | Không tự gửi Hint API | Không quan sát network/runtime | NOT RUN |
| Nhấn Hint CTA | Chỉ mở picker vị trí | Không quan sát được | NOT RUN |
| Chưa xác nhận lựa chọn | Không gửi request | Không quan sát network/runtime | NOT RUN |
| Xác nhận vị trí người chơi chọn | Gọi endpoint Hint hiện có | Không gửi request; không có game test | NOT RUN |
| Tự chọn vị trí / giới hạn một Hint/game | Không tự chọn; backend vẫn giới hạn một Hint/game | Không quan sát được | NOT RUN |
| Desktop/mobile layout, overflow, contrast | Ba mode phân biệt, không tràn/che, chữ đọc được | Không có browser/viewport | NOT AVAILABLE |
| Keyboard focus và accessibility description | Focus rõ; prompt được mô tả khi hiện | Không có browser/screen reader | NOT AVAILABLE |
| Tiếng Anh và tiếng Việt | Copy đúng theo ngôn ngữ chọn | Không có browser runtime | NOT AVAILABLE |

## Source locations đã xác định (không phải runtime evidence)

- `frontend/hint-strategy.js:7` — utility chọn presentation bằng `decision.stable_cluster` và strategy tương ứng; metadata không khớp fallback neutral.
- `frontend/app.js:99` và `frontend/app.js:116-124` — render class/prompt và điều kiện CTA.
- `frontend/app.js:270-275` — CTA mở picker; nút xác nhận là nơi gửi request Hint.
- `frontend/index.html:19-20` — Hint button và quan hệ `aria-describedby` với prompt.
- `frontend/i18n.js:14,43` — prompt tiếng Anh và tiếng Việt.
- `frontend/style.css:28-30,42` — style mode; focus rule và mobile breakpoint có trong stylesheet, nhưng chưa được kiểm tra trực quan.

Các vị trí trên chỉ hỗ trợ đối chiếu expected behavior. Chúng không chứng minh browser đã thực thi đúng.

## Lỗi phát hiện

Không thể phân loại lỗi UI runtime vì không chạy giao diện. Không ghi nhận lỗi runtime giả định. Cần browser review để xác minh vị trí prompt, tương phản thực tế, responsive layout, keyboard behavior và screen-reader announcement.

## Giới hạn và kết luận

- Không có browser automation runtime và không có server local đang chạy.
- Không tạo account/game, không gửi Hint request, không gọi API, không truy cập PostgreSQL hoặc database khác.
- Không thay đổi source code, backend, Journey, model hay artifact.
- Không thực hiện screenshot.
- Không đánh giá hoặc suy luận hiệu quả cá nhân hóa từ người chơi thật.

**Kết luận tổng thể: PARTIAL — UI RUNTIME NOT VERIFIED.** Cần một môi trường browser/test được xác nhận an toàn và server chạy trên dữ liệu test cô lập để tiếp tục. `REAL-PLAYER EFFECTIVENESS NOT YET EVALUATED`.
