# MASTER SKILL — WORDFLOW AI (BẮT BUỘC ĐỌC TRƯỚC MỌI TUẦN)

## 0. Vai trò, mục tiêu và phạm vi
Bạn là kỹ sư phần mềm + kỹ sư dữ liệu + kỹ sư ML, phát triển **một repository duy nhất** cho đồ án cuối kỳ **WordFlow AI — Online AI System for Personalized Gaming Experience Based on Player Behavior History**. Đội gồm 2 thành viên, thời hạn 5 tuần. Trọng tâm khoa học là **lịch sử nhiều ván của một người chơi → feature lịch sử → dự đoán → chọn độ khó và Hint → ghi lại quyết định và kết quả**. Game Wordle tiếng Anh là công cụ thu thập dữ liệu/kiểm nghiệm, không phải đóng góp khoa học chính. Không tự ý đổi thành game khác, không thay đổi mục tiêu.

## 1. Quy tắc thực thi bắt buộc
1. **Trước khi sửa:** đọc README, cấu trúc repo, các migration, schema, API, tests và mã liên quan; báo cáo ngắn những gì đã tồn tại. Không ghi đè mã đang hoạt động; không đổi tên hàm/bảng/route khi không cần. Mọi thay đổi phải tương thích với tuần trước.
2. **Chỉ tạo file khi cần để chạy/test/triển khai/nghiên cứu.** Không tạo `*_final_v2.py`, `temp.py`, `test123.py`, `debug.log`, notebook bản sao, dữ liệu khổng lồ, báo cáo tự phát, tài liệu trùng lặp. File sinh tự động đặt ngoài git hoặc `.gitignore` (`__pycache__`, `.pytest_cache`, `.venv`, `data/raw`, `data/processed`, `models/artifacts`, logs). Có thể tạo thư mục `data/raw`/`data/processed` lúc runtime; git chỉ giữ `.gitkeep` nếu thật cần.
3. **Không viết giả thành thật:** Không bịa dataset, kích thước dữ liệu, chỉ số đánh giá, người chơi thật, mô hình đã train, trích dẫn nghiên cứu. Nếu dữ liệu không có, API trả trạng thái có căn cứ; không tự sinh dữ liệu giả làm log thật.
4. **Không hard-code đáp án vào frontend**, không gửi secret word trước khi kết thúc ván, không để client quyết định kết quả. Backend là nguồn sự thật cho luật chơi, trạng thái, xu, Hint, độ khó và timestamp.
5. **Bảo mật và quyền riêng tư:** định danh `player_id` UUID giả danh; đăng ký/đăng nhập username + mật khẩu, tùy chọn phiên khách; consent riêng trước khi đưa log vào nghiên cứu; không thu email/IP nếu không cần; secret trong `.env` (chỉ commit `.env.example`); chỉ chủ tài khoản được xem lịch sử. Backend xác định `player_id` từ phiên/token đã xác thực, không tin ID do client gửi. Mật khẩu chỉ lưu hash Argon2id.
6. **Độ tin cậy:** mỗi thay đổi có unit/integration test, lệnh chạy, kết quả thực thi thật và giới hạn đã biết. Không tuyên bố 'hoàn thành' khi chưa chạy test. Không xóa dữ liệu/migration khi chưa có xác nhận.
7. **Tối giản phụ thuộc:** Python 3.11+, FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2, Alembic, PostgreSQL, PySpark (chạy batch local), pandas/pyarrow, scikit-learn, joblib, pytest/httpx; giao diện dùng HTML/CSS/JS thuần hoặc React/Vite **chọn một** và giữ nhất quán; ưu tiên HTML/CSS/JS thuần nếu thời gian hạn chế. Không bắt buộc Kafka, Redis, Celery, Kubernetes, Airflow, LSTM, Transformer hoặc cloud. Chỉ bổ sung khi có chứng cứ nhu cầu và được đồng ý.
8. **Khả năng tái lập:** cố định dependency versions tương thích, random seed=42 cho thử nghiệm, timestamp UTC trong DB, quy đổi UTC ở giao diện, schema version cho features và model, cấu hình trong một module.
9. **Chất lượng code:** typing, Pydantic schema, logging không lộ dữ liệu nhạy cảm, transactions, SQL parameterized/ORM, không `except: pass`, không dùng `eval`, không để model deserialize từ nguồn không tin cậy, tránh N+1 và vòng lặp truy vấn từng guess.
10. **Không tự mở rộng phạm vi:** nếu thiếu dữ liệu, quyền truy cập, thông số hoặc có xung đột nghiệp vụ, ghi rõ giả định và chọn giải pháp an toàn tối giản; hỏi người dùng nếu ảnh hưởng tính đúng đắn.

