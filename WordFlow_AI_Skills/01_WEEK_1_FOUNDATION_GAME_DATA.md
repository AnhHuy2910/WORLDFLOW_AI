# WEEK 1 SKILL — FOUNDATION, DATASETS, WORDFLOW MVP

> Đọc và tuân thủ `00_MASTER_SKILL.md`. Chỉ làm task T01–T07; không tự làm các tuần sau.

## Vai trò và kết quả bắt buộc
TV1: datasets, từ điển, FastAPI, PostgreSQL, frontend, event logging. TV2: feature/label spec, baseline rule, thiết kế schema và test nghiệp vụ. Cả hai thống nhất contract trước khi code. **Gate:** người chơi đăng ký/đăng nhập, có `player_id` cố định, chơi 1–6 lượt, đăng xuất rồi đăng nhập lại vẫn thấy đúng lịch sử; có log đầy đủ và test chống truy cập chéo.

## T01 — Kiểm tra dataset, không suy đoán
- Wordle Tweets: tải theo cách hợp lệ nếu được phép; ghi URL, ngày truy cập, license/terms, kích thước thật, danh sách cột, null, duplicate, khả năng liên kết `user_id`, có guess text không, có chỉ số Wordle day/score không. Chỉ import **những cột thực sự có**. Không khẳng định đây là lịch sử cá nhân nếu không chứng minh được ID và nhiều ván.
- Wordle Word Dataset: xác minh repo/file/license/encoding, trích các từ `[a-z]{5}`, lowercase, unique; tách `solutions` và `allowed_guesses`, không đưa từ lạ/viết tắt/không phù hợp vào solution pool; lưu nguồn và tiêu chí lọc.
- ExtraJeff: ưu tiên audit file CSV thật. Schema kỳ vọng `Username,Game,Trial,processed_text,target` (có thể là `processed` trong file). **Trial = tổng số lần thử của một ván; 1–6 thắng, >6 thua theo tài liệu**, không phải lượt đoán. Kiểm tra duplicate `(Username,Game)`, thống kê phân phối ván/người, missing, giá trị Trial đặc biệt, feedback emoji Unicode, độ dài target và thứ tự Game. Số liệu sơ bộ người dùng báo cáo: 977.510 người, 6.877.046 cặp người–ván; 235.119 người >=5 ván; chưa được audit độc lập. Quyết định `ACCEPT / REJECT / CONDITIONAL` có bằng chứng, giấy phép và caveat. Nếu không truy cập được, ghi UNVERIFIED và tiếp tục game, **không tạo bản sao giả**.
- Chỉ commit **metadata + script import tái chạy được**; dữ liệu lớn/raw nằm ngoài Git. Không tự tải file nếu chưa có quyền/kết nối.

## T02 — Đặc tả luật và API
- Từ 5 ký tự tiếng Anh, 6 lượt, phản hồi green/yellow/gray với repeated letters; trạng thái `active/won/lost/abandoned`.
- API tối thiểu theo master; backend kiểm tra auth và trạng thái, không lộ đáp án. Khi trả `GET game` trước khi kết thúc, không chứa `solution`, `solution_id`, hoặc từ đó suy ra đáp án.
- Chọn mức khó 1–5 ban đầu dựa vào rank/tần suất nếu có và được kiểm chứng; nếu thiếu frequency score thì dùng thứ tự curated/danh sách được công bố là heuristic, không gán nhãn 'độ khó thực nghiệm'. Mọi mức phải có đủ từ.

## T03 — Word dictionary
- Viết một importer idempotent; chống trùng, validate encoding, chữ thường, đúng 5 chữ; không dùng `random.choice` trên toàn từ hợp lệ khi chưa phân biệt `solutions`/`allowed_guesses`.
- Đáp án đã sử dụng có thể tái sử dụng khi pool hết; ưu tiên tránh lặp gần đây cho cùng player, có fallback khi pool thiếu.
- Seed không được hardcode một đáp án cố định cho mọi ván; test có thể inject deterministic seed.

## T04 — DB & event contract
- Migration đầu tiên tạo `players`, `auth_sessions`, `games`, `guesses`, `hints`, `wallet_transactions`, `events`, `solutions`, `allowed_guesses`. Dùng khóa ngoại, unique `(game_id, guess_index)`, timestamps UTC, indexes `(player_id, started_at)` và `(game_id, created_at)`.
- Events tối thiểu: `game_started`, `guess_submitted`, `game_won`, `game_lost`, `game_abandoned`, `hint_used`, `next_game_started`; event phải có `source='real'` hoặc phân loại tương đương. `guess_submitted` lưu elapsed_ms được server tính/kiểm tra giới hạn, không tin client hoàn toàn.
- Transaction atomically ghi guess + cập nhật trạng thái + event; chống duplicate request và concurrent guesses. Có `request_id` idempotency hoặc cơ chế tương đương.
- Consent nghiên cứu tách biệt với đăng ký tài khoản: có thể lưu dữ liệu vận hành cần thiết để chơi nhưng chỉ đưa dữ liệu vào pipeline nghiên cứu nếu có consent hợp lệ. Lưu consent version và timestamp.

## T05 — FastAPI + UI MVP
- FastAPI app startup, `/api/v1/health`, CORS chỉ origin cần thiết, cấu hình DB từ env, migration command.
- Endpoints **bắt buộc**: register, login, logout, auth/me; create game; get game; submit guess; abandon; my history/profile. Guest registration là **tùy chọn**. Validate body với Pydantic, HTTP errors nhất quán. Không được coi anonymous-only là hoàn thành tuần 1.
- Frontend: bàn liền mạch 5x6, keyboard, click/type, màu đúng, accessibility (không chỉ dựa màu), số lượt còn lại, kết quả, new game, màn consent. Không gửi solution xuống client.
- Hạn chế double-submit bằng disable UI và idempotency server. Sau refresh, GET game khôi phục trạng thái.

