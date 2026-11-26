# WEEK 2 SKILL — PYSPARK, HISTORY, REAL PLAYER DATA

> Đọc `00_MASTER_SKILL.md`, kiểm tra gate Week 1; không đổi API/schema tùy tiện. Thực hiện T08–T14.

## Mục tiêu
Xây dựng đường đi dữ liệu giao dịch → raw export → PySpark cleaning → **player-game features as-of** → dữ liệu train/test; tổ chức thu thập người chơi thật. Dữ liệu mô phỏng tách hoàn toàn.

## T08 — Audit log và chất lượng
- Kiểm tra foreign key, uniqueness, timezone UTC, duplicate events, game thiếu terminal status, guesses sau kết thúc, negative elapsed, hint cost không cân ví, word invalid.
- Có báo cáo kiểm tra (stdout + bảng tổng hợp hoặc file báo cáo chính thức nếu cần), không tự sửa/xóa raw; invalid rows chuyển quarantine partition có reason nếu có dữ liệu thực, hoặc report count khi nhỏ.
- Event schema version; định nghĩa game session; không gán abandoned chỉ vì chưa thấy game kết thúc nếu chưa hết cửa sổ timeout.

## T09 — PySpark ETL
- Tạo **một entrypoint** `pipelines/build_features.py` (hoặc module phù hợp repo), tham số `--input`, `--output`, `--as-of`, `--source real|synthetic`, `--mode train|latest`; SparkSession local; schema tường minh, không infer toàn bộ khi có schema ổn định.
- Input ưu tiên Parquet export từ Postgres; dùng một exporter tối thiểu nếu cần; tránh thêm Kafka, streaming, S3.
- Deduplicate theo event/game ID và deterministic tie-break; chuẩn hóa timestamps UTC, lowercase words, validate domain; join theo keys, không cross join; không collect toàn bộ logs lên driver; partition Parquet hợp lý (không hàng nghìn file nhỏ).
- Có thể chạy incremental sau này nhưng tuần 2 chỉ cần batch idempotent; chạy 2 lần cùng input không tạo dòng nhân đôi.

## T10 — Tạo lịch sử theo từng ván
- Một dòng cho mỗi `(player_id, target_game_id)`; window `PARTITION BY player_id ORDER BY started_at, game_id`, tính **chỉ từ những game kết thúc trước `target_game.started_at`**. Dùng Spark window with `rowsBetween(-N,-1)` nếu các dòng là các ván đủ điều kiện; nếu có active/cancelled phải định nghĩa trước cách lọc.
- Trường: `games_before`, `wins_last_5/10/20`, `win_rate_last_5/10/20`, `avg_guesses_last_5/10/20`, `avg_duration_ms_last_5/10/20`, `hint_rate_last_5/10/20`, `recent_difficulty`, `streak`, `trend`, `feature_cutoff_at`, `target_started_at`, `target_is_win`, `source`, `feature_schema_version`.
- `avg_guesses` chỉ trên ván hoàn thành hoặc nêu rõ xử lý loss; tránh trộn `null` thành 0. `win_rate` có `n` và null/missing flag khi chưa có đủ lịch sử; cold-start được ghi rõ.
- Chống leakage do thứ tự đồng thời: ván A kết thúc sau khi ván B bắt đầu thì A không được nằm trong history B, kể cả A có `started_at` sớm hơn. **Ưu tiên join theo `ended_at < target_started_at`**, hoặc quy tắc một active game đảm bảo thứ tự; test case này bắt buộc.

## T11 — Feature contract và sanity checks
- TV2 đối chiếu feature code với spec Week 1, kiểm tra giá trị min/max, dữ liệu thiếu, drift theo difficulty, nhãn `is_win` được lấy từ target nhưng không lẫn vào features.
- Không dùng `guess_word`, feedback, hint_used **của target game** làm feature cho dự đoán trước ván. Nếu phân tích 'dự đoán giữa ván', phải đặt tên task khác và pipeline riêng (ngoài MVP).

## T12 — Split nghiên cứu
- Train/validation/test theo cutoff thời gian trên `target_started_at`, ví dụ 60/20/20 theo thời gian **tùy kích thước thực tế**, không tự giả kết quả. Fit scaler/imputer trên train only ở tuần 3.
- Nếu đánh giá người chơi mới: tạo một split group holdout theo `player_id` bổ sung, không thay thế temporal split. Tránh cùng game lặp ở nhiều split.
- Dùng lịch sử trước ván cho feature, nhưng không cho label của test tác động đến việc train. Nếu dùng public dataset không có stable player ID, không giả lập history theo người.