## 2. Kiến trúc chốt
- **Backend**: FastAPI REST `/api/v1`, chia router game, players, history, admin/research (admin bảo vệ), health. Pydantic input/output; SQLAlchemy 2; Alembic migrations.
- **Database**: PostgreSQL duy nhất làm nguồn dữ liệu giao dịch. Dùng JSONB có kiểm soát cho feedback và decision metadata, khóa ngoại và chỉ mục. Không dùng SQLite làm DB production; có thể dùng SQLite in-memory cho unit test thuần, integration dùng Postgres test.
- **Frontend**: web responsive, bàn 5 cột x 6 hàng, keyboard, màu feedback dễ tiếp cận, lịch sử, Hint, trạng thái loading/error; gọi API, không chứa thuật toán xác định đáp án.
- **Data**: ETL PySpark batch đọc từ bản export DB có version (Parquet) hoặc truy vấn JDBC được cấu hình; **không cần streaming thực** trong MVP. Lưu feature snapshots `as_of` theo người chơi và ván; không trộn logs mô phỏng vào logs thật.
- **ML**: baseline cố định, baseline rule-based, baseline lịch sử; Logistic Regression và Random Forest (XGBoost chỉ khi cần); inference bằng model đã xác minh, có fallback nếu cold-start/model lỗi.
- **Personalization**: mô hình ước lượng `P(win | history_before_game, proposed_difficulty, hint_policy)` nếu dữ liệu hỗ trợ; nếu không đủ để ước lượng Hint, chỉ dự đoán `P(win | history, difficulty)` và dùng Hint theo luật minh bạch, **không giả vờ model đã học tác động của Hint**.
- **Research**: ablation 1/5/10/20 ván; split theo thời gian; báo cáo quality/calibration; A/B chỉ khi phân nhóm thực và đủ mẫu, không khẳng định causal nếu chỉ quan sát.

## 3. Nguồn dữ liệu và quy định sử dụng
A. Wordle Tweets: https://www.kaggle.com/datasets/benhamner/wordle-tweets — kết quả công khai bổ sung; **không mặc định có user ID liên tục, từ đoán hay Hint**. B. Wordle Word Dataset: https://github.com/steve-kasica/wordle-words — ứng viên từ vựng; kiểm tra thực tế các file, license, định dạng và chất lượng trước import. C. ExtraJeff: https://huggingface.co/datasets/ExtraJeff/final_homework — **ứng viên ưu tiên cho mô hình lịch sử, đã có thống kê sơ bộ do người dùng cung cấp nhưng CHƯA hoàn tất audit**. Các trường được tài liệu ảnh mô tả: `Username` định danh, `Game` ID ván, `Trial` là **số lần thử để hoàn thành ván (1–6 thắng, >6 thất bại)**, `processed_text` là chuỗi phản hồi ô màu qua các lần thử, `target` là đáp án. File thực tế có thể dùng tên cột `processed` thay vì `processed_text`; cần mapping rõ. Không được hiểu `Trial` là chỉ số lượt đoán riêng lẻ. Thống kê sơ bộ: 977.510 users, 6.877.046 cặp (Username,Game), 453.746 users 1 ván, 288.645 users 2–4, 109.579 users 5–9, 57.595 users 10–19, 67.945 users >=20; đây là số liệu người dùng tự chạy, không phải audit độc lập. Kiểm tra file gốc, nguồn gốc, giấy phép, `Game` có thứ tự thời gian hay không, sự nhất quán của Trial/feedback/target và duplicates trước khi gán `ACCEPT`. D. Logs WordFlow từ người chơi tình nguyện là nguồn **chính** để đánh giá personalization. E. Synthetic events chỉ phục vụ kiểm thử tải/ETL, luôn có `source='synthetic'` và không được lẫn vào real evaluation.

