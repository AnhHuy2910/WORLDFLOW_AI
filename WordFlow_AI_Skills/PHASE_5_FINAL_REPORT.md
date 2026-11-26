# Báo cáo Phase 5 — Consent Governance

## Mục tiêu

Phase 5 ghi nhận và kiểm soát sự đồng ý của người chơi theo từng mục đích xử lý dữ liệu. Phase này không bật real-player personalization và không thay đổi KMeans V2 hoặc Journey.

## Các khái niệm chính

- **Consent History** (`player_consent_history`) lưu sự kiện `granted` và `withdrawn`, gồm purpose, policy version, thời điểm, request ID và sequence. Đây là lịch sử hành động, không chỉ là trạng thái hiện tại.
- **Consent Coverage** (`consent_history_coverage`) cho biết từ thời điểm nào hệ thống có thể chứng minh lịch sử đầy đủ cho một player và purpose. Coverage `complete` không có nghĩa người chơi đã đồng ý. Thiếu coverage hoặc `legacy_incomplete` thì xử lý theo history mới bị từ chối.
- `research` và `product_personalization` là hai purpose độc lập. Research consent không cấp quyền Product Personalization. Signup tạo coverage cho cả hai purpose nhưng không tạo consent event hay receipt.
- **Consent Request Receipt** lưu phản hồi idempotency, kể cả request no-op. Receipt không phải consent event và không được dùng để suy ra consent hiện hành.

## Grant, withdraw và idempotency

`POST /api/v1/me/consents/{purpose}/grant` và `POST /api/v1/me/consents/{purpose}/withdraw` yêu cầu authenticated session; player ID lấy từ session. Service khóa Player, kiểm tra receipt trước, kiểm tra coverage, rồi tạo event/receipt trong transaction của caller. Service không tự commit hoặc rollback.

Cùng request ID, purpose, action và policy version được phát lại kết quả đã lưu. Dùng lại request ID với payload khác bị conflict. Withdrawal chỉ tạo event khi đang có grant và tham chiếu grant của cùng player/purpose. Re-consent tạo event mới với sequence tiếp theo. Endpoint cũ `POST /api/v1/me/consent` và legacy Research behavior vẫn được giữ riêng.

## Xóa tài khoản và retained evidence

Khi xóa tài khoản, code khóa Player, chuyển consent history sang `retained_consent_evidence`, xác minh các bản ghi và liên kết withdrawal, rồi mới xóa receipts, history, coverage và dữ liệu operational. Tất cả nằm trong transaction của request. Nếu chuyển evidence hoặc bước xóa lỗi, transaction phải rollback.

Evidence chỉ lưu subject token HMAC theo source namespace, purpose, scope và key version; không lưu Player UUID, username, email hoặc FK tới Player. Legacy Research consent được lưu dưới origin `legacy_snapshot`, tách khỏi event history. Giá trị NULL của legacy timestamp không được hiểu là withdrawal và không tạo evidence cho Product Personalization.

HMAC key chỉ được inject qua `SubjectReferenceProvider`; không đọc từ `.env`, environment hoặc source code. Không có provider mặc định: nếu xóa cần giữ evidence mà provider chưa được cấu hình, endpoint trả `503` và rollback. Purge/retrieval là service nội bộ, cần `EvidenceAuthorizer`; không có public endpoint. Purge ghi audit, xóa withdrawal trước grant và giữ nguyên transaction của caller.

## Export

`GET /api/v1/me/data` tiếp tục export dữ liệu của chính người chơi. Phần `consent_history` chỉ chứa purpose, action, status, policy version, thời điểm, sequence và cờ cho biết withdrawal có tham chiếu grant trước đó. Không export request/receipt ID hoặc retained subject token/evidence. Legacy Research export chưa được cutover sang history mới.

## API và model quan trọng

- `POST /api/v1/auth/register`: tạo Player và hai coverage rows.
- `POST /api/v1/me/consents/{purpose}/grant`
- `POST /api/v1/me/consents/{purpose}/withdraw`
- `POST /api/v1/me/consent`: endpoint Research legacy.
- `GET /api/v1/me/data`: export của owner.
- `DELETE /api/v1/me/account`: xóa account trong transaction.
- Models: `PlayerConsentHistory`, `ConsentHistoryCoverage`, `ConsentRequestReceipt`, `RetainedConsentEvidence`, `RetainedEvidencePurgeAudit`.

## Kiểm thử đã thực hiện

