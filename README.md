# WordFlow AI

**WordFlow AI** là nền tảng trò chơi đoán từ tiếng Anh theo cơ chế Wordle, kết hợp phân tích lịch sử hành vi người chơi và các phương pháp Machine Learning để nghiên cứu khả năng cá nhân hóa trải nghiệm chơi game.

Dự án kết hợp ứng dụng web, hệ thống lưu trữ dữ liệu, pipeline xử lý dữ liệu lớn và các mô hình phân tích hành vi người chơi.

---

## 1. Tổng quan dự án

### Mục tiêu

- Xây dựng trò chơi Wordle có tài khoản và lưu trữ lịch sử người chơi.
- Thu thập và quản lý dữ liệu hành vi trong quá trình chơi.
- Xây dựng pipeline làm sạch, xử lý và trích xuất đặc trưng từ dữ liệu.
- Phân tích hành vi và khả năng thắng của người chơi bằng Machine Learning.
- Nghiên cứu phân nhóm người chơi để hỗ trợ cá nhân hóa trải nghiệm.
- Đánh giá các chiến lược cá nhân hóa dựa trên dữ liệu lịch sử.

### Công nghệ sử dụng

| Thành phần | Công nghệ |
|---|---|
| Backend | Python, FastAPI |
| Frontend | HTML, CSS, JavaScript |
| Database | PostgreSQL |
| ORM | SQLAlchemy |
| Database migration | Alembic |
| Data processing | Pandas, NumPy, PyArrow |
| Big Data | Apache Spark / PySpark |
| Machine Learning | Scikit-learn |
| Models | Logistic Regression, KMeans |
| Model serialization | Joblib |
| Testing | Pytest, HTTPX |
| Notebook | Jupyter Notebook |

---

## 2. Kiến trúc hệ thống

WordFlow AI được chia thành các thành phần chính:

```text
                         WORDFLOW AI
                              |
             +----------------+----------------+
             |                |                |
          FRONTEND          BACKEND          DATA/ML
             |                |                |
       HTML/CSS/JS         FastAPI          Pipelines
             |                |                |
             |          Business Logic      ETL
             |                |                |
             |        +-------+-------+     Feature Engineering
             |        |       |       |         |
             |      Player   Game    Hint    Machine Learning
             |        |       |       |         |
             +--------+-------+-------+         |
                      |                         |
                  PostgreSQL                Model Artifacts
                      |                         |
                      +-----------+-------------+
                                  |
                         Behavior Analysis
                         & Personalization
```

### Luồng hoạt động

1. Người chơi truy cập giao diện web.
2. Frontend gửi yêu cầu đến FastAPI.
3. Backend xử lý tài khoản, phiên chơi, trò chơi, lượt đoán và Hint.
4. PostgreSQL lưu trữ dữ liệu người chơi và lịch sử hoạt động.
5. Pipeline trích xuất, làm sạch và xử lý dữ liệu.
6. Machine Learning phân tích hành vi và xây dựng mô hình.
7. Kết quả mô hình được sử dụng trong phạm vi cá nhân hóa đã triển khai hoặc các thực nghiệm nghiên cứu tương ứng.

**Lưu ý:** Hybrid Recommendation Engine hiện là hướng thực nghiệm riêng, chưa tích hợp vào backend. Journey Rules và Hint Policy của ứng dụng chính được giữ độc lập với các thực nghiệm Hybrid.

---

## 3. Cấu trúc thư mục

```text
WORDFLOW-AI/
│
├── backend/
│   ├── main.py
│   ├── config.py
│   ├── db.py
│   ├── models.py
│   ├── schemas.py
│   ├── rules.py
│   │
│   ├── scripts/
│   └── services/
│       ├── personalization.py
│       └── real_personalization.py
│
├── frontend/
│   ├── index.html
│   ├── style.css
│   ├── app.js
│   └── ...
│
├── migrations/
│   └── versions/
│
├── pipelines/
│   ├── analytics/
│   └── ...
│
├── scripts/
│
├── tests/
│
├── data/
│   └── curated_words.csv
│
├── artifacts/
│   └── wordflow_personalization_v2.joblib
│
├── reports/
│
├── notebooks/
│   └── ...
│
├── alembic.ini
├── pyproject.toml
├── requirements.txt
├── .env.example
├── .gitignore
└── README.md
```

Một số file dữ liệu, model, notebook và script có thể nằm trong các thư mục con khác tùy phiên bản dự án.

### Vai trò các thành phần