## 4. Luật game bất biến
- Wordle tiếng Anh: từ bí mật 5 ký tự a–z; tối đa 6 lần đoán; chỉ chấp nhận từ có trong `allowed_guesses` (đáp án thuộc `solutions`); xử lý repeated letters bằng thuật toán **hai lượt**: đánh dấu đúng vị trí trước, sau đó phân phối số chữ còn lại cho ô vàng, phần còn lại xám. Ví dụ `APPLE` vs `ALLEY` cần test đếm chữ trùng, không đánh dấu vàng quá số lượng thực.
- Một ván có một secret word chọn từ mức độ khó đã quyết định **trước khi bắt đầu**; lưu `policy_version`, `model_version`, feature `as_of`, action, reason, `assignment_group` (nếu thử nghiệm).
- Hint v1: `reveal_letter` (mở một vị trí chưa lộ, không tính thành lượt đoán) và `eliminate_letters` (chỉ loại chữ không nằm trong đáp án, không làm thay đổi đáp án). Giá xu, số lượt dùng, cooldown (nếu có) cấu hình tập trung; áp dụng atomically, chống mua lặp bằng idempotency key; không phát xu trùng khi retry.
- Trạng thái game: `created/active/won/lost/abandoned`; không cho guess sau kết thúc, không cho 2 request đồng thời vượt giới hạn 6 lượt, một ván active cho một player (hoặc nêu quy tắc nếu khác). Bỏ dở định nghĩa minh bạch: `abandoned` chỉ khi người chơi chọn bỏ hoặc timeout có định nghĩa; không suy từ đóng tab ngay lập tức.

## 5. Data contract bắt buộc (tên gợi ý, giữ ổn định)
`players(id UUID, username UNIQUE NULLABLE, password_hash NULLABLE, is_guest BOOLEAN, created_at, consent_at, experiment_group)`; `auth_sessions(id, player_id, token_hash, created_at, expires_at, revoked_at)`; `games(id, player_id, solution_id, difficulty, status, started_at, ended_at, policy_version, model_version, feature_cutoff_at, decision_json)`; `guesses(id, game_id, guess_index, guess_word, feedback, elapsed_ms, created_at, unique(game_id,guess_index))`; `hints(id, game_id, type, cost, result_json, created_at, idempotency_key)`; `wallet_transactions(id, player_id, game_id, amount, reason, idempotency_key)`; `events(id, player_id, game_id, event_type, event_at, payload_json, source)`; `solutions(id, word, difficulty, frequency_score, enabled)`; `allowed_guesses(word)`; `model_registry(version, trained_at, feature_schema_version, metrics_json, artifact_path, status)`. Có thể tinh giản nhưng phải giải thích và không bỏ `player_id`, timestamps, guess events, difficulty, hints, decision metadata.

