# WEEK 5 SKILL — EXPERIMENTS, BENCHMARK, REPORT, DEMO

> Tuân thủ master; thực hiện T27–T32. Không chạy nghiên cứu giả hoặc sửa số liệu thủ công.

## Mục tiêunotepad .\pipelines\train_baseline.py
Đưa ra bằng chứng kiểm chứng được cho (1) xử lý lịch sử, (2) mô hình dự đoán, (3) chính sách cá nhân hóa, (4) khả năng mở rộng PySpark; hoàn thiện báo cáo và demo tái lập.

## T27 — So sánh chính sách
- 3 policies: `fixed_difficulty`, `rule_based_DDA`, `history_based_AI`; tất cả có policy version, decision logs và được thử trong điều kiện so sánh hợp lý.
- Nếu có thể thực hiện phân nhóm A/B người chơi thật: randomize **theo player** (không theo ván nếu tránh crossover), ghi assignment trước ván, đồng nhất reward/UI/word pools, công bố số mẫu và thời gian.
- Nếu không đủ mẫu A/B, báo cáo **offline descriptive/predictive**; không gán nhãn 'AI tăng retention X%' hay khẳng định tác động nhân quả.
- Offline replay chỉ hợp lệ khi có logging policy propensities và overlap cần thiết; nếu không có, chỉ làm phân tích mô tả và so sánh dự đoán, không giả counterfactual.

## T28 — Các chỉ số người chơi
- Win rate, average guesses trên ván thắng, completion time, hint use, frustration proxy định nghĩa trước (thua liên tiếp/abandon), continuation `next_game_started_within_24h` có xử lý censoring; session length nếu log đủ.
- Báo cáo sample size theo players/games, mean/median, CI nếu phù hợp; so sánh theo skill strata, cold-start vs experienced, chính sách. Nếu dữ liệu ít, trình bày uncertainty rõ ràng.
- Đánh giá Hint là quan sát, có self-selection bias; chỉ claim causal nếu randomized experiment có đủ điều kiện.

## T29 — Big Data benchmark
- Dùng `generate_synthetic.py` tuần 2, quy mô tối thiểu 3 mốc tùy RAM (ví dụ 10k,100k,1m events **nếu máy chịu được**). Cùng schema, `source='synthetic'`.
- Chạy ETL PySpark nhiều lần, ghi runtime, input rows, output rows, peak memory nếu đo được, cấu hình Spark/local cores, số partitions, máy/OS; tách cold-start vs warmed nếu khác. Không tuyên bố distributed cluster khi chỉ chạy Spark local.
- Đánh giá tính đúng trước tốc độ: checksum, row counts, duplicates, leakage test; không chỉ chụp hình log Spark.

## T30 — QA, reproducibility, privacy
- Clean install theo README trên môi trường mới; migration upgrade, import dictionary, start API/frontend, tạo player, chơi, Hint, ETL, train/infer, dashboard, benchmark; chạy pytest đầy đủ.
- Kiểm tra API security, token ownership, no solution leakage, no PII, consent, dữ liệu demo ẩn danh, `.env` không commit, raw logs không commit.
- Xác nhận `git status` không chứa file sinh tự động, artifact nặng, notebook rác; không xóa dữ liệu thật để 'dọn'. Nếu cleanup, chỉ xóa artifacts đã xác minh không cần và không được track.

## T31 — Báo cáo khoa học
Bố cục: (1) bối cảnh/bài toán và mục tiêu, (2) nghiên cứu liên quan có DOI/URL xác minh, (3) khoảng trống và đóng góp giới hạn, (4) kiến trúc FastAPI/Postgres/PySpark/ML, (5) datasets và quyền sử dụng + bảng đánh giá ExtraJeff, (6) schema/ETL/feature leakage, (7) baselines/models/policy, (8) experimental design, (9) results thật, (10) threats to validity/ethics, (11) kết luận và hướng phát triển. Hình và bảng phải có nguồn, đơn vị và cách tính.
- Phân biệt Wordle Tweets (công khai tổng hợp), word dataset (từ vựng), ExtraJeff (chỉ nếu ACCEPT), real logs, synthetic benchmark. Không gọi các bộ từ vựng là behavioral data.
- Không nhận định 'mới hoàn toàn' khi chưa survey đầy đủ; đóng góp là tích hợp/kiểm chứng trong bối cảnh cụ thể và ablation lịch sử.

## T32 — Demo, README, slide
- Demo 5–8 phút: mở game → 2 người chơi có lịch sử khác nhau → policy giải thích chọn mức khó → dùng Hint → ghi log → xem profile → chạy một bước PySpark → xem bảng kết quả ML/benchmark. Demo dùng dữ liệu demo có nguồn rõ, không gán giả thành thật.
- README: prerequisites, env vars, DB migration, import dictionary, run API/frontend, tests, export data, Spark ETL, train/evaluate, inference, benchmark, known issues. Mỗi lệnh phải chạy được.
- Slide ngắn: problem, related work, novelty, architecture, data, model, experiments, results, limitations, demo.

## Acceptance tests cuối
1. API auth và game nghiệp vụ pass; 2. DB log đầy đủ và không rò đáp án; 3. ETL deterministic và no leakage; 4. ML test set và baseline so sánh có metrics thật; 5. personalization có version/fallback; 6. Hint coins atomic; 7. benchmark Spark có số đo thật; 8. README clean-run; 9. báo cáo phân biệt dữ liệu real/public/synthetic; 10. repo gọn không file thừa.

## Kết thúc
Trả deliverable manifest (path, mô tả, người phụ trách), task T27–T32 status, lệnh tái lập, test output thật, metrics và sample size thật, blockers, hạn chế và checklist nộp bài. Không tạo video/slide/file Word nếu người dùng chưa yêu cầu định dạng đó; có thể chuẩn bị nội dung trước.

## Đánh giá riêng nguồn ExtraJeff
- Báo cáo audit thực tế đối chiếu thống kê sơ bộ người dùng: 977.510 users, 6.877.046 cặp user-game, 453.746/288.645/109.579/57.595/67.945 users ở nhóm 1/2–4/5–9/10–19/>=20 ván. Chênh lệch phải được giải thích theo quy tắc lọc.
- Có bảng chất lượng `Trial`, `processed_text`, `target`, duplicate, Game ordering, giấy phép; minh bạch các bản ghi không hợp lệ.
- Báo cáo model offline trên ExtraJeff riêng với đánh giá online/real WordFlow; không ghép metrics từ hai nguồn thành một kết luận nhân quả. Thực nghiệm ablation lịch sử phải so trên cùng nhóm có đủ history và nêu coverage.
