# WordFlow AI — Phase 6 Final Report

## Tình trạng

Phase 6 đã thêm đường tích hợp KMeans V2 có consent và provenance gate trong gameplay. Đây **không** phải bằng chứng model có hiệu quả trên người chơi thật. Chưa có real-player inference hoặc đánh giá chất lượng trên dữ liệu thật được thực hiện trong môi trường này.

## Kiến trúc và luồng dữ liệu

KMeans V2 tại `artifacts/wordflow_personalization_v2.joblib` vẫn là model gameplay. Logistic Regression và Random Forest trong các thư mục experiment chỉ dự đoán khả năng thắng/thua; chúng không được gọi từ gameplay.

Luồng real-player mới:

1. Deployment phải khai báo `ANALYTICS_SOURCE_NAMESPACE=production`; `analytics_source_namespace` mặc định là `unknown`, nên real inference bị tắt nếu chưa cấu hình rõ.
2. Player phải là tài khoản không guest, không có `experiment_group`, và ứng dụng phải chạy với `environment=production`.
3. Game mới được backend đánh dấu `data_provenance=real` trong `decision_json`. Marker này do server tạo, không lấy từ request. `game_view()` loại marker khỏi response. Game lịch sử không được backfill marker và không đủ điều kiện real inference.
4. Trước khi truy vấn game/guess/hint để tạo feature, runtime cần coverage `product_personalization` ở trạng thái `complete` và consent history chứng minh grant hiện hành, đúng policy version, có hiệu lực và được ghi nhận không muộn hơn cutoff.
5. Chỉ lấy game có marker real tường minh, Journey mode, policy version được hỗ trợ, không có simulator marker, bắt đầu từ grant hiện hành, đã kết thúc trước cutoff và có trạng thái `won` hoặc `lost`.
6. Chỉ khi tạo được ít nhất một cửa sổ đủ 10 game mới gọi KMeans lazy service. Không đủ dữ liệu thì Journey/fallback hiện tại tiếp tục hoạt động.
7. KMeans chỉ cung cấp role và Hint strategy. Journey vẫn là nguồn quyết định difficulty.

Browser/test, synthetic, guest, experiment group khác, unknown namespace và game lịch sử thiếu marker đều bị loại khỏi real-player inference.

## Consent và thời gian

Runtime chỉ xét `purpose=product_personalization`; Research consent không được truy vấn thay thế. Coverage thiếu, `legacy_incomplete`, mốc coverage không hợp lệ, không có event, event mới nhất không phải grant `user_action`, policy version không khớp hoặc thời điểm không hợp lệ đều trả về không đủ điều kiện.

Khi withdrawal rồi re-grant, event grant mới nhất tại cutoff quyết định thời điểm bắt đầu cửa sổ. Game trước thời điểm grant đó không được dùng. Cutoff được chụp lúc bắt đầu tạo game; `ended_at`, thời điểm guess và hint đều phải không vượt cutoff/kết thúc game. Game chưa hoàn tất hoặc dữ liệu hành động bất thường bị bỏ qua.

Không có migration hoặc backfill. Tất cả game được tạo trước khi marker provenance được triển khai vẫn là unknown đối với đường real này.

## KMeans V2 feature contract

Artifact nhận đúng thứ tự năm feature:

1. `win_rate`: số game thắng / 10.
2. `avg_guesses`: trung bình số guess trên 10 game.
3. `guess_variability`: population standard deviation của số guess.
4. `avg_guess_time_ms`: tính trung bình thời gian guess trong từng game có dữ liệu, rồi lấy trung bình giữa các game có dữ liệu; không có dữ liệu thì bằng 0 như builder hiện tại.
5. `hint_game_rate`: số game có ít nhất một Hint / 10.

Cửa sổ 10 game không chồng lấn. Hàm aggregate chung được dùng bởi builder KMeans V2 synthetic hiện hữu và real builder mới để giữ công thức thống nhất. `avg_difficulty` và `difficulty_variability` tiếp tục là context phụ mà service hiện tại dùng để tính recommendation; chúng không thuộc input scaler/model năm feature.

Real builder chỉ truy vấn các cột cần thiết từ Game, Guess và Hint. Không lấy solution word, guess word, feedback, raw event payload hoặc ID vào feature output. Feature real không được lưu trong game decision; chỉ lưu cluster/role/strategy, model version, thời điểm dự đoán và cutoff cần thiết.

## Fallback và lazy loading

Model artifact không tải khi import ứng dụng. Real builder không gọi model; thiếu consent/provenance hoặc dưới 10 game sẽ không tải artifact. Khi inference cần thiết, lazy service tải artifact một lần. Lỗi model hoặc feature validation trở về policy mặc định của Journey; lỗi SQLAlchemy được để transaction rollback thay vì tiếp tục trên transaction hỏng.

Model version và `personalization_predicted_at` chỉ được lưu khi kết quả policy được xác thực. Không có thay đổi difficulty từ KMeans.

## Kiểm thử thực tế

Đã chạy bằng `.venv-model-v2`:

