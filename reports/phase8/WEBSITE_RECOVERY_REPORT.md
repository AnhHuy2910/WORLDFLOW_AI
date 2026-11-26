# WordFlow AI — Website Recovery Report

## Tóm tắt

**Trạng thái: BLOCKED — database runtime chưa được xác minh.** Traceback thể hiện schema mà backend từng truy vấn không có `journeys` và `games.journey_id`. Migration source `0002_journeys.py` tạo cả hai. Điều này phù hợp với schema chưa được nâng cấp hoặc backend trỏ tới database/schema khác; hiện chưa thể phân biệt hai khả năng bằng bằng chứng runtime.

Không khởi động lại backend, không kết nối database và không chạy migration vì target runtime chưa được xác minh. Không có sửa đổi source code.

## Bằng chứng

- Traceback đính kèm cho thấy `GET /api/v1/me/journey` thất bại khi truy vấn `journeys` trong `backend/main.py:get_journey()` / `current_journey()`.
- Traceback cho thấy `POST /api/v1/games` thất bại khi ORM chọn `games.journey_id` ở `create_game()`.
- `migrations/versions/0002_journeys.py` có `revision="0002"`, `down_revision="0001"`; upgrade tạo bảng `journeys` và thêm `games.journey_id`.
- Migration source tạo chuỗi `0001 → 0002 → 0003 → 0004 → 0005 → 0006 → 0007`; source head là `0007`.
- Tại lượt kiểm tra này, không có listener trên cổng `8000`.
- Windows từ chối truy vấn CIM tiến trình Python (`Access denied`), nên executable và environment của backend đang chạy không xác định được.
- `backend/config.py` có thể đọc `.env`, vì vậy không gọi `get_settings()` để suy luận target.

## Kết quả theo giai đoạn

| Hạng mục | Trạng thái | Bằng chứng / giới hạn |
| --- | --- | --- |
| Python `.venv` tồn tại | PASS | `.venv\Scripts\python.exe` tồn tại; module specs cho FastAPI, Uvicorn, SQLAlchemy có sẵn. Không thực hiện import ứng dụng. |
| Backend đang chạy trên cổng 8000 | FAIL | Không có listener. |
| Python executable của backend runtime | NOT VERIFIED | Không có listener và truy vấn tiến trình bị Windows từ chối. |
| Database runtime host/port/name/schema | NOT VERIFIED | Không đọc `.env`, không có process environment khả dụng, không kết nối database. |
| Alembic revision hiện tại | NOT VERIFIED | Không có kết nối read-only tới database đã xác minh. |
| Source migration head | PASS | Chuỗi source có một đường từ `0001` đến `0007`. |
| `journeys` / `games.journey_id` trong database | NOT VERIFIED | Chưa truy vấn catalog. Traceback chỉ chứng minh chúng không được tìm thấy trong schema/search path tại thời điểm lỗi. |
| Backend startup / frontend / login / profile / Journey / game / guess / Hint | NOT RUN | Dừng ở giai đoạn A do không xác định được target an toàn. |
| Migration | NOT RUN | Cần database identity được xác minh và phê duyệt riêng. |
| Tests / browser smoke test | NOT RUN | Chưa có application/database target an toàn để kiểm thử runtime. |

## File và mã nguồn liên quan

- `migrations/versions/0002_journeys.py`: tạo bảng Journey, cột game FK và index.
- `backend/models.py`: model `Journey` và `Game.journey_id` (khoảng dòng 396–436).
- `backend/main.py`: `current_journey()` (khoảng dòng 410), `create_game()` (khoảng dòng 510), `get_journey()` (khoảng dòng 1038).
- `backend/config.py`: cấu hình database có thể được lấy từ environment hoặc `.env`; không đọc giá trị trong quá trình này.
- `reports/phase8/DATABASE_SCHEMA_DIAGNOSTIC.md`: kết quả diagnostic read-only trước đó cũng ghi database runtime/revision là NOT VERIFIED.

## Khắc phục an toàn đề xuất — chưa thực hiện

1. Người vận hành xác nhận target của deployment bằng metadata không nhạy cảm: host, port, database name và schema/search path. Không gửi URL, username, password hay token.
2. Xác nhận target không phải database nguồn `wordflow` và không phải `wordflow_hint_e2e`; xác định rõ database nào được phép phục vụ website.
3. Sau khi target được xác nhận, dùng kết nối chỉ đọc để kiểm tra `current_database()`, schema/search path, `alembic_version`, bảng `journeys`, và cột `games.journey_id`.
4. So sánh revision/schema với migration source. Nếu đúng database nhưng thiếu migration, kiểm tra upgrade 0002–0007 và tương thích dữ liệu, lập backup, rồi xin phê duyệt trước khi chạy `alembic upgrade head`.
5. Nếu target/schema sai, đề xuất sửa cấu hình deployment và xin phê duyệt; không tự đổi URL.
6. Chỉ sau khi schema đúng mới khởi động backend và thực hiện regression/API/browser checks trên môi trường đã xác nhận an toàn.

Không dùng `Base.metadata.create_all()` thay Alembic. Không chạy seed hoặc thay đổi dữ liệu game.

## Cách chạy sau khi database đã được xác minh

Sau khi người vận hành cấu hình đúng target đã được phê duyệt và schema tương thích, backend có thể được khởi chạy từ project root bằng:

```powershell
& .\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Lệnh này **chưa được chạy**. Không chạy trước khi xác minh database runtime và schema.

## An toàn

- Không đọc hoặc in `.env`, credentials hay connection string.
- Không kết nối database, không truy vấn dữ liệu người chơi.
- Không chạy Alembic, seed, `create_all()` hoặc thao tác ghi.
- Không sửa backend/frontend, Journey, KMeans, model artifact hoặc dữ liệu.
- Không commit/push.

## Việc cần chủ dự án cung cấp trước khi tiếp tục

Chỉ cần metadata không nhạy cảm của database website được phép dùng (host, port, database name, schema/search path) và xác nhận rõ cho phép kiểm tra read-only target đó. Nếu cần migration, sẽ xin phê duyệt riêng trước thao tác ghi. Không cung cấp credentials.
