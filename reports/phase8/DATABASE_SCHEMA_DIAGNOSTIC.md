# WordFlow AI — PostgreSQL Schema Diagnostic (Read-only)

## Kết luận an toàn

**NOT VERIFIED.** Không có listener trên `127.0.0.1:8000` tại thời điểm kiểm tra, nên không xác định được backend process đang hoạt động hoặc database URL runtime của website. Không đọc `.env`, không gọi API, và không kết nối PostgreSQL. Theo giới hạn an toàn, không thử một database URL suy đoán từ cấu hình.

## 1. Database target

| Thuộc tính runtime | Kết quả |
| --- | --- |
| Host | NOT VERIFIED |
| Port | NOT VERIFIED |
| Database name | NOT VERIFIED |
| Backend listener | Không có listener tại cổng mặc định 8000 |

`backend/config.py:17` khai báo giá trị mặc định khi không có cấu hình override: `localhost` và database `wordflow`. Đây chỉ là default trong source, **không chứng minh** URL thực tế mà website đã dùng. Không đọc `.env` hay environment value để cố suy ra URL.

## 2. Migration chain và head (source-only)

Các migration source tạo một chuỗi duy nhất:

`0001 → 0002 → 0003 → 0004 → 0005 → 0006 → 0007`

Revision/down-revision trong source:

| Revision | Down revision |
| --- | --- |
| `0001` | `None` |
| `0002` | `0001` |
| `0003` | `0002` |
| `0004` | `0003` |
| `0005` | `0004` |
| `0006` | `0005` |
| `0007` | `0006` |

**Source migration head: `0007`.** Database revision hiện tại: **NOT VERIFIED**, vì không kết nối database.

## 3–4. Migration tạo Journey objects

`migrations/versions/0002_journeys.py` (`revision = "0002"`, `down_revision = "0001"`):

- Tạo bảng `journeys`.
- Thêm cột nullable `games.journey_id`.
- Tạo composite foreign key `fk_games_journey_player_journeys` từ `(games.journey_id, games.player_id)` tới `(journeys.id, journeys.player_id)`.
- Tạo index `ix_games_journey_id`.

Model hiện tại cũng khai báo `Journey.__tablename__ = "journeys"` và `Game.journey_id` cùng composite FK trong `backend/models.py` (khoảng dòng 396–436). Đây là schema mà source hiện tại kỳ vọng.

## 5. Schema thực tế

| Kiểm tra PostgreSQL | Kết quả |
| --- | --- |
| Bảng `journeys` tồn tại | NOT VERIFIED |
| Cột `games.journey_id` tồn tại | NOT VERIFIED |
| Revision trong `alembic_version` | NOT VERIFIED |
| Schema/search path thực tế | NOT VERIFIED |

Không chạy SQL catalog vì chưa xác định được database runtime an toàn.

## 6. Phân tích nguyên nhân có thể

Mã nguồn hiện tại yêu cầu các đối tượng được thêm ở migration `0002`. Hai lỗi `relation "journeys" does not exist` và `column games.journey_id does not exist` phù hợp với một trong các khả năng:

1. Database chưa được nâng từ revision `0001` lên ít nhất `0002`.
2. Backend đang kết nối nhầm database.
3. Các bảng nằm trong schema khác với schema trên `search_path` của backend.
4. Backend và thao tác migration dùng cấu hình database/schema khác nhau.

Chưa có bằng chứng để chọn một nguyên nhân cụ thể. Không chạy migration để “thử sửa”.

## 7. Khắc phục an toàn (đề xuất, chưa thực hiện)

1. Người vận hành xác nhận chính xác backend process và database target từ cấu hình triển khai mà không công khai credentials.
2. Xác minh host/port/database/schema và Alembic revision bằng tài khoản chỉ đọc; trước tiên chỉ truy vấn catalog và `alembic_version`.
3. So sánh revision thực tế với source head `0007`, đồng thời xác minh `journeys` và `games.journey_id` trong đúng schema.
4. Nếu revision/schema cũ, lập kế hoạch migration riêng với backup và phê duyệt rõ ràng; chỉ thực hiện trên database đã xác định và được cho phép. Nếu database/schema không đúng, sửa cấu hình trong quy trình được phê duyệt; không tự chuyển URL.
5. Sau khi khắc phục được phê duyệt, kiểm tra lại catalog read-only trước khi khởi động traffic.

## Kiểm soát thao tác

- Source được đọc: danh sách `migrations/versions`, revision/down-revision declarations, `migrations/versions/0002_journeys.py`, `backend/models.py`, `backend/config.py`, `backend/db.py`, `migrations/env.py`.
- Không đọc nội dung `.env` hoặc giá trị credentials.
- Không kết nối hoặc truy vấn database.
- Không chạy migration, seed, `create_all`, hay thao tác schema.
- Không sửa source code hoặc dữ liệu.
- Chỉ tạo báo cáo diagnostic này theo yêu cầu.