| Thư mục | Chức năng |
|---|---|
| `backend/` | API, xử lý nghiệp vụ, database và dịch vụ cá nhân hóa |
| `frontend/` | Giao diện trò chơi |
| `migrations/` | Quản lý thay đổi cấu trúc database |
| `pipelines/` | ETL, feature engineering, phân tích và thực nghiệm |
| `scripts/` | Các script hỗ trợ vận hành và kiểm tra |
| `tests/` | Kiểm thử hệ thống |
| `data/` | Dữ liệu được quản lý trong repository và dữ liệu đầu vào cần thiết |
| `artifacts/` | Các model đã huấn luyện và artifact được sử dụng |
| `reports/` | Báo cáo và kết quả phân tích |
| `notebooks/` | Thực nghiệm và trực quan hóa dữ liệu |

---

# 4. Yêu cầu môi trường

Môi trường phát triển được sử dụng cho dự án:

- Windows 10/11.
- Python 3.13.x.
- PostgreSQL 17.
- Git.
- Java phù hợp với phiên bản PySpark khi chạy Spark.
- RAM khuyến nghị từ 8 GB trở lên; nên có 16 GB nếu chạy các tác vụ dữ liệu lớn.

Kiểm tra Python:

```powershell
python --version
```

Kiểm tra Git:

```powershell
git --version
```

Kiểm tra PostgreSQL:

```powershell
psql --version
```

---

# 5. Cài đặt dự án

## Bước 1. Clone repository

```powershell
git clone -b QuangLong https://github.com/AnhHuy2910/WORDFLOW-AI.git

cd WORDFLOW-AI
```

Nếu đã có repository trên máy, chỉ cần mở terminal tại thư mục gốc dự án.

## Bước 2. Tạo Python virtual environment

```powershell
python -m venv .venv
```

Kích hoạt môi trường:

```powershell
.\.venv\Scripts\Activate.ps1
```

Nếu PowerShell không cho phép kích hoạt:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

Kiểm tra:

```powershell
python --version
```

## Bước 3. Cài đặt dependencies

Nâng cấp pip:

```powershell
python -m pip install --upgrade pip
```

Cài đặt thư viện:

```powershell
python -m pip install -r requirements.txt
```

Các thư viện chính được khai báo trong `requirements.txt` và `pyproject.toml`.

---

# 6. Cấu hình PostgreSQL

WordFlow AI sử dụng PostgreSQL để lưu trữ dữ liệu.

## Bước 1. Khởi động PostgreSQL

Đảm bảo PostgreSQL đang chạy.

Trên máy Windows, có thể kiểm tra service:

```powershell
Get-Service *postgres*
```

Kiểm tra kết nối:

```powershell
psql -h 127.0.0.1 -p 5432 -U postgres -d postgres
```

Cổng `5432` là cổng mặc định. Nếu PostgreSQL của bạn sử dụng cổng khác, hãy thay đổi cho phù hợp.

## Bước 2. Tạo database

Trong PostgreSQL:

```sql
CREATE DATABASE wordflow;
```

Nếu database đã tồn tại, không cần tạo lại.

## Bước 3. Tạo file môi trường

Sao chép file mẫu:

```powershell
Copy-Item .env.example .env
```

Nếu `.env` đã tồn tại, không ghi đè file cấu hình hiện tại.

Mở `.env` và cấu hình các biến cần thiết:

```dotenv
DATABASE_URL=postgresql+psycopg://USER:PASSWORD@127.0.0.1:5432/wordflow

COOKIE_SECURE=false

ALLOWED_ORIGINS=["http://localhost:8000","http://127.0.0.1:8000"]

POLICY=fixed
```

Thay `USER` và `PASSWORD` bằng tài khoản PostgreSQL của bạn.

Không đưa `.env` lên GitHub.

---

# 7. Khởi tạo database

Sau khi cấu hình kết nối PostgreSQL, chạy migration:

```powershell
python -m alembic upgrade head
```

Lệnh này cập nhật cấu trúc database theo các migration hiện có.

Kiểm tra phiên bản migration:

```powershell
python -m alembic current
```

Không tự ý xóa database hoặc chạy downgrade trên database đang chứa dữ liệu thực.

---

# 8. Chuẩn bị dữ liệu từ điển

WordFlow AI sử dụng dữ liệu từ điển để xác thực từ đoán và lựa chọn đáp án.

Repository có lưu:

```text
data/curated_words.csv
```

Một số dữ liệu đầu vào và dữ liệu runtime không được đưa lên GitHub, vì vậy khi thiết lập trên máy mới cần chuẩn bị lại các file tương ứng.

