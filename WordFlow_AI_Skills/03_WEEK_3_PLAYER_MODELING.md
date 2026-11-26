# WEEK 3 SKILL — PLAYER HISTORY MODELING, VALIDATION

> Tuân thủ master + kiểm tra gate tuần 2. T15–T20. Không xây deep learning hoặc AutoML nếu chưa có lý do khoa học.

## Mục tiêu và câu hỏi nghiên cứu
RQ1: lịch sử nhiều ván có dự đoán kết quả ván kế tiếp tốt hơn không dùng lịch sử/1 ván? RQ2: thêm xu hướng, thời gian, Hint có cải thiện không? Primary task: dự đoán `is_win` của ván mục tiêu khi đã biết `proposed_difficulty` và features trước ván. Nếu lớp quá ít hoặc dữ liệu không đủ, dùng baseline và báo cáo hạn chế, không bịa model tốt.

## T15 — EDA
- Chỉ dùng dữ liệu được phép; đếm players, games, distributions games/player, win/loss, difficulty, hints, duration, missing, class imbalance, source; thống kê theo thời gian và split.
- Biểu đồ ít nhưng phục vụ câu hỏi; xuất số liệu và hình vào `reports/` chỉ khi cần cho báo cáo, không tạo nhiều notebook/report trùng.
- Phân tích selection bias: người chơi tự chọn, không đại diện toàn bộ người chơi; public Wordle Tweets có bias chia sẻ kết quả.

## T16 — Baselines
- B0: global win-rate theo difficulty trên train (không dùng target/test); B1: rule-based kỹ năng từ lịch sử gần nhất; B2: Logistic Regression chỉ `games_before`, recent win-rate/avg guesses, difficulty. Có fallback prior khi n=0.
- Định nghĩa giao diện `predict_win_probability(player_features, proposed_difficulty) -> float` nằm [0,1]; tách training với inference.

## T17 — ML
- Ưu tiên scikit-learn `Pipeline(ColumnTransformer(SimpleImputer, StandardScaler cho LogisticRegression; xử lý khác phù hợp RF), estimator)`; thử Logistic Regression và Random Forest. Không train một model/player khi dữ liệu quá ít; một mô hình chung dùng lịch sử cá nhân làm feature.
- Fixed seed=42; chỉ fit preprocessing trên train; hyperparameter tuning trên validation, không xem test nhiều lần; tránh `player_id`, `target_game_id`, `solution_word`, timestamp raw làm feature nếu gây memorization/leakage. `difficulty` là biến can thiệp đầu vào, có thể thử các giá trị 1–5.
- Model artifact lưu duy nhất version được chọn trong ignored `models/artifacts/`, kèm JSON metadata (`version`, `feature_schema`, `train_cutoff`, metrics, dataset fingerprint, seed). Không lưu 20 bản model vô ích. Không deserialize pickle/joblib từ nguồn không tin cậy.

## T18 — Evaluation
- Primary: Log Loss + Brier score (xác suất cần calibrated); ROC-AUC nếu có cả 2 lớp; F1/accuracy phụ; reliability plot/calibration curve nếu đủ dữ liệu; confusion matrix tại threshold đã chốt validation.
- So sánh trên **cùng test set**, cùng features cutoff. Không claim uplift nếu sai số cao/mẫu nhỏ. Báo cáo confidence interval bootstrap theo player nếu đủ người chơi; không bootstrap theo từng ván độc lập khi ván cùng player tương quan.
- Calibration: nếu áp dụng CalibratedClassifierCV, chỉ train/val, không fit trên test.

## T19 — Ablation lịch sử
- H0: không lịch sử (difficulty only); H1: ván gần nhất; H5/H10/H20: các cửa sổ tương ứng; H-all: feature trend/Hint/time; so sánh trên cùng tập target có đủ điều kiện hoặc công bố coverage khi thay đổi.
- Không dùng ván tương lai. Đo tradeoff performance và coverage/cold-start; kết luận thận trọng.

## T20 — Inference service
- Service đọc feature snapshot mới nhất `as_of <= new_game.started_at`; tốt hơn tính lại từ DB transactional cho real-time với công thức khớp ETL (unit test parity), rồi dùng batch để huấn luyện/đối chiếu.
- Endpoint `GET /api/v1/me/profile` chỉ trả chỉ số người dùng sở hữu, không trả raw model object; có thể thêm internal prediction service gọi từ create game, không public training endpoint.
- Model unavailable/schema mismatch → fallback rule; ghi `model_version='fallback'`, reason; không crash game.

## Test bắt buộc
- Pipeline fit chỉ train; no leakage: thay outcome tương lai không đổi features trước đó; train/test nonoverlap; player ID không trong X; deterministic seed; prediction in [0,1]; missing/cold-start; schema mismatch; model load failure; model serving parity.
- Performance: thời gian inference đo thực; không tuyên bố latency khi chưa đo. API vẫn chơi được khi ML service lỗi.

## Gate và bàn giao
Có baseline, 1–2 model đã train bằng dữ liệu thật hợp lệ **nếu đủ dữ liệu**; báo cáo metrics test thật, ablation lịch sử, fallback vận hành; nếu không đủ, ghi rõ `BLOCKED: insufficient real labels`, triển khai baseline rule và lên kế hoạch bổ sung. Không chế tạo kết quả hay thay bằng synthetic không công bố.

## ExtraJeff-first modeling (cập nhật)
- Dataset ưu tiên sau audit: `public_player_history_features`, có `Username` định danh và nhiều `Game` trên một người; số liệu sơ bộ 977.510 người/6.877.046 cặp người-ván **chỉ dùng để lập kế hoạch**, metrics thực tế lấy từ pipeline.
- Nhãn chính: `is_win` từ `Trial` (1–6 thắng, >6 thua theo mô tả nguồn và sau validation). Nhãn phụ: `trial_on_win`; không train hồi quy Trial trên sentinel thua như thể số lượt đoán.
- So sánh công bằng: M0 global prior; M1 only candidate word difficulty (nếu xác thực); M2 last-game; M3 rolling history 5/10/20; M4 history + word features. Chỉ dùng features có trong ExtraJeff; Hint/time được đánh giá riêng trên WordFlow logs.
- Chống leakage: không dùng `Trial`, `processed_text` của target game; không dùng `target` trực tiếp làm ID học thuộc. Nếu tính word frequency/difficulty từ toàn bộ từ điển ngoài, đảm bảo đặc trưng có sẵn trước dự đoán. Nếu `Game` chưa được xác nhận là thứ tự, dừng mọi tuyên bố forecasting temporal và ghi giới hạn.
- Dùng sample hoặc Spark ML nếu training không vừa RAM; tuyệt đối không `.toPandas()` 6,88 triệu dòng. Báo cáo coverage nhóm >=2/5/10/20, class balance, generalization across players và uncertainty.
- Mô hình học xác suất thắng chưa đồng nghĩa chứng minh policy tăng retention; muốn kiểm chứng tác động cá nhân hóa phải có experiment WordFlow thật.
