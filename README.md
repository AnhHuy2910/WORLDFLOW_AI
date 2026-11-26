# WordFlow AI — Tuần 1–2

Game Wordle tiếng Anh dùng **FastAPI + PostgreSQL** để quản lý tài khoản và lưu lịch sử chơi; Tuần 2 bổ sung pipeline **PySpark**. Giao diện hỗ trợ **English / Tiếng Việt**; từ đoán vẫn là tiếng Anh gồm năm chữ cái.

Đã có đăng ký/đăng nhập, UUID cố định, game tối đa sáu lượt, phản hồi chữ lặp, khôi phục ván, lịch sử riêng và baseline độ khó fixed/rule. Tuần 2 có export nghiên cứu theo consent, cleaning, history 5/10/20, kiểm tra chất lượng và split. Chưa huấn luyện AI, chưa mở mua Hint, thưởng xu hay tài khoản khách. Bảng Hint/ví chuẩn bị hợp đồng dữ liệu cho các tuần sau.

## 1. Chạy nhanh trên máy hiện tại

Workspace: `E:\WORDFLOW_AI`. Đã chuẩn bị `.venv`, `.env`, PostgreSQL portable, schema và từ điển. **Không cần cài lại hoặc chép đè `.env` mỗi lần chạy.**

Nếu ứng dụng đang chạy, mở **http://localhost:8000**. Kiểm tra database tại http://localhost:8000/api/v1/health; kết quả đúng là `{"status":"ok"}`.

Nếu chưa chạy, mở hai terminal PowerShell trong VS Code.

### Terminal 1: PostgreSQL

```powershell
cd E:\WORDFLOW_AI
.\.runtime\pgsql\bin\postgres.exe -D "E:\WORDFLOW_AI\.runtime\pgdata" -h 127.0.0.1 -p 55432 -c timezone=UTC
```

Giữ terminal mở. Khi thấy `database system is ready to accept connections`, PostgreSQL đã sẵn sàng. Nếu database đã chạy thì bỏ qua bước này; không khởi động thêm tiến trình trên cùng thư mục dữ liệu.

### Terminal 2: Ứng dụng

```powershell
cd E:\WORDFLOW_AI
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

Mở **http://localhost:8000**. FastAPI phục vụ cả frontend, không cần chạy frontend riêng hay `npm install`.

Nhấn **Ctrl+C** trong terminal tương ứng để dừng tiến trình. Nên dừng ứng dụng trước database. Lịch sử đã lưu vẫn còn khi chạy lại.

Python trên máy hiện tại không có trong PATH, nên dùng `.\.venv\Scripts\python.exe`. Nếu phải tạo lại môi trường, dùng `& 'D:\ANACONDA\python.exe' -m venv .venv`.

## 2. Cài mới trên máy khác

Cần Python 3.11+ và PostgreSQL đang chạy. `.runtime` không nằm trong Git; máy mới cần cài PostgreSQL riêng. Tạo database và tài khoản PostgreSQL dành cho dự án bằng công cụ quản trị của bạn, rồi chạy tại thư mục gốc repository:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[test]'
# Chỉ sao chép khi chưa có .env.
Copy-Item .env.example .env
```

Chỉnh `.env` theo database đã tạo:

```dotenv
DATABASE_URL=postgresql+psycopg://TAI_KHOAN:MAT_KHAU@127.0.0.1:5432/TEN_DATABASE
COOKIE_SECURE=false
ALLOWED_ORIGINS=["http://localhost:8000","http://127.0.0.1:8000"]
POLICY=fixed
```

Thay các giá trị viết hoa bằng thông tin thật. Mật khẩu chứa ký tự đặc biệt cần mã hóa theo URL. `5432` là cổng ví dụ của PostgreSQL thông thường; bản riêng trên máy hiện tại dùng `55432`.

Tải Wordle Word Dataset, tạo schema, nạp từ điển và chạy. Khi file đã có trên máy hiện tại thì không cần tải lại:

```powershell
New-Item -ItemType Directory -Force data/raw | Out-Null
Invoke-WebRequest -Uri 'https://raw.githubusercontent.com/steve-kasica/wordle-words/master/wordle.csv' -OutFile data/raw/wordle.csv
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m backend.import_data dictionary-audit data/raw/wordle.csv
.\.venv\Scripts\python.exe -m backend.import_data dictionary data/raw/wordle.csv --activate-source --license-evidence 'User authorized local coursework use; upstream license remains unverified'
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

Importer chạy lại không nhân đôi từ. Ứng dụng không tự tạo/xóa database khi khởi động. Migration tạo schema; downgrade phá dữ liệu bị vô hiệu hóa. Sao lưu trước những thay đổi schema sau này.

## 3. Cách chơi

1. Mở http://localhost:8000, chọn **Tiếng Việt** hoặc **English** ở đầu trang. Trình duyệt ghi nhớ lựa chọn nếu cho phép lưu trữ cục bộ.
2. Chọn **Tạo tài khoản / Create account**. Tên đăng nhập dài 3–32 ký tự: chữ cái không dấu, số hoặc gạch dưới, không phân biệt hoa/thường. Mật khẩu dài 12–128 ký tự.
3. Đồng ý nghiên cứu là **tùy chọn**, không chọn vẫn chơi được. Nếu có tài khoản, dùng **Đăng nhập / Sign in**.
4. Chọn **Ván mới / New game**. Backend chọn một đáp án tiếng Anh **năm chữ cái**; bạn có tối đa **sáu lượt**.
5. Nhập bằng bàn phím máy tính hoặc bàn phím trên màn hình. Dùng **Enter / Gửi** để gửi từ, **Backspace / Xóa** để xóa chữ chưa gửi.
6. Đọc phản hồi rồi sửa lần đoán tiếp theo:

| Màu/ký hiệu | Ý nghĩa |
|---|---|
| Xanh lá, ✓ | Có chữ và đúng vị trí |
| Vàng, ↔ | Có chữ nhưng ở vị trí khác |
| Xám, × | Không còn bản sao của chữ này để ghép sau khi phân bổ các ô xanh/vàng |

Chữ lặp tính theo số lần xuất hiện trong đáp án, ưu tiên ô xanh trước rồi ô vàng. Ví dụ **đáp án APPLE, đoán ALLEY** cho **xanh, vàng, xám, vàng, xám**. Đây là ví dụ luật, không phải đáp án cố định.

Bàn phím trên màn hình có ba hàng, phím lớn và tự đổi màu từ phản hồi backend đã lưu: xanh/vàng cho chữ đã khớp, xám cho chữ không còn khớp. Với chữ lặp hoặc nhiều lần đoán, giữ trạng thái tốt nhất **xanh > vàng > xám**; một ô xám không ghi đè chữ đã biết xanh/vàng. Phím xám vẫn nhập được. Màu được dựng lại khi xem/khôi phục ván và xóa khi sang ván mới hoặc đăng xuất.

Đoán đúng thì thắng; hết sáu lượt hợp lệ mà chưa đúng thì thua. Từ sai độ dài hoặc ngoài từ điển bị từ chối và **không mất lượt**. Game hiện dùng **12.972 từ đoán, 2.315 đáp án** từ Wordle Word Dataset, không phải mọi từ tiếng Anh năm chữ cái. Xem nguồn tại `data/raw/wordle.csv`; ví dụ từ hợp lệ: `CRANE`, `PLANT`, `SHIRT`. `data/curated_words.csv` chỉ còn là bộ từ nhỏ cho kiểm thử, không giới hạn nguồn đáp án đang hoạt động.

Mỗi người chỉ có một ván đang chơi. Chọn **Bỏ ván / Abandon game** để kết thúc ván đó trước khi mở ván mới; ván bỏ vẫn nằm trong lịch sử. Đóng tab không tự bỏ ván. Tải lại trang hoặc đăng nhập lại sẽ khôi phục ván đang chơi.

Trong **Lịch sử của bạn / Your history**, bảng chia cột **Ngày giờ, Kết quả, Mức khó, Lượt đoán, Chi tiết**. Bấm **Xem / View** ở dòng tương ứng để mở ván. Trên màn hình nhỏ có thể cuộn bảng ngang; **Xem các ván trước / Load older games** tải thêm lịch sử. Đăng xuất/đăng nhập lại hoặc đổi thiết bị vẫn giữ cùng người chơi và lịch sử. Tỷ lệ thắng chỉ tính ván thắng/thua, không tính ván bỏ/đang chơi.

Nút **i trong vòng tròn** ở đầu trang mở **Hướng dẫn chơi / How to play** theo ngôn ngữ đang chọn. Đóng bằng nút **Đóng / Close**, phím Escape hoặc bấm ngoài hộp. Khi hướng dẫn đang mở, phím gõ không đi vào ván chơi phía sau.

Chuyển ngôn ngữ đổi nhãn, trạng thái, ngày giờ, lịch sử và thông báo lỗi; không dịch từ đoán, không tạo ván mới hoặc xóa chữ đang nhập.

## 4. Lỗi thường gặp

| Hiện tượng | Cách xử lý |
|---|---|
| Không mở được localhost:8000 | Kiểm tra terminal Uvicorn; chạy từ gốc dự án |
| Cổng 8000 đang được sử dụng | Thử mở ứng dụng đang chạy; dừng đúng tiến trình cũ nếu cần khởi động lại |
| Database không kết nối, health trả 503 | Kiểm tra PostgreSQL, DATABASE_URL, cổng và thông tin đăng nhập |
| PostgreSQL báo đã chạy hoặc có postmaster.pid | Kiểm tra trạng thái bên dưới; không xóa file khóa hay tạo lại thư mục dữ liệu |
| Thiếu bảng | Chạy alembic upgrade head với đúng database |
| Không tìm thấy python | Dùng .venv\Scripts\python.exe; tạo môi trường bằng Python Anaconda nếu cần |
| Từ không có trong từ điển | Chọn từ năm chữ cái có trong data/raw/wordle.csv |
| Không tạo được ván mới | Tiếp tục hoặc bỏ ván đang chơi |
| Phiên hết hạn/thu hồi | Đăng nhập lại, lịch sử vẫn được giữ |
| Quá nhiều lần xác thực | Chờ một phút rồi thử lại |
| Origin bị từ chối | Dùng URL có trong ALLOWED_ORIGINS; đổi cổng cần cập nhật cấu hình và chạy lại API |
| Chưa thấy giao diện mới | Tải lại bằng Ctrl+F5 |

Kiểm tra PostgreSQL portable:

```powershell
cd E:\WORDFLOW_AI
.\.runtime\pgsql\bin\pg_ctl.exe -D "E:\WORDFLOW_AI\.runtime\pgdata" status
```

Trong sandbox phát triển, `pg_ctl start` từng không tạo được Windows restricted token; vì vậy hướng dẫn máy hiện tại dùng trực tiếp `postgres.exe`, không phải khởi tạo lại database.

## 5. Độ khó, bảo mật và quyền riêng tư

`POLICY=fixed` luôn chọn mức 3. `POLICY=rule` bắt đầu tại `COLD_START_DIFFICULTY` (mặc định 3). Khi có ít nhất ba ván hoàn thành: tăng một mức sau ba thắng liên tiếp trong <=3 lượt, giảm một mức sau hai thua liên tiếp, còn lại giữ mức gần nhất. Giới hạn [1,5], không tính ván bỏ. Mỗi ván lưu policy version, mức, lý do và mốc lịch sử trước ván. Đây là baseline theo luật, chưa phải AI đã huấn luyện.

Argon2id băm mật khẩu; UUID cố định; token phiên ngẫu nhiên 256 bit, chỉ lưu SHA-256 token trong DB. Cookie HttpOnly, SameSite=Strict, hết hạn sau SESSION_HOURS, thu hồi khi logout. Không lưu token/mật khẩu vào localStorage; chỉ lưu lựa chọn ngôn ngữ tại `wordflow_language`. Production cần HTTPS và COOKIE_SECURE=true.

Frontend cùng origin, không mở CORS khác origin. Mọi thao tác ghi cần Origin được cấu hình, kể cả CLI. Login/register dùng AUTH_RATE_LIMIT theo phút/địa chỉ kết nối, giữ tạm trong bộ nhớ; MVP một worker, nhiều worker cần giới hạn dùng chung tại proxy đáng tin cậy. Không tin header IP từ client, không lưu IP vào database; lệnh chạy tắt access log.

API lấy người chơi từ phiên; truy cập game người khác trả 404. Khóa dòng PostgreSQL và unique index bảo đảm một ván active/người và không vượt sáu lượt khi đồng thời. Guess, trạng thái và events cùng transaction. Tạo ván/guess cần request_id UUID; retry không nhân đôi, cùng ID với từ khác trả 409. Không trả đáp án/solution_id trước khi kết thúc.

Consent nghiên cứu tách đăng ký, mặc định tắt, rút lại trong UI hoặc POST /api/v1/me/consent; lịch sử vận hành vẫn giữ cho tài khoản. Chưa xuất dữ liệu/huấn luyện. Pipeline tương lai cần consent còn hiệu lực, đúng phiên bản, gameplay từ consent_at trở đi. Không hứa đảo ngược huấn luyện đã làm; chưa có tự xóa tài khoản. Trước nghiên cứu công khai cần công bố quy trình lưu giữ/xóa và đầu mối liên hệ. Không ghép Username ExtraJeff với player_id WordFlow.

## 6. API

Tiền tố `/api/v1`; lỗi `{"error":{"code":"...","message":"..."}}`, không phản chiếu mật khẩu. Schema ở `/openapi.json`; UI tài liệu phụ thuộc CDN bị tắt để giữ CSP chặt.

| Phương thức | Route | Chức năng/dữ liệu vào |
|---|---|---|
| POST | /auth/register | username, password, research_consent tùy chọn |
| POST | /auth/login | Xác thực, cấp cookie |
| POST | /auth/logout | Thu hồi phiên |
| GET | /auth/me | player_id, username, consent |
| POST | /me/consent | Cập nhật research_consent |
| POST | /games | request_id; backend chọn đáp án/mức |
| GET | /games/{id} | Trạng thái/lượt đoán của chủ sở hữu |
| POST | /games/{id}/guesses | word, request_id |
| POST | /games/{id}/abandon | Bỏ ván của mình |
| GET | /me/history | offset >=0, limit 1–100, mới nhất trước |
| GET | /me/profile | Số ván, tỷ lệ thắng |
| GET | /health | Kiểm tra database |

## 7. Audit dữ liệu — 25/10/2026

Chỉ quản lý phiên bản metadata, importer, từ điển nhỏ của dự án. Raw data, runtime DB, .env, .venv và artifacts được ignore. Không bịa dữ liệu hành vi hoặc kết quả thực nghiệm.

### Từ điển dự án

`data/curated_words.csv`: **55 từ hợp lệ, 50 đáp án**, được giữ cho kiểm thử và lịch sử phát triển ban đầu. Game hiện lấy từ Wordle Word Dataset bên dưới. Bộ nhỏ này không phải dataset hành vi hay bản sao từ điển công khai; `day` chỉ đánh dấu từ đáp án, không phải ngày Wordle thật.

Importer mặc định không nhân đôi và từ chối âm thầm đổi tần suất/mức từ đã có. `--activate-source` kích hoạt danh sách đáp án nguồn cho các ván sau: cập nhật tần suất/mức của từ có sẵn, bật các đáp án nguồn và tắt đáp án cũ nằm ngoài nguồn; không xóa dòng từ, game, guesses hay events. Mức khó/đáp án đã ghi trong game cũ không đổi. Các từ đoán đã có được giữ lại. `--license-evidence` ghi bằng chứng/ủy quyền do người vận hành cung cấp, không tự xác minh pháp lý.

### Wordle Word Dataset

[Nguồn](https://github.com/steve-kasica/wordle-words), file UTF-8 `data/raw/wordle.csv`: **12.972 dòng/từ duy nhất hợp lệ, 0 từ lỗi, 0 trùng, 2.315 mục có day đáp án**. Cột word, occurrence, day; day có dạng `110.0`. Nguồn mô tả occurrence là độ phổ biến Google Books Ngram.

SHA-256: `c683a056fd263ab530b3fa63ec5c2a9600f1c66f59fb942f6221a3856a99820f`.

**Đã import và kích hoạt theo yêu cầu người dùng cho đồ án cục bộ ngày 25/10/2026.** Mọi từ `[a-z]{5}` hợp lệ làm allowed_guesses; chỉ dòng có day đáp án hợp lệ làm solutions. Đáp án xếp occurrence giảm dần, rồi theo chữ cái để phá hòa, chia năm mức: **463 đáp án/mức**. Đây là heuristic, không phải độ khó đã được đánh giá thực nghiệm. Quyền sử dụng upstream vẫn **CONDITIONAL** vì chưa thấy giấy phép rõ; ủy quyền người dùng cho lần import này không được ghi thành giấy phép của repository nguồn.

### ExtraJeff

[Data card](https://huggingface.co/datasets/ExtraJeff/final_homework) khai báo Apache-2.0. API liệt kê wordle_games.csv **802.641.298 byte**, wordle_preprocessed.csv **1.526.576.711 byte**, wordle_with_player_features.csv **2.261.107.357 byte**.

Đã tải/audit **toàn bộ wordle_preprocessed.csv**. Header thực tế: `Username,Game,Trial,processed_text,target,feedback_sequence`. SHA-256 khớp đối tượng LFS:

`0d6727d15c33f8fa842e02c8d5ea1979c417fcb52b4bf4ecb377ee5ff8a5dafc`.

| Cột nguồn | Ý nghĩa chuẩn hóa |
|---|---|
| Username | external_player_id, namespace public riêng |
| Game | external_game_id, chronology chưa xác minh |
| Trial | trial_raw, tổng số lần thử cả ván, không phải guess_index |
| processed_text hoặc processed | feedback_raw, giữ Unicode |
| target | target_raw, giữ bản gốc và kiểm tra lowercase riêng |

Đo độc lập: **6.877.046 dòng, 6.877.046 cặp (Username,Game) duy nhất, 977.510 người, trùng 0%, cặp xung đột 0**. Không suy các số này sang hai file khác.

| Số ván/người | Số người đo được |
|---|---:|
| 1 | 453.746 |
| 2–4 | 288.645 |
| 5–9 | 109.579 |
| 10–19 | 57.595 |
| 20+ | 67.945 |

Có **235.119 người >=5 ván**. Các nhóm, tổng người và cặp khớp thống kê sơ bộ người dùng cung cấp; không lọc/khử trùng để tạo khớp.

| Trial | Số dòng |
|---|---:|
| 1 | 137.345 |
| 2 | 780.616 |
| 3 | 1.448.550 |
| 4 | 1.544.452 |
| 5 | 1.494.355 |
| 6 | 1.101.318 |
| 7 | 370.410 |

Null ở từng cột Username, Game, Trial, processed_text, target: **0**; Trial nguyên không hợp lệ: **0**. Toàn bộ target thô viết hoa, không khớp `[a-z]{5}`; sau lowercase/trim có **0** target lỗi. Cờ lỗi định dạng feedback: **0**. Với Trial thắng 1–6, số hàng khớp Trial và hàng cuối toàn xanh ở mọi trường hợp kiểm tra. Không thể suy guess text hay chứng minh feedback đúng với target vì nguồn không có từ đã đoán. Schema này không có Hint/thời gian suy nghĩ.

`repr(processed_text)` dòng đầu thật:

```text
"['🟩⬜🟨⬜🟩', '🟩🟩⬜🟩🟩', '🟩🟩⬜🟩🟩', '🟩🟩⬜🟩🟩', '🟩🟩🟩🟩🟩']"
```

**CONDITIONAL**: cấu trúc/độ phủ lịch sử đã xác minh; data card còn placeholder sử dụng/trích dẫn, chưa chứng minh nguồn gốc/quyền bên thứ ba. Game chỉ được mô tả là ID, timestamp/thứ tự chơi thật **UNVERIFIED**. Không tự join Game với day từ điển trước NYT: CATER có day 272 ở từ điển nhưng Game 270 trong dòng ExtraJeff đã kiểm tra.

Chưa được khẳng định forecasting theo thời gian thật hay học tác động nhân quả của Hint. Trial=7 là sentinel thua, không phải bảy lượt WordFlow. Không dùng features dựng sẵn từ nguồn; không ghi public rows vào players/games/guesses thật.

Audit `--sorted-users` kiểm tra thứ tự Username số chuẩn trên mọi dòng, chỉ giữ bộ đếm một người trong RAM; không chứng minh Game có chronology. Tests kiểm tra ngang bằng bộ đếm đĩa và dừng khi Username sai thứ tự. Không có flag, importer dùng SQLite tạm để đếm audit, không phải DB ứng dụng; không sửa/xóa dữ liệu nguồn.

### Wordle Tweets

[Kaggle](https://www.kaggle.com/datasets/benhamner/wordle-tweets): API danh mục báo totalBytes=43008437, licenseName=Unknown, cập nhật 21/11/2022. Đây là metadata, không phải kích thước file tải đã đo. **UNVERIFIED**: chưa tải/import CSV, đo số dòng hay chứng minh ID ổn định/guess text/liên kết nhiều ván. Cần giải quyết điều khoản và lấy file hợp lệ trước audit đầy đủ.

Tái lập audit tại gốc dự án khi có quyền/file:

```powershell
.\.venv\Scripts\python.exe -m backend.import_data dictionary-audit data/raw/wordle.csv
.\.venv\Scripts\python.exe -m backend.import_data extra-download data/raw/wordle_preprocessed.csv
.\.venv\Scripts\python.exe -m backend.import_data extra-audit data/raw/wordle_preprocessed.csv --sorted-users
```

Tải ExtraJeff tiếp tục tiền tố file dở, dùng các khoảng byte song song có giới hạn, giữ một raw và xác minh SHA-256; file khoảng 1,53 GB.

## 8. Đặc tả feature/label — chưa huấn luyện

Schema `history-v1`. Chỉ dùng won/lost cùng người với `ended_at < feature_cutoff_at < target.started_at`. Guesses/Hint phải thuộc ván trước; không dùng outcome/feedback của target, public username hoặc raw target làm predictor. Sắp ended_at rồi game ID, mới nhất trước; cửa sổ tối đa N ván thật, ghi n, không bịa lịch sử. Giá trị thiếu giữ null + missing, count cold-start bằng 0; loại active/abandoned khỏi outcome hoàn thành.

| Feature | Kiểu | Công thức/nguồn |
|---|---|---|
| games_before | int | Số ván trước hợp lệ |
| win_rate_last_5 | float? | Số thắng/n trong năm ván; n=0 → null |
| avg_guesses_last_10 | float? | Trung bình số lượt ván thắng trong mười ván; không thắng → null |
| hint_rate_last_10 | float? | Tỷ lệ có >=1 Hint trong mười ván; n=0 → null, public không có |
| avg_elapsed_ms_last_5 | float? | Trung bình tổng elapsed_ms/ván trong năm ván; public không có |
| difficulty_last_5 | float? | Trung bình mức trong năm ván; n=0 → null |
| streak | int | Chuỗi thắng/thua có dấu từ ván gần nhất; cold-start → 0 |
| feature_cutoff_at | UTC timestamp | Mốc lịch sử trước ván bất biến |

Feature nullable có `<name>_missing` và `<name>_n`. Elapsed gồm thời gian rời trang, không khẳng định thời gian suy nghĩ; mỗi khoảng lượt bị chặn ở MAX_ELAPSED_MS (mặc định 24h), event elapsed_capped=true để phân tích loại khoảng bị giới hạn.

Label is_win: won=1/lost=0, active/abandoned chưa có nhãn. num_guesses tùy chọn trên ván thắng, không biến sentinel >6 thành lượt thật. continued_24h chỉ xác định nếu quan sát đủ 24h, nếu không censored/null. ExtraJeff không có nhãn Hint/time; cần xác minh Game trước tuyên bố temporal. PySpark/feature computation/ML để tuần sau đúng phạm vi.

## 9. Kiểm thử và kết quả đã ghi nhận

Dùng database/role PostgreSQL test riêng có quyền CREATE SCHEMA:

```powershell
cd E:\WORDFLOW_AI
$env:TEST_DATABASE_URL='postgresql+psycopg://TAI_KHOAN_TEST:MAT_KHAU@localhost:5432/DATABASE_TEST'
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pip check
```

Thay URL bằng cấu hình test thật. Tests chỉ tạo/xóa schema ngẫu nhiên wf_test_<UUID> do fixture sở hữu, không xóa database. Thiếu TEST_DATABASE_URL thì tests PostgreSQL skip; skip không đạt gate. Fixtures là dữ liệu kiểm thử riêng, không vào nghiên cứu.

Kết quả đã chạy **25/10/2026 trước thay đổi đa ngôn ngữ**: **25 passed, 0 skipped, 17,00 giây**, một cảnh báo deprecation Starlette/AnyIO; không tự coi đó là kết quả của mọi lần chạy sau.

Sau chuyển sang Wordle Word Dataset: **26 passed, 0 skipped, 19,44 giây** trên PostgreSQL thật. Test mới kiểm tra import lặp lại, bật/tắt pool đáp án và giữ nguyên ván đang chơi khi nguồn thay đổi. Database thực tế sau nạp có 12.972 allowed_guesses, 2.315 solutions đang bật, mỗi mức 463 từ. Checksum toàn bộ games/guesses/events trước và sau nạp giống nhau; hai ván người dùng có sẵn không bị sửa.

Đợt chỉnh bố cục/bàn phím: kiểm tra trực tiếp bằng Chrome headless với fixture chỉ trong bộ nhớ trang, không ghi database. Đạt màu feedback, ưu tiên chữ lặp, nhãn hỗ trợ tiếng Việt, phím xám vẫn nhập được, reset/khôi phục màu; không tràn ngang ở độ rộng 320/375/768/1280px, phím cao tối thiểu 60px, không ghi nhận ngoại lệ JavaScript. Không chạy lại suite Python cho thay đổi chỉ ở frontend/tài liệu này.

Đợt bảng lịch sử/hướng dẫn: kiểm tra Chrome headless đạt bảng năm cột và trạng thái rỗng, dịch nhãn/trạng thái/lời chào, nút Xem chọn đúng game, hộp hướng dẫn mở/đóng/Escape và trả focus, chặn gõ vào game khi hộp mở. Kiểm tra cuộn bảng trên mobile, trang không tràn ngang ở 320/375/768/1280px, không ghi nhận ngoại lệ JavaScript. Fixtures chỉ trong bộ nhớ trang, không ghi database; không chạy lại Python suite cho thay đổi frontend này.

Đợt cập nhật Anh/Việt đã kiểm tra bằng Chrome headless: hai bộ khóa dịch khớp nhau; nhãn đăng nhập, trạng thái game, lịch sử, phím Gửi/Xóa và lỗi đổi đúng ngôn ngữ; giữ chữ đang nhập và ván hiện tại; lựa chọn còn nguyên sau reload; không ghi nhận ngoại lệ JavaScript trong kiểm tra. Fixture game/lịch sử chỉ gán trong bộ nhớ trang kiểm thử, không ghi database. Health và file i18n.js trả HTTP 200. Không chạy lại toàn bộ Python suite cho thay đổi giao diện/tài liệu này.

Đã kiểm chứng migration schema trống/khớp ORM, UUID, re-login/thiết bị thứ hai, phiên hết hạn/thu hồi, consent, cách ly tài khoản, chữ lặp, sáu lượt, retry, concurrent start/guess/login, rollback, Origin và rate limit. Test dừng/chạy lại tiến trình Uvicorn thật, xác nhận phiên/UUID/guess/lịch sử rồi logout/login. Import hai lần giữ 55/50; health ok; pip check không lỗi; biên dịch Python đạt.

Môi trường bàn giao ban đầu: Python 3.12.7 Anaconda, PostgreSQL 18.1 ở .runtime/pgsql, không Docker/Windows service; cluster .runtime/pgdata tại 127.0.0.1:55432. Thông tin phát triển chỉ trong .env và .runtime/pg-password bị ignore. Lúc bàn giao ban đầu DB có 55 từ, 50 đáp án, 0 ván, không phải số ván hiện tại sau khi chơi. Edge headless đã hiển thị trang đăng nhập; chưa tự động hóa toàn bộ tương tác trình duyệt/mobile. Ban đầu workspace chưa có Git nên không tạo commit.

## 10. Trạng thái và file bàn giao

| Task | Trạng thái | Kết quả |
|---|---|---|
| T01 | PARTIAL | Audit ExtraJeff đầy đủ, điều kiện nguồn ở mục 7 |
| T02 | DONE | Luật backend, oracle chữ lặp và kiểm tra bảo toàn chữ |
| T03 | DONE | Wordle Word Dataset: 12.972 từ đoán, 2.315 đáp án, năm nhóm; import không nhân đôi và giữ lịch sử |
| T04/T04A | DONE | Một migration, mười bảng, UTC, UUID, hash phiên, transaction |
| T05/T05A | DONE | Auth/game/history/profile/consent, UI, quyền, restart/persistence |
| T06 | DONE | Đặc tả feature/label, chưa làm trước tuần |
| T07 | DONE | Fixed/rule, cold-start, giới hạn mức, ghi quyết định |

| File/nhóm | Vai trò | Phụ trách đề xuất |
|---|---|---|
| backend/main.py, schemas.py, config.py, db.py, models.py, __init__.py | API/auth/transaction/persistence | TV1; schema cả hai |
| backend/rules.py | Phản hồi hai lượt, baseline | Cả hai; baseline TV2 |
| backend/import_data.py, data/curated_words.csv | Import, tải và audit dữ liệu | TV1 |
| frontend/index.html, style.css, app.js, i18n.js | UI và lựa chọn ngôn ngữ | TV1 |
| migrations/env.py, migrations/versions/0001_foundation.py, alembic.ini | Migration đầu tiên duy nhất | Cả hai |
| tests/ | PostgreSQL riêng, luật, importer, restart | Cả hai |
| pyproject.toml, .env.example, .gitignore, README.md | Setup, cấu hình, audit, đặc tả, bàn giao | Cả hai; feature TV2 |

Ứng dụng đạt các luồng kỹ thuật Tuần 1 đã kiểm chứng. Tình trạng dữ liệu công khai vẫn **CONDITIONAL** về nguồn gốc/quyền và chronology. Cập nhật Tuần 2 ở mục 11 bên dưới; chưa triển khai Tuần 3–5. Trước nghiên cứu công khai cần quy trình lưu giữ/xóa dữ liệu, HTTPS/Secure cookie và rate limit chung nếu nhiều worker.

## 11. Tuần 2 — audit và ETL lịch sử

Thực hiện tuần tự theo yêu cầu: chỉ chuyển task sau khi task hiện tại đạt PASS. Không huấn luyện/tối ưu mô hình trong Tuần 2.

### Nghiệm thu nền tảng Tuần 1

Chạy lại toàn bộ 26 tests ban đầu trên PostgreSQL: **26 passed, 0 skipped, 17,88 giây**; API health trả ok. Xác nhận auth, UUID, luật, lịch sử bền qua restart và quyền sở hữu trước khi viết pipeline. Điều kiện nguồn ExtraJeff vẫn tách riêng khỏi nghiệm thu ứng dụng.

### T08 — PASS: audit log vận hành

File mới: `pipelines/__init__.py`, `pipelines/audit_logs.py`, `tests/test_audit_logs.py`. Không đổi schema, API, frontend hoặc dữ liệu nguồn.

```powershell
.\.venv\Scripts\python.exe -m pipelines.audit_logs
```

Audit mở transaction **REPEATABLE READ, READ ONLY**, đặt timezone UTC và chỉ in tổng hợp, không in định danh/mật khẩu/token/đáp án. Kiểm tra 31 nhóm lỗi: khóa ngoại, trùng username/game/guess/request/events, trạng thái/thời gian, từ điển, feedback chữ lặp, outcome, event payload/source/schema/ownership, Hint/ví và timestamp có timezone. Event kết thúc có thể được ghi sau ended_at vài mili giây; không nhầm thời điểm ghi event với một guess sau khi ván đã kết thúc.

Kết quả thật lúc chạy: **1 tài khoản, 5 ván, 12 guesses, 26 events, 0 Hint, 0 wallet transactions**, cả 31 kiểm tra **0 vi phạm**, runtime **0,261 giây**. Một ván đủ điều kiện consent hiện tại. Số tài khoản không tự chứng minh số người tình nguyện độc lập. Game session là một UUID ván; không gán abandoned cho ván còn mở. Quy tắc cân ví hiện tại coi mọi giao dịch âm gắn game là phí Hint; khi mở rộng loại giao dịch cần cập nhật hợp đồng.

Hai tests audit đạt **2 passed, 1,66 giây**: chấp nhận vòng đời hợp lệ; phát hiện dữ liệu hỏng nhưng không tự sửa. Dữ liệu lỗi thử nghiệm chỉ nằm trong schema test riêng.

### T09 — môi trường và cách chạy

File mới ở T09: `pipelines/export_wordflow.py`, `pipelines/build_features.py`, `tests/test_export_wordflow.py`, `tests/test_clean_pipeline.py`. Sửa `pyproject.toml` để thêm extra `data` và đóng gói `pipelines`. T09 triển khai `--stage clean`; các stage tiếp theo được bổ sung lần lượt theo task bên dưới.

```powershell
.\.venv\Scripts\python.exe -m pip install -e '.[test,data]'
```

Dependency cố định: **PySpark 3.5.7, PyArrow 19.0.1**. Dùng Java 17, theo [tài liệu Spark 3.5](https://spark.apache.org/docs/3.5.7/), không dùng JDK 27 đang được cấu hình ở máy này. Phiên này đã tải JRE Temurin 17.0.20.1+1 vào `.runtime/java17` và xác minh checksum archive từ API Adoptium. Không thay đổi Java/PATH hệ thống.

Trên Windows, Hadoop client của Spark cần winutils.exe/hadoop.dll để thao tác file cục bộ ([Apache WindowsProblems](https://cwiki.apache.org/confluence/spaces/HADOOP2/pages/120730292/WindowsProblems)). Hai binary client 3.3.5 từ [repository tác giả cdarlint/winutils](https://github.com/cdarlint/winutils) đã đặt trong `.runtime/hadoop/bin`, không cài cluster. Đã xác minh Git blob; nguồn và SHA-256 nằm ở `.runtime/hadoop/manifest.json`:

- hadoop.dll: `d3dd64afdc85f2a7eb5345abf2ecaa744b0a157de40859313337d47f81ee1c7b`.
- winutils.exe: `a0ca6e358357c41ef56ebdb02c38e4a4d55da7ca7a13001678bb2ef7d644adea`.

Trên máy khác cần Java/client Windows phù hợp; `.runtime` không được quản lý trong Git. Linux không cần hai binary Windows. Các lệnh sau dùng runtime đã chuẩn bị **trên máy hiện tại**, không hardcode đường dẫn cá nhân trong mã pipeline:

```powershell
$env:JAVA_HOME=(Get-ChildItem .runtime/java17 -Directory | Select-Object -First 1 -ExpandProperty FullName)
$env:HADOOP_HOME=(Resolve-Path .runtime/hadoop).Path
$env:PATH="$env:HADOOP_HOME\bin;$env:JAVA_HOME\bin;$env:PATH"
$env:SPARK_LOCAL_IP='127.0.0.1'
$env:TEMP=(Resolve-Path .runtime/tmp).Path
$env:TMP=$env:TEMP
$env:SPARK_LOCAL_DIRS=Join-Path (Get-Location) '.runtime/spark'
# Cấu hình tiết kiệm bộ nhớ cho file ExtraJeff lớn.
$env:SPARK_MASTER='local[1]'
$env:SPARK_PARTITIONS='64'
$env:PYSPARK_SUBMIT_ARGS='--driver-memory 512m --conf spark.driver.extraJavaOptions=-XX:+UseSerialGC pyspark-shell'
```

Lần cài đầu thiếu chỗ trên ổ C đã được thử lại với TEMP/TMP trên E; không xóa file người dùng hay thay pagefile. Lần chạy ExtraJeff đầu với local[2]/heap 1 GB dừng vì Windows commit/pagefile; không coi lần đó thành công.

Export dùng schema Arrow tường minh và SQL stream theo batch 10.000 ván trong transaction chỉ đọc. Chỉ export consent còn hiệu lực/đúng phiên bản, grant trước ván, ván bắt đầu trước as-of; bỏ game có event synthetic. Không export username, password_hash, auth_sessions, solution_id hay secret word. Snapshot hồi cứu che ended_at/outcome và guesses sau as-of. Rút consent loại người chơi khỏi các lần export sau; snapshot cũ cần được kiểm tra lại trước sử dụng nghiên cứu.

```powershell
# Mỗi snapshot raw bất biến: chỉ chạy export khi đường dẫn chưa tồn tại.
$asOf=.\.venv\Scripts\python.exe -c "from datetime import datetime,timezone; print(datetime.now(timezone.utc).isoformat())"
.\.venv\Scripts\python.exe -m pipelines.export_wordflow --output data/raw/wordflow_v1 --as-of $asOf
```

Nếu snapshot đã có, dùng mốc từ manifest, không export đè:

```powershell
$asOf=(Get-Content data/raw/wordflow_v1/manifest.json -Raw | ConvertFrom-Json).as_of
.\.venv\Scripts\python.exe -m pipelines.build_features --input data/raw/wordflow_v1 --output data/processed/wordflow_v1 --source real --as-of $asOf --mode train --stage clean
.\.venv\Scripts\python.exe -m pipelines.build_features --input data/raw/wordle_preprocessed.csv --output data/processed/extrajeff_v1 --source extrajeff --as-of $asOf --mode train --stage clean
```

ETL đọc CSV/Parquet bằng schema tường minh, dùng biểu thức Spark SQL và phân vùng local. Không nạp dataset vào pandas/Python driver. Chỉ lấy một dòng aggregate metadata; collect trong test chỉ dùng fixture nhỏ có giới hạn. Spark Python worker từng thoát khi tạo RDD từ Python trong sandbox này; đường ETL đang dùng là đọc CSV/Parquet và SQL, không yêu cầu Python UDF/RDD. Kiểm thử dùng cùng định dạng đầu vào của pipeline.

Từ ExtraJeff giữ raw Trial/feedback/target, Unicode và external IDs; player_id có tiền tố extrajeff:, không gộp với UUID WordFlow. Trial 1–6 → thắng, >6 → thua theo quy ước nguồn; chỉ có target_trial_on_win trên ván thắng, không biến sentinel thua thành số lượt thật. Không tạo thời gian/Hint giả: các trường này null. started_at/ended_at public vẫn null, game_order_status=UNVERIFIED.

Từ WordFlow giữ source riêng, timestamp UTC và duration_ms là thời gian ván thực tế, không gọi là thời gian suy nghĩ. Chỉ ván won/lost hợp lệ có nhãn; active/abandoned để null. Dòng lỗi giữ validation_errors/validation_status=quarantine trong cùng dataset. Chỉ gộp duplicate giống hệt có khóa; giữ và quarantine các variant xung đột, không dropDuplicates tùy tiện.

Đầu ra: `player_game/` cho WordFlow hoặc `public_player_game/` cho ExtraJeff, một manifest/schema clean-v1, kèm ingested_at thật. content_checksum tổng hợp không tính ingested_at để so kết quả logic giữa các lần chạy. Output/raw không được ghi đè: nếu output đã hoàn tất, chỉ tái sử dụng khi fingerprint input/tham số và checksum file đầu ra còn khớp. Output thiếu manifest hoặc đổi đầu vào sẽ báo lỗi để người vận hành rà soát.

Kết quả thành phần trước lần chạy dữ liệu lớn: **33 passed, 0 skipped, 37,52 giây**, gồm 26 tests Tuần 1, 2 audit, 2 export, 3 Spark. Kiểm tra cả source isolation, null/Trial 0/1/6/7, feedback lỗi/empty, target 5/6 chữ, duplicate xung đột, không ghi đè raw, Parquet đọc lại và checksum hai lần tính độc lập. Có cảnh báo Starlette/AnyIO và thông báo Windows Access denied lúc shutdown Spark; exit code test là 0. Chưa suy kết quả fixture thành kết quả toàn bộ ExtraJeff.

Kết quả WordFlow thật: snapshot as_of **2026-10-25T08:25:57.662990+00:00**, export **1 ván** đủ consent; ETL **1 dòng vào → 1 hợp lệ, 0 quarantine**, thời gian **8,855 giây**. Đây không phải 5 ván đều được đồng ý nghiên cứu.

Kết quả ExtraJeff thật sau cấu hình local[1], heap 512 MB, SerialGC và 64 shuffle partitions: **6.877.046 dòng vào/ra**, **6.877.045 hợp lệ**, **1 quarantine**, **0 duplicate xung đột**, **0 dòng gộp/trừ do trùng**, runtime **414,489 giây**. Dòng quarantine có Trial=7 nhưng sáu hàng feedback chứa một hàng toàn xanh; giữ raw và không gán nhãn cho dòng này. Kiểm tra Tuần 1 chỉ đối chiếu tính nhất quán trên Trial thắng 1–6 nên không phát hiện trường hợp thua mâu thuẫn này.

Đã đọc lại Parquet bằng Spark: WordFlow 1 dòng, ExtraJeff 6.877.046 dòng. Chạy lại cùng input/output/tham số tái sử dụng output bất biến, cả hai checksum không đổi, không nhân đôi bản ghi. Đây là kiểm tra idempotence/cache integrity, không gọi runtime cached là benchmark ETL lần hai. Tính lại độc lập và so content_checksum được kiểm tra trên fixture CSV. File/metadata thật ở `data/raw/wordflow_v1/manifest.json`, `data/processed/wordflow_v1/manifest.json`, `data/processed/extrajeff_v1/manifest.json`; đều được ignore. `input_sha256` là fingerprint tổng hợp tên/file hash, khác với SHA-256 riêng của CSV gốc.

Trong các dòng public hợp lệ có **320 Game ID từ 196 tới 515**, mỗi ID có một target duy nhất. Đây mới là tính nhất quán nội bộ; chưa thay thế đối chiếu độc lập về thời gian.

### Điểm kiểm chứng thứ tự ExtraJeff

CSV/data card không có timestamp chơi. Đã kiểm tra độc lập API NYT: [11/01/2022](https://www.nytimes.com/svc/wordle/v2/2022-01-11.json) có days_since_launch=206/DRINK; [16/03/2022](https://www.nytimes.com/svc/wordle/v2/2022-03-16.json) có days_since_launch=270/CATER, khớp hai mốc trong nguồn. Đây chỉ là kiểm tra **chỉ số phát hành câu đố ở hai mốc**, không chứng minh thứ tự hoàn thành của từng người hoặc toàn bộ dataset. Không tự gán release date thành started_at/ended_at, không tự chọn giả định Game tăng dần để báo forecasting thật.

Theo mục V.1 yêu cầu người dùng Tuần 2, phải xác minh thứ tự Game trước khi dùng làm lịch sử. T10 đã đối chiếu đầy đủ như dưới đây; chưa triển khai model.

### T09 — PASS: nghiệm thu cuối

Chạy lại toàn bộ sau chỉnh sửa cuối: **33 passed, 0 skipped, 47,89 giây**. Hai output Parquet đã đọc lại đúng row count và chạy lại cùng đường dẫn với `reused=true`, checksum không đổi. Không xóa/sửa dữ liệu PostgreSQL, raw CSV hoặc xuất dữ liệu người chưa đủ consent.

### T10 — tạo lịch sử trước từng ván

Sửa `pipelines/build_features.py`, thêm `tests/test_history_features.py`; mở rộng test đối chiếu puzzle trong `tests/test_clean_pipeline.py`. Một entrypoint, không có pipeline trùng lặp.

Trước khi tạo feature public, đã đối chiếu **320/320 Game ID từ 196–515 và target tương ứng với API NYT**, tất cả khớp `days_since_launch`, `print_date`, `solution`. Không dùng trường `id` của API vì nó lệch một so với days_since_launch. Bằng chứng gắn với SHA-256 dataset clean tại `data/processed/extrajeff_v1/order_verification.json`, trạng thái **VERIFIED_PUZZLE_RELEASE_ORDER**.

Điều đã xác minh là **thứ tự phát hành câu đố**, không phải thời điểm chơi/hoàn thành của từng người. CSV không có timestamp hành vi; các trường target_started_at, target_ended_at, feature_cutoff_at public vẫn null, `gameplay_chronology_verified=false`. Không khẳng định chronological ground truth của hành vi hoặc tác động nhân quả từ dữ liệu này. Evaluation public sau này là dự đoán theo thứ tự puzzle; đánh giá thời gian chơi thực phải dùng WordFlow logs.

```powershell
.\.venv\Scripts\python.exe -m pipelines.build_features --input data/processed/extrajeff_v1 --output data/processed/extrajeff_v1/order_verification.json --stage verify-order
$asOf=(Get-Content data/raw/wordflow_v1/manifest.json -Raw | ConvertFrom-Json).as_of
.\.venv\Scripts\python.exe -m pipelines.build_features --input data/processed/wordflow_v1 --output data/processed/wordflow_features_v1 --as-of $asOf --mode train --stage features
.\.venv\Scripts\python.exe -m pipelines.build_features --input data/processed/extrajeff_v1 --output data/processed/extrajeff_features_v1 --as-of $asOf --mode train --stage features
```

`verify-order` chỉ lấy tối đa 1.000 dòng tổng hợp puzzle metadata, không collect lịch sử người chơi; gọi tối đa hai request đồng thời và cache bằng chứng. HTTP/target/ngày không khớp sẽ không mở gate feature. Không tải lại CSV. Output feature chỉ dùng dòng clean hợp lệ, target words/feedback không đi vào bảng predictors.

WordFlow dùng timeline gồm sự kiện bắt đầu ván và kết thúc ván won/lost. Khi timestamp bằng nhau, target đứng trước history end: bảo đảm **ended_at < target_started_at**. Mỗi history end tăng bộ đếm n; history đặt khóa 2n, target đặt 2n+1. Range window lấy đúng N history gần nhất và bỏ các target marker null, tránh join chéo/sinh mọi cặp ván. Public xếp Game số đã xác minh rồi lấy cửa sổ trước ván hiện tại. Các phép tính dùng Spark SQL, không Python UDF.

Feature `history-v1`:

| Nhóm | Công thức/giá trị thiếu |
|---|---|
| games_before | Tổng won/lost hợp lệ trước ván; cold-start 0 |
| n_last_5/10/20, wins_last_N | Số ván/số thắng trong tối đa N ván trước; không có thì 0 |
| win_rate_last_N | wins/n; n=0 → null, kèm missing; số mẫu là n_last_N |
| avg_guesses_last_N | Trung bình target_trial_on_win trên ván thắng trước đó; không có thắng → null, kèm _n/_missing; sentinel thua không vào mean |
| avg_duration_ms_last_N | Trung bình duration thực của ván WordFlow; public null, kèm _n/_missing |
| hint_rate_last_N | Tỷ lệ history game có hint_count>0; public null, không giả bằng 0 |
| difficulty_last_N, recent_difficulty | Trung bình/gần nhất mức đã ghi ở ván WordFlow; public null, không gán mức 1–5 từ Trial |
| result_std_last_N | Độ lệch chuẩn population của nhãn 0/1; cần >=2 ván, nếu thiếu null |
| streak, win_streak, loss_streak | Chuỗi won/lost gần nhất trước target; cold-start 0 |
| trend | Khi đủ 10 ván: win rate năm gần nhất trừ win rate năm liền trước; nếu thiếu null |
| feature_cutoff_at / feature_cutoff_game | WordFlow: max ended_at trong history, hoặc start−1µs khi cold-start; public: Game lớn nhất trước target, không giả timestamp |

`avg_duration_ms` là thời gian từ start đến end, bao gồm rời trang, không đồng nghĩa thời gian suy nghĩ hoặc tổng interval elapsed_ms. Đặc tả avg_elapsed_ms ở Tuần 1 là hướng đặc trưng từ guesses; bản export tổng hợp hiện tại không chứa tổng interval đó, nên không tự đổi tên duration thành elapsed hoặc bịa giá trị. Chưa dùng bất kỳ feature nào để train.

Label giữ riêng `target_is_win`, `target_trial_on_win`; ván active/abandoned không có nhãn. `candidate_difficulty` là mức đã quyết định trước target WordFlow, không phải kết quả; public để null. IDs, target timestamps và nhãn là metadata, không được đưa vào X khi train. Timestamp kết thúc target được giữ để split loại nhãn chưa biết tại cutoff ở bước sau.

`--mode train`: một dòng cho mỗi target game hợp lệ quan sát được, kể cả target chưa có nhãn (bước split sẽ chỉ lấy nhãn có thật). `--mode latest`: một profile/snapshot mỗi người tại as-of, target_game_id/nhãn null, không tạo game giả hoặc ghi DB.

Tests tính tay gồm 21 ván một người để chạm cửa sổ 20, hai ván người thứ hai, các ván chồng thời gian/ngang mốc của người thứ ba. Đạt zero-history, 5/10/20, trung bình chỉ trên wins, streak/trend/std, player isolation, ended-after/equal-start, current-label/future change không đổi predictors, latest bỏ game active, public thiếu time/hint không tự điền. Lần chạy bốn tests history sau bổ sung metadata target end: **4 passed, 29,80 giây**.

WordFlow thật đã tạo **1 dòng feature**, runtime **13,948 giây**; đây là dữ liệu ít lịch sử thật, không sinh thêm ván để làm đẹp feature. ExtraJeff đã tạo **6.877.045 dòng feature**, **977.510 user IDs**, runtime **196,137 giây**. Có 5.899.535 dòng với >=1 ván trước, 4.485.776 với >=5, 3.694.278 với >=10 và 2.819.344 với >=20. Đây là số dòng target có lịch sử, không phải số người tương ứng.

### T11 — PASS: feature contract và sanity checks

`quality` trong `pipelines/build_features.py`, kiểm thử tại `tests/test_history_features.py`, xuất `quality.json` bên cạnh feature dataset. Cả WordFlow và toàn bộ ExtraJeff đều **PASS, tất cả violation count bằng 0**: bounds, missing flags, số mẫu, streak/trend, cutoff, duplicate keys và trường public không có căn cứ. Test cố ý làm sai feature được phát hiện. ExtraJeff có 6.506.636 nhãn thắng và 370.409 nhãn thua; toàn bộ candidate_difficulty là null. Không thể đánh giá drift theo difficulty cho nguồn này vì thiếu trường nguồn.

Whitelist `PREDICTORS` có 62 tên; danh sách cụ thể được ghi trong quality/split manifest. IDs, source, nhãn, timestamps, target words/feedback không đi vào X. `avg_guesses` trên wins được ghi rõ trong hợp đồng, không dùng sentinel thua làm số lượt đoán.

### T12 — PASS: temporal split và player holdout

`tests/test_splits.py` kiểm tra cutoff, loại nhãn chưa biết tại ranh giới, unfinished/future, player holdout ổn định và lỗi cutoff. WordFlow dùng **target_started_at thực**, loại train/validation targets kết thúc từ ranh giới trở đi. Public dùng **ngày phát hành puzzle đã xác minh**, không gọi đây là thời gian người chơi thật. Tất cả output immutable, có checksum, schema và tham số; scaler/imputer chưa được fit.

| Nguồn / split | Train | Validation | Test | Khác |
|---|---:|---:|---:|---|
| ExtraJeff temporal | 4.612.849 | 1.176.758 | 1.087.438 | Cutoff 2022-07-12 / 2022-09-14 UTC |
| ExtraJeff player holdout — người | 782.012 | 97.949 | 97.549 | Hash namespace/player/seed=42, không overlap |
| WordFlow snapshot | 0 | 0 | 0 | 1 target unlabeled |

ExtraJeff split runtime **132,351 giây**, duplicate keys/player overlap đều 0. Group holdout là cột chia bổ sung, không thay thế temporal split. Các ván có nhãn test trước target test sau có thể tham gia history as-of của target sau; chúng không tham gia fit train. WordFlow chưa đủ nhãn cho đánh giá mô hình; public chỉ sẵn sàng cho benchmark offline theo thứ tự puzzle, không chứng minh dự đoán hành vi theo thời gian chơi thực.

```powershell
$asOf=(Get-Content data/raw/wordflow_v1/manifest.json -Raw | ConvertFrom-Json).as_of
.\.venv\Scripts\python.exe -m pipelines.build_features --input data/processed/extrajeff_features_v1 --output data/processed/extrajeff_features_v1/quality.json --stage quality
.\.venv\Scripts\python.exe -m pipelines.build_features --input data/processed/extrajeff_features_v1 --output data/processed/extrajeff_split_v1 --stage split --as-of $asOf --train-before 2022-07-12T00:00:00Z --validation-before 2022-09-14T00:00:00Z --seed 42
.\.venv\Scripts\python.exe -m pipelines.build_features --input data/processed/wordflow_features_v1 --output data/processed/wordflow_split_v1 --stage split --as-of $asOf --train-before 2026-10-24T00:00:00Z --validation-before 2026-10-25T00:00:00Z --seed 42
```

### T13 — PASS: synthetic benchmark tách biệt

`pipelines/generate_synthetic.py`, `tests/test_synthetic.py`. Chạy thật seed=42, **100 players × 20 games = 2.000 games**, **8.077 guesses**, **14.370 events**, **394 hints**, **2.394 wallet entries**. Namespace `syn_...`, source=synthetic; không ghi vào database thật, không trộn với real/public evaluation. Test sinh hai lần độc lập so checksum nội dung từng bảng, kiểm tra giới hạn sáu lượt, thời gian, số dư không âm, unique event và từ chối ghi đè: **1 passed, 21,64 giây**.

Runtime đo thật: generator **8,359s**, clean **8,594s**, history **11,913s**. Clean 2.000 valid / 0 quarantine; quality PASS tất cả violations=0. Mức 14k events được chọn theo giới hạn RAM/commit hiện tại; không khẳng định đã benchmark synthetic 100k/1m. Full ExtraJeff clean khoảng **16.592 rows/s**, history khoảng **35.062 rows/s**, tính từ wall time từng stage đã đo; chưa đo peak RSS nên không đưa số RAM đỉnh. Spark driver heap cấu hình 512 MB không đồng nghĩa tổng RAM process là 512 MB.

```powershell
.\.venv\Scripts\python.exe -m pipelines.generate_synthetic --players 100 --games-per-player 20 --seed 42 --output data/raw/synthetic_v1 --format parquet
.\.venv\Scripts\python.exe -m pipelines.build_features --input data/raw/synthetic_v1 --output data/processed/synthetic_v1 --stage clean --source synthetic --as-of $asOf --mode train
.\.venv\Scripts\python.exe -m pipelines.build_features --input data/processed/synthetic_v1 --output data/processed/synthetic_features_v1 --stage features --as-of $asOf --mode train
.\.venv\Scripts\python.exe -m pipelines.build_features --input data/processed/synthetic_features_v1 --output data/processed/synthetic_features_v1/quality.json --stage quality
```

### T14 — playtest tự nguyện và quyền dữ liệu

Hướng dẫn consent ngắn: “Trò chơi lưu lịch sử để bạn chơi tiếp. Bạn có thể tự nguyện cho phép nghiên cứu lịch sử chơi dưới mã tài khoản, từ thời điểm đồng ý. Không cần tên thật, email hay tài khoản xã hội. Bạn vẫn chơi được khi từ chối; có thể rút lại, tải dữ liệu hoặc yêu cầu xóa.” Mã UUID tài khoản bền qua đăng nhập; không tạo ID người mới mỗi phiên. Khuyến nghị dùng biệt danh không chứa thông tin định danh trực tiếp; username và UUID là dữ liệu giả danh, không tuyên bố vô danh tuyệt đối.

Kế hoạch vận hành: người phụ trách trực tiếp mời **20–50 tình nguyện viên**; giải thích consent trước khi chọn checkbox, không chọn hộ. Mời mỗi người chơi >=5, nếu thuận tiện >=10 ván qua nhiều phiên trong khoảng 7–14 ngày, không ép hoàn thành. Nhóm phát triển kiểm tra audit/coverage mỗi ngày; không dùng bot/synthetic để tăng người thật. Chưa gửi lời mời hoặc xác nhận bất kỳ tình nguyện viên nào trong phiên triển khai này. **Mục tiêu tuyển người chưa đạt**, cần người phụ trách tổ chức tuyển và chờ người thật chơi.

Audit mới nhất (2026-10-25): **1 tài khoản**, **6 ván**, **12 guesses**, **29 events**; **1 tài khoản có consent**, **2 ván đủ consent**, **0 ván đủ consent kết thúc won/lost**, **0 tài khoản >=5/10 ván đủ consent**. Cửa sổ quan sát đủ consent: **07:53:45–08:33:42 UTC**. Số tình nguyện viên được xác minh: **chưa biết**; tài khoản không phải bằng chứng số con người. Database có thể tiếp tục thay đổi khi người dùng chơi. Không đánh đồng audit mới với snapshot immutable 08:25:57 (chỉ 1 ván) đã dùng cho các stage T09–T12.

```powershell
.\.venv\Scripts\python.exe -m pipelines.audit_logs
```

Quyền dữ liệu trên giao diện: đăng nhập → **Dữ liệu của bạn** bên dưới tùy chọn nghiên cứu → **Tải dữ liệu của tôi** hoặc **Xóa tài khoản của tôi**. Xóa cần nhập lại mật khẩu và xác nhận bằng nút submit; không tự xóa bằng tải trang. API `GET /api/v1/me/data` chỉ trả tài khoản đang xác thực, không trả password/session hashes, solution_id hoặc decision_json. `DELETE /api/v1/me/account` nhận `{ "password": "mật khẩu của chính bạn" }`, dùng cookie đăng nhập và Origin tin cậy; xóa nguyên tử dữ liệu phụ thuộc và mọi session của chính tài khoản. Không có tham số chọn tài khoản khác. Test chỉ xóa tài khoản fixture trong schema PostgreSQL riêng; chưa xóa tài khoản production.

Rút consent chặn export nghiên cứu tiếp theo; không tự xóa lịch sử vận hành. Export/xóa tài khoản vận hành không tự sửa các snapshot nghiên cứu đã xuất. Chính sách cho bản đã xuất: người chơi gửi UUID qua kênh riêng đang liên hệ với người phụ trách; người phụ trách xác minh quyền sở hữu trước khi đóng tài khoản, xác định mọi snapshot chứa UUID, ngừng dùng các snapshot đó và tái xuất phiên bản mới không chứa người đã rút/xóa. Bản cũ hạn chế truy cập, xử lý xóa theo chính sách lưu trữ của nhóm; kiểm tra cả bản sao lưu. Chưa có mô hình cần unlearn. Không công khai export cá nhân hoặc raw user IDs trong báo cáo. Chỉ người phụ trách được tiếp cận raw/snapshot trên máy; không commit file nặng, thông tin đăng nhập hoặc dữ liệu cá nhân.

T14 có triển khai quyền dữ liệu, kế hoạch và blocker minh bạch theo gate của Skill; **chưa hoàn thành chiến dịch thu thập người thật**. Nghiệm thu kỹ thuật và nghiệm thu đủ mẫu nghiên cứu là hai kết quả riêng; không dùng các số synthetic/public làm mẫu WordFlow thật.

### Bàn giao và nghiệm thu cuối Tuần 2

| Task | Kết quả | Bằng chứng chính |
|---|---|---|
| T08 audit | PASS | 31 checks, không tự sửa raw; audit operational mới nhất mọi violation=0 |
| T09 ETL | PASS | Full CSV 6.877.046 rows, quarantine 1, đọc lại và immutable reuse |
| T10 history | PASS | Cửa sổ 5/10/20, tính tay, overlap/equal-time, đổi future/current labels không đổi X |
| T11 contract | PASS | Quality WordFlow/ExtraJeff/synthetic, whitelist predictors, corruption detection |
| T12 split | PASS | Temporal + group holdout, không duplicate/overlap, purge label theo cutoff |
| T13 synthetic | PASS | Deterministic hai lần độc lập, 14.370 events benchmark riêng |
| T14 playtest readiness | PASS theo gate kế hoạch + blocker | Consent, own export/delete, coverage, kế hoạch; tuyển 20–50 người chưa đạt |

**Hoàn thành phần kỹ thuật Tuần 2 theo gate cho phép “real data thu được hoặc có kế hoạch và blocker minh bạch”. Chưa hoàn thành thu thập đủ mẫu nghiên cứu WordFlow**, chưa có cơ sở đánh giá AI trên người chơi thật. Không coi dữ liệu public có chronology hành vi đã chứng minh. Chưa triển khai Tuần 3 hoặc huấn luyện/tối ưu mô hình.

Nghiệm thu cuối: **42 passed, 0 skipped, 56,34 giây** (cả PostgreSQL thật, Spark và tests Tuần 1). `pip check`: không lỗi dependencies; `compileall backend pipelines`: exit 0. Chrome headless với API giả lập trong tab riêng: giao diện Anh/Việt, mở/hủy dialog xác nhận, không gửi DELETE khi mở/hủy, 26 phím chữ, 5 cột lịch sử, không tràn ngang ở 375/1280px, zero JS exceptions. Không tạo/xóa account production trong browser test. Vẫn có cảnh báo deprecated AnyIO và thông báo Windows “Access denied” lúc Spark shutdown dù exit code tests=0; không che các cảnh báo đó.

Đã nạp mã mới tại **http://localhost:8000**: health 200, cả hai route quyền dữ liệu có trong API đang phục vụ, truy cập export khi chưa đăng nhập trả 401. SHA-256 CSV raw kiểm tra lại cuối phiên vẫn là `0d6727d15c33f8fa842e02c8d5ea1979c417fcb52b4bf4ecb377ee5ff8a5dafc`.

```powershell
# Thiết lập Java/Hadoop/Spark/TEMP theo phần T09 trước khi chạy:
$pgPass=(Get-Content .runtime/pg-password -Raw).Trim()
$env:TEST_DATABASE_URL="postgresql+psycopg://wordflow:${pgPass}@127.0.0.1:55432/postgres"
.\.venv\Scripts\python.exe -m pytest -q --basetemp=.runtime/pytest-review --tb=short
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m compileall -q backend pipelines
```

File chính được thêm: `pipelines/{audit_logs,export_wordflow,build_features,generate_synthetic}.py`, `backend/privacy.py`; tests audit/export/clean/history/splits/synthetic/privacy. File sửa: `pyproject.toml`, `backend/main.py`, `backend/schemas.py`, `frontend/{index.html,app.js,i18n.js}`, README. Không thay schema database, không viết lại frontend/backend Tuần 1. Raw CSV giữ nguyên, dataset outputs nằm trong thư mục ignore và có manifest/checksum. Entrypoint ETL duy nhất là `python -m pipelines.build_features`; exporter và generator là bước chuẩn bị input độc lập.

Ví dụ feature cold-start đã ẩn danh từ snapshot thật: `games_before=0`, `n_last_5/10/20=0`, `wins_last_5/10/20=0`, `win_rate_last_5/10/20=null` và missing=true, `trend=null`, `target_is_win=null`. Không suy diễn nhãn thua cho abandoned. Feature fixture tính tay được giữ trong tests để reviewer kiểm tra trường hợp đủ 20 ván mà không công khai lịch sử cá nhân.

Bước tiếp theo thuộc vận hành Tuần 2: tuyển người tự nguyện, chờ nhiều ván hoàn thành, chạy audit và export một version/as-of mới rồi chạy clean → features → quality → split trên version đó. Chỉ cân nhắc mô hình ở Tuần 3 sau khi người phụ trách xác nhận phạm vi và đủ nhãn; không dùng synthetic để lấp thiếu nhãn thật.