Đối với Wordle Word Dataset, nguồn được sử dụng trong quá trình phát triển:

https://github.com/steve-kasica/wordle-words

Tải dữ liệu:

```powershell
New-Item -ItemType Directory -Force data/raw | Out-Null

Invoke-WebRequest `
  -Uri "https://raw.githubusercontent.com/steve-kasica/wordle-words/master/wordle.csv" `
  -OutFile "data/raw/wordle.csv"
```

Kiểm tra dữ liệu trước khi import:

```powershell
python -m backend.import_data dictionary-audit data/raw/wordle.csv
```

Import từ điển:

```powershell
python -m backend.import_data dictionary data/raw/wordle.csv --activate-source --license-evidence "User authorized local coursework use; upstream license remains unverified"
```

Việc import lại cần tuân theo cơ chế importer của dự án để tránh nhân đôi dữ liệu.

**Lưu ý về nguồn dữ liệu:** quyền sử dụng upstream cần được kiểm tra riêng trước khi phân phối công khai.

---

# 9. Chạy ứng dụng WordFlow AI

Đây là cách chạy ứng dụng chính.

Mở terminal tại thư mục gốc dự án.

Đảm bảo:

- Virtual environment đã được kích hoạt.
- PostgreSQL đang chạy.
- Database đã được tạo.
- File `.env` đã cấu hình.
- Migration đã hoàn thành.
- Dữ liệu từ điển đã được chuẩn bị.

## Khởi động Backend

```powershell
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

Nếu khởi động thành công, API sẽ chạy tại:

```text
http://127.0.0.1:8000
```

## Truy cập Frontend

Mở trình duyệt:

```text
http://localhost:8000
```

Frontend được phục vụ bởi FastAPI, do đó không cần chạy một server frontend riêng hoặc cài Node.js chỉ để chạy giao diện chính.

## Kiểm tra API

Health check:

```text
http://localhost:8000/api/v1/health
```

OpenAPI schema:

```text
http://localhost:8000/openapi.json
```

## Dừng ứng dụng

Trong terminal đang chạy Uvicorn:

```text
Ctrl + C
```

---

# 10. Chức năng ứng dụng

## 10.1. Quản lý người chơi

- Đăng ký tài khoản.
- Đăng nhập và đăng xuất.
- Quản lý phiên đăng nhập.
- Lưu thông tin người chơi.
- Lưu lịch sử trò chơi.
- Quản lý consent nghiên cứu.

## 10.2. Wordle Game

- Đoán từ tiếng Anh gồm năm ký tự.
- Tối đa sáu lượt đoán.
- Kiểm tra từ hợp lệ.
- Phản hồi chữ đúng vị trí, đúng chữ sai vị trí và chữ không khớp.
- Hỗ trợ chữ lặp.
- Khôi phục ván đang chơi.
- Lưu kết quả thắng, thua hoặc bỏ ván.

## 10.3. Journey

Hệ thống Journey quản lý tiến trình chơi qua các mức độ khó từ 1 đến 5.

Các chức năng liên quan:

- Theo dõi tiến trình.
- Xử lý kết quả thắng/thua.
- Chọn lại mức độ theo luật Journey.
- Lưu thông tin ván chơi.

Journey Rules thuộc logic của ứng dụng chính, không phụ thuộc vào thực nghiệm Hybrid.

## 10.4. Hint

Hệ thống Hint hỗ trợ người chơi trong quá trình chơi.

Các thành phần liên quan:

- Hint API.
- Hint Policy.
- Lưu lịch sử sử dụng Hint.
- Ghi nhận chi phí và kết quả Hint.
- Theo dõi các sự kiện liên quan đến Hint.

## 10.5. Lịch sử và dữ liệu người chơi

Hệ thống lưu các thông tin phục vụ phân tích hành vi:

- Số ván chơi.
- Kết quả từng ván.
- Độ khó.
- Số lượt đoán.
- Thời gian và sự kiện liên quan.
- Lịch sử Hint.
- Các đặc trưng hành vi được trích xuất từ dữ liệu.

---

# 11. Pipeline xử lý dữ liệu

Pipeline là thành phần phục vụ nghiên cứu dữ liệu và Machine Learning.

Luồng tổng quát:

```text
Raw Data
   |
   v
Data Validation
   |
   v
Data Cleaning
   |
   v
Data Transformation
   |
   v
Feature Engineering
   |
   v
Dataset Splitting
   |
   v
Model Training
   |
   v
Model Evaluation
   |
   v