- Unit tests Consent Service và Evidence Service: **21 passed** (kết quả đã ghi nhận trước đó).
- AST/compile: **19 file passed** (kết quả đã ghi nhận trước đó).
- Import SQLAlchemy models và biên dịch PostgreSQL DDL offline: **passed** (kết quả đã ghi nhận trước đó).
- Migration source chain: `0001 → 0002 → 0003 → 0004 → 0005 → 0006 → 0007`; source có một head là `0007`.
- PostgreSQL integration tests: **58 passed, 3 warnings; `PYTEST_EXIT_CODE=0`**. Theo kết quả được cung cấp, tests chạy trên database riêng `wordflow_phase5_test`, không phải `wordflow` hoặc `wordflow_hint_e2e`.
- Migration upgrade: **PASS theo kết quả integration test được cung cấp**; test fixture nâng schema test tới `head`, và migration test xác nhận version `0007` cùng các đối tượng evidence.
- Migration downgrade: **PARTIAL**. Tests kiểm tra một số downgrade guard và downgrade rỗng qua `0007 → 0006 → 0005`; không có bằng chứng rằng toàn bộ chuỗi đã downgrade về `base`. Không tuyên bố full downgrade chain đã PASS.
- Full test suite: **NOT RUN / chưa có kết quả được cung cấp**.
- Ba warnings: **chưa phân loại** vì chưa có nội dung warning và vị trí phát sinh trong báo cáo này.

Lệnh unit tests:

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
& .\.venv-model-v2\Scripts\python.exe -m pytest --noconftest -p no:cacheprovider tests\test_evidence_service_unit.py tests\test_consent_service_unit.py -q
```

Migration upgrade đã được thực thi gián tiếp bởi integration-test fixture trên database test cô lập `wordflow_phase5_test` theo kết quả được cung cấp. Không có migration nào được chạy trên `wordflow` hoặc `wordflow_hint_e2e` trong lượt cập nhật tài liệu này. Không kết nối database, không đọc `.env`/secret và không sửa dữ liệu người chơi trong lượt này.

## Giới hạn hiện tại

- KMS/Vault chưa được tích hợp. Mặc định startup không có provider, nên account deletion có consent history fail-closed cho tới khi deployment inject provider.
- Có opt-in provider ephemeral chỉ cho demo/test: `ENVIRONMENT=development` hoặc `test` cùng `ENABLE_EPHEMERAL_EVIDENCE_KEY=true`. Mặc định environment là `production`; bật cờ này trong production làm startup fail. Key chỉ ở memory, đổi khi restart, chỉ dùng với database demo/test cô lập.
- `EvidenceAuthorizer` chưa được nối với hệ thống danh tính/quyền quản trị. Không thể dùng purge/retrieval production; cố ý không mở public endpoint.
- Evidence/audit vẫn cùng schema và database role với ứng dụng. Service boundary trong code không thay thế database-level access control.
- Chưa có deletion mapping bảo vệ để tìm evidence sau khi Player bị xóa; không thể hứa hỗ trợ yêu cầu purge tương lai dựa trên danh tính đã xóa.
- Retention period chưa được quyết định. Automatic expiry tắt mặc định; không có purge worker.
- Kết quả PostgreSQL integration test mới nhất được cung cấp là 58 passed, 3 warnings, exit code 0 trên `wordflow_phase5_test`; lượt audit tài liệu này không tự kết nối để xác minh độc lập.
- Downgrade coverage chỉ một phần; không suy rộng kết quả guard tests thành xác nhận toàn bộ downgrade chain.
- Các warning chưa được phân loại cho đến khi có warning summary đầy đủ.

Các giới hạn này phải được giải quyết trước khi tuyên bố production-ready. Không tự đặt retention duration hoặc key custody policy.

## 10 câu hỏi giảng viên có thể hỏi

1. **Consent History là gì?** — Bảng ghi từng lần grant/withdraw, để biết consent đã thay đổi như thế nào theo thời gian.
2. **Coverage khác History ra sao?** — Coverage nói hệ thống có lịch sử đáng tin từ thời điểm nào; History lưu các hành động consent.
3. **Vì sao tách Research và Product Personalization?** — Hai mục đích xử lý khác nhau; đồng ý nghiên cứu không tự cấp quyền cá nhân hóa sản phẩm.
4. **Signup có tự đồng ý thay người chơi không?** — Không. Signup chỉ tạo coverage; consent event chỉ có sau hành động rõ ràng.
5. **Grant lặp lại được xử lý thế nào?** — Request ID và receipt giúp phát lại kết quả mà không tạo event trùng.
6. **Withdrawal ảnh hưởng purpose nào?** — Chỉ purpose được gửi trong request; withdrawal tham chiếu grant hiện hành của đúng purpose.
7. **Vì sao cần coverage?** — Để fail-closed khi hệ thống không chứng minh được consent history đầy đủ.
8. **Account deletion có xóa evidence không?** — Operational records bị xóa sau khi evidence đã giảm định danh được chuyển và xác minh trong cùng transaction.
9. **Vì sao export không có receipt?** — Receipt là metadata nội bộ phục vụ idempotency, không phải consent history người chơi cần nhận.
10. **Đã sẵn sàng production chưa?** — Chưa. Cần KMS/Vault, authorization/access control riêng, retention policy được duyệt và kiểm thử PostgreSQL.