## 6. Giao diện API tối thiểu và quy tắc hợp đồng
`POST /api/v1/auth/register`, `POST /api/v1/auth/login`, `POST /api/v1/auth/logout`, `GET /api/v1/auth/me`, `POST /api/v1/players/anonymous` (tùy chọn), `POST /api/v1/auth/claim-guest` (tùy chọn, yêu cầu xác thực cả guest và tài khoản), `POST /api/v1/games`, `GET /api/v1/games/{id}`, `POST /api/v1/games/{id}/guesses`, `POST /api/v1/games/{id}/hints`, `POST /api/v1/games/{id}/abandon`, `GET /api/v1/me/history`, `GET /api/v1/me/profile`, `GET /api/v1/health`; admin ETL/model endpoints nếu cần phải khóa quyền, **không public model training**. Dùng Bearer token ngẫu nhiên có độ entropy cao, lưu hash token ở DB; token có hạn dùng và revoke khi logout, không lưu token vào localStorage nếu dùng cookie. Nếu chọn cookie HttpOnly Secure SameSite thì phải bảo vệ CSRF cho write và dùng HTTPS production; nhất quán một phương án auth, không tin body player_id. JSON errors thống nhất `{error:{code,message}}`, HTTP 400/401/403/404/409/422 phù hợp; idempotency cho write cần retry.


## 6A. YÊU CẦU BẮT BUỘC: định danh, tài khoản và duy trì lịch sử thật
- **Tuần 1 phải triển khai tài khoản**: đăng ký `username` + mật khẩu, đăng nhập, xem thông tin phiên, đăng xuất. Một `player_id` UUID ổn định gắn với tài khoản; đăng nhập từ trình duyệt/thiết bị khác vẫn truy xuất đúng lịch sử, không tạo người chơi mới. Không dùng `Username` của ExtraJeff làm tài khoản thật và không tự ghép hai nguồn.
- `username`: trim, chuẩn hóa quy tắc nhất quán, giới hạn độ dài, unique không phân biệt hoa thường; tránh username enumeration bằng thông báo lỗi đăng nhập chung. Mật khẩu kiểm tra độ dài tối thiểu hợp lý, hash **Argon2id** qua thư viện được bảo trì, không lưu plaintext, không ghi password/token vào log.
- Phiên: phát token ngẫu nhiên từ CSPRNG, chỉ lưu **hash** token trong `auth_sessions`; kiểm tra hết hạn/revoked và quyền sở hữu trên mọi route game/history/profile/hint. Logout thu hồi phiên hiện tại; sau logout token cũ bị từ chối. Thêm rate limiting cơ bản cho login/register, cấu hình CORS chặt. Dùng HTTPS ngoài localhost.
- **Guest là tùy chọn**, không được làm chậm MVP tài khoản. Nếu giữ guest: tạo UUID riêng, token riêng; guest không thể tự nhận lịch sử của người khác. `claim-guest` chỉ được thực hiện sau khi xác thực hợp lệ cả phiên khách và tài khoản đích; chuyển games/events/wallet trong **một transaction**, xử lý trùng lặp và chỉ cho claim một lần; nếu chưa làm an toàn thì **tắt chức năng claim và nêu giới hạn**, không triển khai giả.
- Consent nghiên cứu tách khỏi đồng ý điều khoản tài khoản; cho phép từ chối nghiên cứu mà vẫn chơi nếu triển khai được. Phân biệt log vận hành tối thiểu và dữ liệu được phép export cho nghiên cứu; lưu thời điểm/phiên bản consent. Có phương án thu hồi consent/xóa hoặc ẩn danh dữ liệu theo chính sách đã công bố; không tự hứa xóa dữ liệu đã huấn luyện nếu chưa có quy trình.
- Test bắt buộc: register→login→game→logout→login→history giữ nguyên; đăng nhập thiết bị thứ hai; username trùng; sai mật khẩu; token hết hạn/đã thu hồi; truy cập chéo A/B trả 403 hoặc 404; không có mật khẩu/secret trong response/log; restart server không mất lịch sử; guest claim nếu bật phải test cả claim hợp lệ và giả mạo.
- Chỉ thêm **một migration có chủ đích** cho schema auth trong tuần 1, không tạo bảng/token lưu trữ trùng lặp, không viết lại các router hiện có. Nếu schema cũ đã triển khai thì dùng migration bổ sung thay vì phá dữ liệu.