Model Artifacts & Reports
```

### Các công việc chính

1. Trích xuất dữ liệu từ nguồn phù hợp.
2. Kiểm tra chất lượng dữ liệu.
3. Làm sạch và chuẩn hóa.
4. Xây dựng đặc trưng hành vi.
5. Tạo tập dữ liệu phục vụ huấn luyện.
6. Chia train, validation và test.
7. Huấn luyện và đánh giá mô hình.
8. Lưu artifact và báo cáo.

### Nguyên tắc xử lý dữ liệu

- Không sử dụng dữ liệu tương lai để dự đoán hành vi trong quá khứ.
- Tách dữ liệu theo thời gian hoặc người chơi phù hợp với mục tiêu thực nghiệm.
- Phân biệt dữ liệu người chơi thật và dữ liệu mô phỏng.
- Không sử dụng dữ liệu chưa có consent hợp lệ cho mục đích nghiên cứu tương ứng.
- Không đưa dữ liệu nhạy cảm hoặc thông tin đăng nhập vào artifact.

Một số dữ liệu đầu vào và kết quả trung gian nằm ngoài GitHub do được loại trừ trong `.gitignore`.

---

# 12. Machine Learning và cá nhân hóa

Dự án có các hướng nghiên cứu Machine Learning chính.

## 12.1. Logistic Regression

Mục tiêu:

Dự đoán khả năng thắng của người chơi dựa trên các đặc trưng hành vi.

Đầu vào có thể bao gồm:

- Lịch sử kết quả.
- Số lượt đoán.
- Độ khó.
- Tần suất Hint.
- Các đặc trưng hành vi theo cửa sổ lịch sử.

Quy trình:

```text
Player History
      |
      v
Feature Engineering
      |
      v
Preprocessing
      |
      v
Logistic Regression
      |
      v
Win Probability
      |
      v
Evaluation
```

## 12.2. KMeans

KMeans được sử dụng để phân nhóm người chơi dựa trên đặc trưng hành vi.

Mục tiêu:

- Nhận diện các nhóm hành vi.
- Phân tích sự khác biệt giữa các nhóm.
- Hỗ trợ nghiên cứu chiến lược Hint phù hợp.

Quy trình:

```text
Player Features
      |
      v
StandardScaler
      |
      v
KMeans Clustering
      |
      v
Cluster Analysis
      |
      v