## T06 — Feature và label spec (chưa train)
- TV2 viết một contract trong README hoặc file `docs/data_contract.md` **chỉ nếu cần**: tên feature, type, công thức, nguồn cột, thời điểm được phép tính, missing/cold-start. Mẫu: `win_rate_last_5`, `avg_guesses_last_10`, `hint_rate_last_10`, `avg_elapsed_ms_last_5`, `difficulty_last_5`, `streak`, `games_before`, `feature_cutoff_at`.
- Label primary `is_win` của ván tương lai, optional `num_guesses` (loss xử lý riêng), `continued_24h` (censoring). Không sử dụng dữ liệu của chính ván target làm feature.

## T07 — Baselines không ML
- `fixed`: mức 3; `rule`: tăng một mức nếu 2–3 ván thắng dễ liên tiếp, giảm nếu thua liên tiếp, kẹp [1,5]; cold-start mức 2 hoặc 3 có cấu hình.
- Mỗi decision lưu `policy_version`, `difficulty`, `reason`, `feature_cutoff_at`. Nếu chưa có dữ liệu lịch sử, fallback fixed.

## Tests bắt buộc
- Repeated letters: ví dụ secret `APPLE`, guess `ALLEY` => `G,Y,GRAY,GRAY,GRAY`? **Không hardcode kỳ vọng từ ví dụ nếu chưa tự tính đúng**; viết bảng oracle độc lập cho các cặp lặp chữ và kiểm thử thủ công. Kiểm thử chính xác phân bổ green trước yellow, không đánh vàng thừa.
- Đăng ký username trùng, sai mật khẩu, brute-force rate limit, logout revoke token, token hết hạn, login từ thiết bị khác vẫn thấy lịch sử, tài khoản A không xem/sửa game B, không lộ hash mật khẩu trong JSON/log; restart server giữ nguyên dữ liệu.
- Guess không thuộc từ điển; sai chiều dài; chữ hoa; ván không thuộc user; đoán thứ 7; đoán sau won/lost; đồng thời 2 guesses; retry cùng request; DB rollback; không leak solution; token sai; migrate DB trống; refresh giữa ván.
- Smoke test register → login → start → guess → logout → login → history; log có đúng 1 `game_started`, đúng số guess.

## File budget và cấm tạo file
Chỉ tạo app modules thực dùng, một migration, một importer, tests liên quan, README/env example/pyproject; không tạo notebook, model artifacts, Spark pipeline, Kafka hay dashboard ở tuần này. Không copy raw dataset vào repo.

## Kết thúc tuần
Trả bảng T01–T07 `DONE/PARTIAL/BLOCKED`, file thay đổi, lệnh setup/start/test, test thực chạy, số lượng solution/allowed words **đếm thực tế**, số bản ghi dữ liệu **đếm thực tế**, quyết định ExtraJeff, vấn đề còn tồn tại. Chỉ đạt gate khi game lưu được log theo player và test pass.

### Deliverable bổ sung bắt buộc cho T01
- Một báo cáo audit **ngắn trong README hoặc `docs/data_contract.md` nếu đã tồn tại**, gồm: row count, distinct `(Username,Game)`, duplicate rate, distribution 1/2–4/5–9/10–19/20+, nulls, Trial values, sample `repr(processed_text)`, số target khác 5 chữ, giấy phép và quyết định accept.
- Tạo mapping cột nguồn → canonical; không ghi `Trial` vào bảng `guesses` của WordFlow. Dữ liệu nguồn public đi qua staging riêng, không tạo user đăng nhập giả trong PostgreSQL.

## T04A/T05A — Authentication & persistent player identity (BẮT BUỘC, tuần 1)
**Định nghĩa hoàn thành:**
1. `players.id` là UUID ổn định; `username` duy nhất, không phân biệt chữ hoa; `password_hash` Argon2id. Không lưu email nếu không cần.
2. `auth_sessions` lưu `token_hash`, hạn dùng và trạng thái revoke; chỉ trả raw token một lần khi login/register; frontend dùng phương án bảo mật được chốt trong Master Skill.
3. FastAPI routes: `POST /api/v1/auth/register`, `POST /api/v1/auth/login`, `POST /api/v1/auth/logout`, `GET /api/v1/auth/me`. `GET /api/v1/me/history` lấy player từ auth context, không từ request body.
4. Đăng nhập lại sau khi đóng trình duyệt hoặc trên thiết bị khác (với credential hợp lệ) cho ra cùng `player_id`, cùng số ván, cùng lịch sử.
5. Guest mode nếu có phải có token an toàn; liên kết guest→account chỉ khi kiểm chứng quyền sở hữu cả hai và chuyển lịch sử atomically; nếu chưa an toàn, vô hiệu hóa claim.
6. Test integration bằng PostgreSQL test DB: auth lifecycle, ownership isolation, concurrent login, expired/revoked session, duplicate username, wrong password, consent gate; test không được xóa DB thật.
7. Không sinh thêm project auth riêng, không duplicate `players` schema, không tạo `auth_v2.py`, `temp_login.py`, hoặc nhiều migration thử nghiệm. Ưu tiên chỉnh sửa modules đã có.