- `python -m pytest --noconftest -p no:cacheprovider tests/test_real_personalization.py -q`: **26 passed**, exit code 0. Bao gồm load artifact hiện tại và inference trên vector feature kiểm thử cố định.
- Chạy lại riêng `test_model_artifact_inference_accepts_exact_kmeans_v2_feature_contract`: **1 passed**, exit code 0. Một lần chạy thử trước đó gặp lỗi DLL Application Control; các lần chạy xác nhận sau đó tải và gọi artifact thành công.
- `python -m pytest -p no:cacheprovider tests/test_hint_personalization.py -k 'real_player_without_product_consent or games_http_endpoint_fails_closed_without_product_consent or real_consent_kmeans_policy' -q`: **4 passed**, exit code 0. Bao gồm HTTP endpoint qua TestClient/SQLite trong bộ nhớ; các test success/failure của handler dùng stub model. Không phải PostgreSQL hoặc real-player inference.
- `python -m pytest --noconftest -p no:cacheprovider tests/test_personalization_lazy.py -q`: **2 passed**, exit code 0.
- Python AST parse cho code và test đã sửa: **passed**.

Không chạy PostgreSQL integration tests, migration, full suite hoặc production API. Không truy cập dữ liệu người chơi. Các fixture SQLite/fake chỉ kiểm tra logic, không dùng để đánh giá hiệu quả mô hình.

## Kết quả theo hạng mục

| Hạng mục | Trạng thái | Bằng chứng |
|---|---|---|
| Existing model integration | PARTIAL | Artifact KMeans V2 đã load và predict trên vector kiểm thử; đường feature builder → database → artifact chưa được xác nhận bằng PostgreSQL integration. |
| Real-player feature builder | PARTIAL | Có builder chỉ nhận game có provenance marker real; chưa chạy trên PostgreSQL production hoặc lịch sử người chơi thật. |
| Feature parity | PASS (code contract) | Aggregate formula dùng chung với builder V2 hiện tại; test xác nhận tên, thứ tự và giá trị feature. Chưa xác nhận trên dữ liệu thật. |
| Consent enforcement | PARTIAL | Gate purpose-specific, coverage/history/policy/cutoff fail-closed; test pure và handler, chưa có PostgreSQL concurrency/integration test mới. |
| Real-player inference | NOT RUN | Không chạy trên người chơi thật. Artifact đã được load/predict trên vector kiểm thử cố định; đây không phải real-player inference. |
| Cold-start handling | PASS (logic test) | Không đủ 10 game thì builder trả cửa sổ rỗng; không gọi model. |
| Personalization integration | PARTIAL | Handler áp dụng role/Hint strategy và giữ nguyên Journey difficulty; test handler dùng model giả. |
| Test coverage | PARTIAL | Unit/handler/lazy tests và artifact inference trên vector kiểm thử đã chạy; chưa có PostgreSQL Phase 6 integration. |
| Regression | NOT RUN | Không chạy full suite hoặc PostgreSQL suite. |
| Documentation | PASS | Tài liệu này ghi kiến trúc, contract, tests và giới hạn đã biết. |

## Giới hạn và việc còn thiếu

- Deployment phải đặt `ANALYTICS_SOURCE_NAMESPACE=production` qua cấu hình môi trường được kiểm soát. Giá trị hiện tại không được kiểm tra; mặc định `unknown` giữ real inference tắt.
- Cần xác nhận phiên bản scikit-learn runtime khớp môi trường artifact trong deployment; lần test cuối đã load/predict thành công nhưng một lần thử ban đầu bị Windows Application Control chặn DLL.
- Cần chạy PostgreSQL integration tests trên database test cô lập cho coverage/consent, withdrawal-regrant, cutoff, provenance, thiếu dữ liệu và transaction/concurrency.
- Cần kiểm tra code-marker rollout trên staging trước khi bật ở production. Không sửa lịch sử cũ để thêm marker.
- Chưa có đánh giá hiệu quả KMeans V2 trên real players, nhãn human gameplay phù hợp hoặc bằng chứng rằng policy cải thiện trải nghiệm.
- Không có migration; schema hiện tại đủ để lưu marker trong JSON decision và model version/time trong các trường hiện có.

**Kết luận: NOT READY FOR PHASE 7.** Artifact đã được load/predict trên vector kiểm thử. Chưa xác nhận tích hợp PostgreSQL/production, chưa chạy regression suite và chưa đánh giá model trên dữ liệu thật. Không tuyên bố hiệu quả trên real players.
## Phase 6 Verification & Stabilization update (2026-11-21)

## Phase 6 Verification & Stabilization update (2026-11-21)

R? so?t l?i checkout th?c t? ?? ph?t hi?n v? s?a hai ?i?m nh?:

- Th?i gian ???c l?c nghi?m ng?t: game ph?i b?t ??u sau grant (`started_at > consent_at`) v? k?t th?c tr??c cutoff (`ended_at < cutoff`). Guess/Hint c? timestamp tr??c l?c game b?t ??u b? lo?i. SQL history d?ng cho baseline real c?ng ?p d?ng c?ng ranh gi?i. Regression test bao ph? timestamp b?ng grant/cutoff v? record tr??c `started_at`.
- M?t s? test Hint d?ng `Base.metadata.create_all()` tr?n SQLite, khi?n constraint PostgreSQL `~` trong b?ng retained evidence l?m 11 test th?t b?i tr??c khi t?i assertion. C?c test ?? nay d?ng helper t?o ri?ng c?c b?ng gameplay c?n thi?t; kh?ng thay ??i model/constraint production.

Ki?m tra th?c t?:

| L?nh | K?t qu? | Exit |
|---|---:|---:|
| `.venv-model-v2\Scripts\python.exe -m pytest -p no:cacheprovider tests/test_real_personalization.py tests/test_hint_personalization.py tests/test_personalization_lazy.py tests/test_rules.py tests/test_consent_service_unit.py tests/test_evidence_service_unit.py -q` | 78 passed, 3 warnings | 0 |
| `.venv-model-v2\Scripts\python.exe -m pytest --noconftest -p no:cacheprovider tests/test_postgres_safety.py -q` | 8 passed | 0 |
| Python AST parse c?c file Python Phase 6 li?n quan | PASS | 0 |

M?t l??t `test_postgres_safety.py` c? `conftest` th?t b?i ? assertion ki?m tra `backend.config` ch?a ???c import, v? project conftest import module ?? khi kh?i ??ng pytest. Ch?y ??ng ch? ?? c? l?p `--noconftest` cho b? pure test cho k?t qu? 8/8 PASS; kh?ng c? k?t n?i database.

PostgreSQL integration, API suite ph? thu?c fixture `database`, full suite v? migration test: **BLOCKED / NOT RUN**. Process kh?ng cung c?p `DATABASE_URL` ho?c `TEST_DATABASE_URL`; do ?? kh?ng th? x?c minh database test chuy?n d?ng tr??c khi ch?y fixture. Kh?ng t? t?o/chuy?n database. Kh?ng ??c `.env`, kh?ng truy c?p PostgreSQL, `wordflow`, `wordflow_hint_e2e` ho?c d? li?u ng??i ch?i.

Artifact KMeans V2 ?? load v? predict trong unit test tr?n vector c? ??nh (kh?ng ph?i inference tr?n real player). Ba warning c?a 77-test run l? deprecation t? AnyIO/Starlette v? FastAPI `on_event`; kh?ng g?y test failure.

Git diff kh?ng x?c minh ???c t?i project directory n?y v? th? m?c kh?ng ph?i Git repository. C?c thay ??i trong l??t stabilization ch? g?m `backend/main.py`, `backend/services/real_personalization.py`, `tests/test_real_personalization.py`, `tests/test_hint_personalization.py` v? b?o c?o n?y.

K?t lu?n v?n l? **NOT READY FOR PHASE 7** cho ??n khi c? PostgreSQL test database ???c x?c minh v? ch?y integration/regression. ?i?u n?y kh?ng ph? nh?n c?c unit/API test c? l?p ?? PASS; ch?a c? b?ng ch?ng inference ho?c hi?u qu? tr?n ng??i ch?i th?t.
## PostgreSQL Integration Completion recheck (2026-11-21)

## PostgreSQL Integration Completion recheck (2026-11-21)

Fixture review: `tests/conftest.py` calls `validate_test_database_environment(os.environ)` before engine creation. It requires explicit `DATABASE_URL` and `TEST_DATABASE_URL`, validates PostgreSQL/psycopg and distinct test identity, creates a UUID-named schema only in the validated test database, migrates there, and drops only that fixture-created schema. The fixture was not entered in this run.

Environment check found both variables MISSING. Therefore no database target/schema was verified and PostgreSQL integration, Phase 5 PostgreSQL consent/privacy tests, migration tests, and database-backed API regression were BLOCKED / NOT RUN. The previously named `wordflow_phase5_test` was not used because its current dedicated-test status was not confirmed in the process environment. No PostgreSQL connection or migration was attempted; neither `wordflow` nor `wordflow_hint_e2e` was contacted.

Regression rerun:

| Command | Result | Exit |
|---|---:|---:|
| `.venv-model-v2\Scripts\python.exe -m pytest -p no:cacheprovider tests/test_real_personalization.py tests/test_hint_personalization.py tests/test_personalization_lazy.py tests/test_rules.py tests/test_consent_service_unit.py tests/test_evidence_service_unit.py -q` | 78 passed, 3 warnings | 0 |
| `.venv-model-v2\Scripts\python.exe -m pytest --noconftest -p no:cacheprovider tests/test_postgres_safety.py -q` | 8 passed | 0 |

SQLite/TestClient coverage is reported only as offline API/unit coverage; it is not PostgreSQL integration evidence. Full suite and Spark/data pipeline tests were NOT RUN.

Current decision remains **NOT READY FOR PHASE 7** until an operator explicitly provides and confirms the isolated PostgreSQL test target through process environment and the PostgreSQL integration/regression suite passes. No real-player inference or effectiveness evaluation was performed.