Hint Strategy Mapping
```

## 12.3. Personalization Service

Các thành phần cá nhân hóa được triển khai trong backend cần tuân theo điều kiện áp dụng của từng service.

Model artifact hiện được sử dụng trong dự án:

```text
artifacts/wordflow_personalization_v2.joblib
```

Artifact phải được đặt đúng đường dẫn và tương thích với phiên bản code đang sử dụng.

Không thay thế hoặc tự động huấn luyện lại model chỉ bằng cách chạy ứng dụng.

**Giới hạn:** Personalization Service hiện có phạm vi áp dụng theo điều kiện cohort và lịch sử người chơi. Không được mặc định rằng mọi người chơi thật đều đang được cá nhân hóa bằng mô hình.

## 12.4. Hybrid Recommendation Engine

Hybrid là hướng thực nghiệm nghiên cứu riêng.

- Chạy và đánh giá trong notebook.
- Không tích hợp vào backend hiện tại.
- Không thay đổi Journey Rules.
- Không thay đổi Hint Policy.
- Không thay đổi database hoặc hành vi trò chơi hiện tại.

---

# 13. Chạy notebook và thực nghiệm

Cài Jupyter nếu môi trường chưa có:

```powershell
python -m pip install jupyterlab
```

Khởi động:

```powershell
python -m jupyter lab
```

Sau đó mở notebook trong thư mục `pipelines/` hoặc thư mục notebook tương ứng.

Khi chạy notebook:

1. Chọn đúng Python kernel của `.venv`.
2. Kiểm tra đường dẫn dự án.
3. Kiểm tra dữ liệu đầu vào.
4. Kiểm tra artifact cần thiết.
5. Chạy lần lượt các cell.
6. Lưu kết quả vào thư mục output phù hợp.

Không chạy notebook với dữ liệu hoặc database thật nếu chưa kiểm tra rõ các cell có thao tác ghi dữ liệu.

---

# 14. Chạy kiểm thử

Chạy toàn bộ test:

```powershell
python -m pytest -q
```

Chạy một file test cụ thể:

```powershell
python -m pytest tests/test_api.py -q
```

Chạy test có coverage:

```powershell
python -m pytest --cov=backend --cov-report=term-missing
```

### Kiểm thử PostgreSQL

Các bài kiểm thử tích hợp database cần database kiểm thử riêng.

Không cấu hình `TEST_DATABASE_URL` trỏ đến database đang sử dụng thật.

Trước khi chạy test có thao tác ghi:

- Kiểm tra database đích.
- Kiểm tra cấu hình môi trường.
- Đảm bảo database kiểm thử được tách biệt.
- Sao lưu dữ liệu quan trọng.

### Trạng thái kiểm thử

Không mặc định toàn bộ test suite đều PASS chỉ vì ứng dụng khởi động thành công.

Kết quả kiểm thử cần được cập nhật theo lần chạy thực tế trên phiên bản code hiện tại.

---

# 15. Các lỗi thường gặp

| Lỗi | Nguyên nhân có thể | Cách xử lý |
|---|---|---|
| Không tìm thấy Python | Python chưa có trong PATH | Dùng Python executable hoặc `.venv` |
| Không cài được thư viện | Phiên bản Python/dependency không tương thích | Kiểm tra `requirements.txt` |
| PostgreSQL connection refused | Database chưa chạy hoặc sai port | Kiểm tra service và `DATABASE_URL` |
| Database does not exist | Chưa tạo database | Tạo database theo cấu hình |
| Missing table | Chưa chạy migration | Chạy `python -m alembic upgrade head` |
| Port 8000 đang được sử dụng | Có ứng dụng khác đang chạy | Dừng tiến trình cũ hoặc chọn port khác và cập nhật cấu hình |
| Không tìm thấy dữ liệu | Dữ liệu bị loại khỏi Git | Chuẩn bị lại dữ liệu đầu vào |
| Không load được model | Thiếu artifact hoặc sai phiên bản | Kiểm tra đường dẫn và model version |
| PySpark không chạy | Thiếu Java hoặc cấu hình môi trường | Kiểm tra Java và PySpark |
| Test database lỗi | Cấu hình test database chưa đúng | Kiểm tra `TEST_DATABASE_URL` và quyền truy cập |

---

# 16. Bảo mật và dữ liệu

Các file sau không được commit lên GitHub:

```text
.env
.venv/
venv/
__pycache__/
.pytest_cache/
data/raw/
data/processed/
data/synthetic/
backups/
*.db
*.sqlite
*.dump
*.sql
*.pem
*.key
```

Một số artifact và dữ liệu nghiên cứu cũng được loại trừ theo `.gitignore`.

### Nguyên tắc

- Không commit mật khẩu PostgreSQL.
- Không commit API key hoặc token.
- Không commit dữ liệu cá nhân chưa được phép công khai.
- Không sử dụng database production làm database test.
- Không đưa dữ liệu người chơi thật vào notebook công khai nếu chưa được phép.
- Không xóa dữ liệu gốc khi chưa có kế hoạch sao lưu.

---

# 17. Git workflow

Repository:

https://github.com/AnhHuy2910/WORDFLOW-AI

Nhánh làm việc:

```text
QuangLong
```

Kiểm tra nhánh:

```powershell
git branch --show-current
```

Cập nhật code:

```powershell
git add -A
git commit -m "Describe your changes"
git push origin QuangLong
```

Nếu remote của bạn có tên `target` thay vì `origin`:

```powershell
git push target QuangLong
```

Kiểm tra trạng thái:

```powershell
git status
```

Không sử dụng `git push --force` nếu chưa thống nhất với các thành viên khác.

---

# 18. Hướng phát triển

Các hướng nghiên cứu và cải tiến tiếp theo:

- Cải thiện chất lượng dữ liệu hành vi.
- Đánh giá mô hình bằng nhiều chỉ số hơn.
- Kiểm tra độ ổn định của mô hình trên dữ liệu người chơi mới.
- Đánh giá khả năng tổng quát hóa giữa dữ liệu mô phỏng và dữ liệu thật.
- Phân tích hiệu quả của các chiến lược Hint.
- Thực nghiệm cá nhân hóa theo lịch sử người chơi.
- Xây dựng quy trình đánh giá A/B khi đủ điều kiện.
- Cải thiện khả năng tái lập thực nghiệm và quản lý model artifact.

---

# 19. Tác giả và repository

**Project:** WordFlow AI

**Repository:** https://github.com/AnhHuy2910/WORDFLOW-AI

**Branch:** `QuangLong`

**Mục tiêu nghiên cứu:** Cá nhân hóa trải nghiệm game dựa trên lịch sử hành vi người chơi.

WordFlow AI là dự án học thuật và nghiên cứu ứng dụng Big Data, Data Engineering và Machine Learning trong trò chơi Wordle.
