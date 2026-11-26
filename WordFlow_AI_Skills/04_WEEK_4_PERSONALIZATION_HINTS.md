# WEEK 4 SKILL — PERSONALIZATION, HINTS, INTEGRATION

> Tuân thủ master, gate tuần 3. Thực hiện T21–T26. Giữ đúng API/data contract và không đổi luật Wordle.

## Mục tiêu
Trước mỗi ván, hệ thống tính hồ sơ lịch sử người chơi, chọn mức khó 1–5 và Hint/reward có lý do; lưu decision **trước** khi chơi; quan sát kết quả để cập nhật lịch sử cho lần tiếp theo. Nếu model chưa đủ tin cậy, fallback rule minh bạch.

## T21 — Difficulty selector
- Đầu vào: player history as-of, candidate difficulty d∈{1..5}, model_version; đầu ra: difficulty, predicted_win_probability (nếu model hợp lệ), reason, policy_version, feature_cutoff.
- Chọn mức gần `target_p_win` (ví dụ 0.65–0.80 là **tham số thử nghiệm**, không khẳng định tối ưu), kèm safety constraints: tăng/giảm tối đa 1 mức/ván, tránh từ trùng gần đây, đủ pool từ, không cố ép người chơi thua.
- Nếu mô hình không được train có nhãn Hint, **không truyền Hint như biến mô hình đã học**. Difficulty model và Hint policy độc lập ở MVP.
- Cold-start: fixed level, sau 3–5 ván dùng rule, khi đạt min history + model valid mới ML; ngưỡng cấu hình, không thay đổi âm thầm.

## T22 — Hint policy
- `reveal_letter`: mở một vị trí chưa lộ, backend chọn và trả chỉ vị trí/chữ được mở; một vị trí không mua lại. `eliminate_letters`: hiển thị một tập chữ cái không có trong đáp án và chưa bị loại, không làm thay đổi secret/feedback; nếu không còn đủ chữ, trả số thực có thể loại hoặc disable.
- Giá và thưởng cấu hình: ví dụ 1 hint có chi phí xu, xu thưởng sau ván; số xu không âm, tất cả biến động qua `wallet_transactions` trong cùng DB transaction; không phát xu khi retry game finish.
- Chính sách thưởng đơn giản theo ván hoàn thành, không thiết kế thao túng gây nghiện; nếu nghiên cứu tiếp tục chơi, chỉ đo, không tối ưu ép chơi bằng cơ chế không minh bạch.
- Khi có đủ dữ liệu Hint thật, có thể thêm model Hint trong tương lai, nhưng tuần 4 mặc định rule-based có lý do. Không tuyên bố hiệu quả nhân quả.

## T23 — Game integration
- UI hiển thị coin balance, nút Hint, trạng thái đã reveal/loại chữ, lỗi không đủ xu, loading; bảo vệ double click. Không lộ secret word trong frontend ngoài reveal được mua hợp lệ.
- Hint phải ảnh hưởng UI và trải nghiệm thực; chỉ giảm xu mà không có tác dụng là FAIL. Sau refresh, GET game phục hồi hint state.

## T24 — API, transaction, logging
- `POST /games` gọi policy, chọn solution cùng difficulty, lưu decision + model_version + feature cutoff + assignment group; **atomic** tránh 2 active games do double click.
- `POST /games/{id}/hints` yêu cầu idempotency key; validate owner/status/coins/type; wallet debit + hint row + event trong 1 transaction, rollback toàn bộ nếu lỗi.
- `POST /games/{id}/guesses` vẫn kiểm tra repeated letters, trạng thái; event sau outcome, log `next_game_started` nếu một ván mới được tạo sau ván trước; không log continuation nếu không thực sự bắt đầu ván mới.
- Không thay đổi lịch sử cũ khi policy cập nhật; version tất cả quyết định.

## T25 — Cold-start/fallback/safety
- Model không tồn tại, feature missing, prediction NaN/out-of-range, empty solution pool, timeout DB, không đủ coins, đồng thời nhiều requests: có xử lý rõ. API 409 cho xung đột trạng thái, 422 cho dữ liệu không hợp lệ, 503 cho DB outage; không nuốt lỗi.
- Rate limiting nếu công khai Internet (proxy hoặc middleware đơn giản), CORS whitelist, auth, validation. Không cho user sửa `difficulty`/`coins`/`win` bằng request body.

## T26 — Dashboard
- User: tổng số ván, win rate, recent trend, avg guesses, hints, progression difficulty, coin history; diễn giải các con số có đủ mẫu, không gọi điểm kỹ năng là chẩn đoán.
- Admin/research: users pseudonymous, game counts, feature freshness, policy assignment, quality metrics; admin auth, không public raw player data.
- Dùng API có sẵn, không query trực tiếp DB từ browser. Tối giản chart library nếu cần, không thêm dashboard framework riêng.

## Tests
- Hai người chơi có cùng win rate nhưng hành vi khác nhau → selector có thể cho decision khác khi mô hình/luật hỗ trợ; không hardcode đúng một outcome cho mọi dữ liệu.
- Repeated requests start/guess/hint/finish, coin double-spend, insufficient balance, hint after terminal, owner mismatch, missing model, zero history, no candidates, refresh restore, no secret leak, correct version log.
- Test policy with deterministic fixtures, model stub, expected difficulty boundary, predicted p threshold, fallback.

## Gate
Chạy end-to-end: player consent → nhiều ván → feature history → next-game personalization → hint purchase → outcome → profile update. Log đủ policy/feature/model version. Nếu chỉ có rule-based, ghi chính xác 'rule-based personalization' và nêu phần ML bị chặn, không đổi nhãn thành AI học Hint.

## Tích hợp mô hình huấn luyện từ ExtraJeff
- `external_player_id` của ExtraJeff không được dùng để đăng nhập WordFlow. User WordFlow mới bắt đầu cold-start, sau mỗi ván cập nhật features từ log thật cùng định nghĩa các đặc trưng giao nhau.
- Kiểm tra domain shift: dữ liệu Wordle công khai vs WordFlow tự xây dựng (từ vựng, độ khó, hints, chiến lược người chơi). Log model confidence/calibration và fallback; không giả định dự đoán trên ExtraJeff luôn chính xác với WordFlow.
- Policy Hint chỉ dựa luật rõ ràng đến khi có dữ liệu Hint thật đủ và đánh giá được; không gán công lao của ExtraJeff cho chính sách Hint.
