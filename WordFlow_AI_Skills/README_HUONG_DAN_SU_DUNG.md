# BỘ SKILL VIBE CODING — WORDFLOW AI

Bộ này dùng cho đồ án **Online AI System for Personalized Gaming Experience**, trọng tâm lịch sử người chơi, FastAPI + PostgreSQL + PySpark + scikit-learn, game Wordle tiếng Anh. 5 tuần / 2 thành viên.

## Danh sách
- `00_MASTER_SKILL.md`: luật bất biến, kiến trúc, schema, API, bảo mật, data leakage, file budget, definition of done.
- `01_WEEK_1_FOUNDATION_GAME_DATA.md`: T01–T07, dataset audit, game MVP, DB/event logs.
- `02_WEEK_2_BIG_DATA_HISTORY.md`: T08–T14, PySpark, lịch sử as-of, playtest thật.
- `03_WEEK_3_PLAYER_MODELING.md`: T15–T20, baselines, ML, ablation, inference.
- `04_WEEK_4_PERSONALIZATION_HINTS.md`: T21–T26, chọn độ khó, Hint, coins, dashboard.
- `05_WEEK_5_EXPERIMENTS_DELIVERY.md`: T27–T32, đánh giá, Spark benchmark, báo cáo/demo.

## Cách sử dụng với Codex / Cursor / Copilot Chat
1. Đưa toàn bộ thư mục skill vào **tài liệu hướng dẫn cho AI** (hoặc copy nội dung master + tuần đang làm vào prompt). Không cần copy các file skill vào source repo nếu nền tảng hỗ trợ tham chiếu trực tiếp.
2. Mỗi tuần yêu cầu AI đọc `00_MASTER_SKILL.md` và `0X_WEEK_...md`, kiểm tra repo hiện tại, trình bày `AUDIT → PLAN → IMPLEMENT → VERIFY → HANDOFF`.
3. Chỉ cho phép AI sửa file cần thiết; yêu cầu liệt kê trước file tạo/sửa; review trước thay đổi phá schema hoặc API.
4. Khi kết thúc tuần, lưu checklist và kết quả test, không chuyển tuần khi gate chưa đạt.
5. Dữ liệu công khai chỉ dùng khi thực sự tải được và điều khoản cho phép; ExtraJeff đã có thống kê sơ bộ theo người dùng nhưng chưa audit file gốc; ưu tiên làm dataset huấn luyện lịch sử **sau khi** kiểm chứng schema, chất lượng, thứ tự `Game` và giấy phép.

## Prompt mẫu dùng mỗi tuần
```
Bạn đang làm đồ án WordFlow AI. Đọc kỹ 00_MASTER_SKILL.md và skill của TUẦN [N].
Kiểm tra repository hiện tại trước khi viết code. Tuân thủ kiến trúc FastAPI + PostgreSQL + PySpark + scikit-learn.
Chỉ triển khai task thuộc tuần [N], không đổi các phần đã hoạt động, không tạo file tạm/phiên bản trùng/đầu ra không cần.
Trước tiên trả về AUDIT và PLAN kèm danh sách file sẽ tạo/sửa; sau đó triển khai và chạy kiểm thử thật.
Kết thúc bằng HANDOFF: trạng thái từng task, file changed, lệnh chạy, kết quả test, hạn chế và gate.
Không bịa dữ liệu hoặc khẳng định ExtraJeff đã qua audit. `Trial` là số lần đoán để hoàn thành cả ván (1–6 thắng, >6 thua theo tài liệu), KHÔNG phải chỉ số lượt đoán.
```

## Lưu ý kỹ thuật
- Không nên gọi toàn bộ game 'AI' chỉ vì dùng rule-based; ghi rõ giai đoạn rule vs trained ML.
- Việc gán mức độ khó từ tần suất từ là heuristic cần đánh giá thực nghiệm.
- Wordle Tweets không mặc nhiên có lịch sử từng user, ExtraJeff cần kiểm tra thật.
- Không có skill nào bảo đảm tuyệt đối không lỗi: cần review code, test và kiểm tra dữ liệu sau từng tuần.

## Thay đổi phiên bản cập nhật
- Chuyển ExtraJeff thành **ứng viên dữ liệu lịch sử ưu tiên** dựa trên thống kê người dùng đã chạy; không còn coi chỉ là nguồn tùy chọn không rõ khả năng liên kết user.
- Chốt mapping `Username,Game,Trial,processed_text/processed,target`, phân biệt public games với logs WordFlow.
- Bổ sung audit, pipeline PySpark riêng, nhãn thắng/thua, chống leakage, xử lý unicode và giới hạn dữ liệu Hint/time.
- Luôn đọc `00_MASTER_SKILL.md` trước file của tuần, chỉ sửa code có thật và không tạo bản sao dự án.

## Bổ sung bản cập nhật AUTH
Tuần 1 **bắt buộc** có đăng ký/đăng nhập username + mật khẩu, `player_id` UUID cố định, phiên có revoke và kiểm thử đăng nhập lại không mất lịch sử. Guest chỉ là tùy chọn. Xem mục **6A** trong Master Skill và **T04A/T05A** trong Week 1. Các tuần sau sử dụng định danh thật từ FastAPI auth context, tuyệt đối không tin `player_id` frontend hoặc trộn với `Username` ExtraJeff.