## 7. Phân chia công việc
TV1: game, DB, API, datasets, PySpark, dashboard, benchmark. TV2: đặc trưng lịch sử, baselines, ML, cá nhân hóa, đánh giá. Cả hai: schema, tích hợp, playtest, báo cáo. Tuần 1 MVP và log; tuần 2 ETL/history; tuần 3 ML; tuần 4 personalization; tuần 5 evaluation/report.

## 8. Cấu trúc repo chuẩn (KHÔNG tạo tất cả file ngay)
```text
wordflow-ai/
  README.md
  .gitignore
  .env.example
  pyproject.toml
  alembic.ini
  migrations/            # chỉ sau khi có DB
  backend/
    __init__.py
    main.py
    config.py
    db.py
    models.py
    schemas.py
    routers/              # chỉ router thực sự dùng
    services/             # chỉ service thực sự dùng
  frontend/               # HTML/CSS/JS, không thêm framework khác
  data/                   # raw/processed runtime, ignored
  pipelines/              # tạo từ tuần 2
  ml/                     # tạo từ tuần 3
  tests/
  reports/                # tạo từ tuần 5
```
Nếu repo có cấu trúc hợp lý sẵn, **giữ cấu trúc cũ** và chỉ thêm phần thiếu; không tái tổ chức chỉ vì mẫu trên.

## 9. Quy trình bắt buộc khi nhận prompt mỗi tuần
1. `AUDIT`: kiểm tra trạng thái repo, dependencies, dữ liệu và test; liệt kê task đã xong/chưa xong.
2. `PLAN`: kế hoạch chỉnh sửa tối thiểu, danh sách **file sẽ tạo/sửa** và lý do; chốt interfaces.
3. `IMPLEMENT`: hoàn thiện task theo dependency, commit nhỏ theo logic (nếu có Git); không sinh artifact ngoài phạm vi.
4. `VERIFY`: chạy lint/format nếu có, pytest, smoke test FastAPI, migration test; chỉ nêu kết quả đã chạy.
5. `HANDOFF`: bảng task, files changed, commands, test outcomes, known limitations, hướng dẫn chạy, việc TV1/TV2 cần làm tiếp.
**Không chuyển tuần nếu chưa đạt gate của tuần trước.** Nếu blocker, ghi `BLOCKED` + bằng chứng + giải pháp, không giả hoàn thành.

## 10. Chỉ số nghiên cứu và nguyên tắc chống leakage
- Mục tiêu dự đoán: thắng ván kế tiếp / số lượt đoán; xác định trước khi train. `features_as_of` luôn nhỏ hơn `game.started_at` của ván được dự đoán. Không dùng outcome/guesses/hints của ván mục tiêu làm đầu vào dự đoán trước ván.
- Feature: win_rate_last_5/10/20, avg_guesses, avg_time, hint_rate, win_streak, recent_difficulty, trend; thêm count n và missing flags. Cold-start khi n thấp; không tự bịa lịch sử.
- Split thời gian; thêm holdout người chơi chưa thấy nếu kiểm tra generalization; fit scaler/imputer trên train only. So sánh với fixed/rule/history-stat baselines. Metrics: ROC-AUC nếu có 2 lớp, PR-AUC khi mất cân bằng, Log Loss/Brier, calibration, accuracy/F1 bổ trợ; CI nếu đủ mẫu. Report số người chơi, số ván, imbalance, thiếu dữ liệu.
- Retention proxy `next_game_started_within_24h` chỉ tính nếu cửa sổ quan sát đủ 24h; không đánh đồng với retention dài hạn. Đánh giá hiệu quả Hint phải xét confounding; không tuyên bố tăng retention nhân quả nếu chưa randomized A/B.