## T13 — Synthetic benchmark
- Tạo **một script deterministic** `pipelines/generate_synthetic.py` với `--players`, `--games-per-player`, `--seed`, `--output`, `--format parquet`; synthetic IDs namespace riêng (`syn_...`) và `source='synthetic'`.
- Synthetic có quy luật hợp lệ (6 guesses max, status logic, thời gian tăng, Hint cost), đủ lớn để thử 10k/100k/1m events tùy máy; không đưa synthetic vào bảng đánh giá mô hình real nếu chưa được chỉ định rõ.
- Không commit output nặng; không tạo nhiều bản dataset không dùng.

## T14 — Real playtest
- Thiết kế hướng dẫn consent ngắn, thu tình nguyện, không thu thông tin định danh trực tiếp; mục tiêu vận hành ban đầu ~20–50 người chơi, mỗi người nhiều ván nếu khả thi, **không ghi đây là số đã đạt**.
- Mỗi người dùng một token bền qua các phiên để liên kết lịch sử; hỗ trợ export/xóa dữ liệu theo player theo chính sách nghiên cứu. Không yêu cầu người chơi cung cấp tài khoản xã hội.
- Theo dõi số người thật, số ván/người, số người có >=5 và >=10 ván, thời gian quan sát; không báo cáo tổng event thay cho số người chơi.

## Tests/gates
- Unit test features với fixture 2–3 người, 10–20 ván, outcome biết trước; kiểm tra cửa sổ 5/10/20, không dùng tương lai, tie-break đồng thời, game unfinished, cold-start, null handling, source isolation.
- Chạy pipeline hai lần, so sánh checksum/row count; benchmark local bằng số đo thực; thử trên dữ liệu real nếu đã có.
- Gate: `player_game_features` tái tạo được, kiểm tra leakage pass, real data thu được hoặc có kế hoạch và blocker minh bạch; dữ liệu synthetic riêng biệt.

## File budget / báo cáo bàn giao
Chỉ thêm module pipeline/export/generator nếu cần, test, cấu hình; không tạo Spark cluster, Airflow, Kafka, notebook copy, HTML reports vô hạn. Báo cáo số rows và users thật, invalid/duplicate, dataset decisions, sample feature đã ẩn danh, lệnh chạy, test pass/fail, file changed.

## T08E–T12E — Pipeline riêng cho ExtraJeff (bắt buộc nếu audit ACCEPT/CONDITIONAL)
1. Đọc CSV bằng PySpark, chỉ định schema và xử lý encoding UTF-8; không dùng pandas để nạp toàn bộ 6,88 triệu cặp. Chuẩn hóa `processed`/`processed_text` thành `feedback_raw`; giữ nguyên `Trial` thô để audit.
2. Validate `Username`, `Game`, `Trial`, `target`; tính `is_win` theo quy ước tài liệu chỉ với bản ghi hợp lệ. `Trial` **không** là một row per guess. Nếu phản hồi chứa nhiều hàng emoji, parse thành mảng `feedback_rows` (5 token/hàng) chỉ khi kiểm tra được Unicode/format; invalid → quarantine bằng cờ trạng thái trong cùng dataset, không tự bịa lượt đoán.
3. Kiểm tra trùng `(Username,Game)` và xung đột `Trial`/`target`; không dedup bằng `dropDuplicates` tùy tiện. Dùng quy tắc xác định và ghi số bản ghi bị loại.
4. Tạo bảng `public_player_game` (một hàng/một user-game) và `public_player_history_features` (một hàng/một target game). Feature rolling chỉ lấy các game **trước** target theo thứ tự đã kiểm chứng; nếu thứ tự Game chưa được chứng minh, ghi rõ giả định và không gọi là chronological ground truth. `Trial` của target chỉ dùng làm label, không dùng làm feature.
5. Features khả dụng: `games_before`, `win_rate_last_5/10/20`, `avg_trial_on_wins_last_5/10/20`, `loss_streak`, `recent_success_trend`, `prior_target_frequency/difficulty` nếu đã join nguồn từ vựng đáng tin. Không tự tạo `elapsed_ms`, `hint_rate`, `coins`, `abandon` cho ExtraJeff. Các feature này chỉ có ở real WordFlow logs.
6. Định nghĩa nhãn: `target_is_win` và `target_trial_on_win` (null khi thua), không biến `Trial>6` thành số lần đoán hợp lệ. Phân biệt supervised outcome prediction với chính sách chọn độ khó; `target`/difficulty của ván dự đoán là thuộc tính câu đố có thể biết trước, nhưng không được để lộ trực tiếp đáp án qua feature high-cardinality.
7. Xuất **một** bản Parquet cleaned và **một** bản Parquet features theo version; raw giữ bất biến, file nặng nằm ngoài git. Benchmark số row/s, memory, thời gian thực, không bịa kết quả.
8. Tests bắt buộc: player 1 ván, player nhiều ván, Trial=1/6/7/null/0, emoji hợp lệ/lỗi, target 5/6 chữ, duplicate mâu thuẫn, history không chứa chính ván mục tiêu, split không rò nhãn.