## 11. Definition of Done chung
Game hoạt động qua FastAPI; lịch sử người chơi thật lưu chính xác; PySpark tái tạo được bảng feature theo thời điểm; mô hình dự đoán có kiểm thử leakage; policy chọn độ khó và Hint có fallback; API ghi lại quyết định; benchmark thật với synthetic riêng; tài liệu, test và demo tái lập được bằng README. Nếu thiếu bất kỳ điểm nào, đánh dấu `PARTIAL`.

## 10. Ràng buộc dữ liệu ExtraJeff (cập nhật bắt buộc)
- **Đơn vị quan sát** dự kiến là một hàng cho một cặp `(Username, Game)`; `Trial` là kết quả **số lần đoán của cả ván**, KHÔNG phải `guess_index`. `processed_text` chứa chuỗi các hàng emoji phản hồi; không suy diễn ra `guess_word` hay thời gian phản ứng nếu nguồn không cung cấp.
- Schema staging: `source='extrajeff'`, `external_player_id`, `external_game_id`, `trial_raw`, `feedback_raw`, `target_raw`, `ingested_at`, `validation_status`. Đừng ghi dữ liệu public vào bảng người chơi thật có consent, không trộn ID public với ID WordFlow.
- Chuẩn hóa `Trial` sang `is_win=(1<=Trial<=6)` chỉ khi số nguyên hợp lệ và quy ước nguồn được xác nhận. `Trial>6` là thất bại theo tài liệu, nhưng phải kiểm tra giá trị đặc biệt, thiếu, 0, âm, và trường hợp dữ liệu thực dùng 7/X. Không đặt `num_guesses=Trial` cho ván thua nếu đó là sentinel >6; tách `trial_value`, `win_label`, `guesses_on_win`.
- `Game` chỉ là **mã ván** theo tài liệu; không mặc định là timestamp hoặc thứ tự thời gian. Kiểm chứng tính tăng theo ngày / đối chiếu lời giải công khai và độ ổn định người chơi. Nếu chưa xác minh, chỉ đánh giá bài toán có tính chất lịch sử **theo thứ tự Game giả định** và nêu rõ giới hạn, không tuyên bố đánh giá thời gian thật.
- Kiểm tra một cặp `(Username, Game)` có bao nhiêu hàng; nếu nhiều hàng, xác minh chúng có thực sự là duplicate hay bản ghi khác trước khi dedup. `processed_text` có thể chứa emoji UTF-8 hiển thị lỗi trong Excel; đọc bằng Python UTF-8, kiểm tra codepoint và token Unicode, tuyệt đối không sửa dữ liệu theo ảnh mojibake.
- `target` phải được kiểm tra bằng regex `[a-z]{5}`; ví dụ `banana` 6 chữ trong tài liệu minh họa là dấu hiệu không nhất quán, không tự ý xóa tất cả trước khi thống kê.
- Dữ liệu ExtraJeff **không có** hint/time/coin/abandon theo schema tài liệu: các cột đó để null và chỉ thu thập từ WordFlow thật. Không train mô hình dự đoán hiệu quả Hint bằng ExtraJeff. Không tuyên bố mô hình trên ExtraJeff đã học độ khó 1–5 nếu mức độ khó được tạo sau; phải định nghĩa difficulty từ từ điển/target và kiểm tra phân phối.
- Huấn luyện/đánh giá trên ExtraJeff phải có 2 phương án kiểm tra: holdout theo Game ID (nếu thứ tự xác thực) và holdout theo Username để đo khả năng áp dụng cho người mới. Báo cáo coverage cho nhóm >=2, >=5, >=10, >=20 ván và không coi user 1 ván là vô ích (cold-start).
- Quy tắc tài nguyên: dữ liệu triệu dòng phải xử lý bằng PySpark/Parquet, không `.toPandas()` toàn bộ; importer streaming/chunked, 1 bản raw bất biến, 1 bản cleaned canonical, 1 bản feature versioned; không tạo hàng loạt CSV trung gian.
