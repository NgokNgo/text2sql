# Phân tích dataset Spider 1.0 (bản phát hành chính thức đầy đủ)

- **Ngày phân tích:** 2026-12-24
- **Nguồn:** file `spider_data.zip` trên Google Drive chính thức của Spider (link lấy từ trang Yale-Lily Spider 1.0)
  - URL: <https://drive.google.com/file/d/1403EGqzIDoHMdQF4c9Bkyl7dZLZ5Wt6J/view>
  - Kích thước: `205,800,266` bytes (~196.3 MiB)
  - SHA-256: `00636695dabed6b5f4b8328a16b13e069a2f16591d5efcce57660669c85b121b`
  - Bản zip gốc được lưu tại `dist/spider_data.zip` (đã ignore trong Git).
- **Vị trí dữ liệu sau khi giải nén:**
  - `data/`: `train_spider.json`, `train_others.json`, `dev.json`, `test.json`, `tables.json`, `test_tables.json`, `train_gold.sql`, `dev_gold.sql`, `test_gold.sql`, `README.txt`
  - `database/spider/<db_id>/<db_id>.sqlite`: 206 database SQLite
- **Script tái tạo phân tích:** `python scripts/analyze_spider.py --gold-timeout 2`
  - Kết quả máy đọc: `docs/spider_1.0_stats.json`
- **Lưu ý phương pháp:**
  - Token câu hỏi / SQL dùng `question_toks` / `query_toks` có sẵn trong JSON chính thức (tokenizer của Spider), không phải BPE token của Qwen.
  - Số token/char của schema là ước lượng trên dạng text chuẩn hoá giống `nlp/pipeline.py` (`Table {id}: {name} | Columns: ...`), đếm theo whitespace và lexical token; chưa phải token thật của model.
  - Feature SQL được nhận diện bằng regex trên gold SQL (không phân biệt hoa thường), có thể trùng nhau giữa các nhóm.
  - Phân loại `kind` là **loại trội theo thứ tự ưu tiên**: `set_operation > nested > join > aggregation > order_limit > simple_select` (mỗi câu chỉ thuộc 1 nhóm).
  - Spider 1.0 **không có nhãn độ khó** easy/medium/hard/extra trong JSON; các thống kê feature/kind dưới đây đóng vai trò proxy độ phức tạp.

---

## 1. Tổng quan các split

Bản phát hành chính thức (2024) gồm 4 file câu hỏi. Tổng cộng **11,840 câu hỏi trên 206 database**:

| Split | File | Số câu | Số DB | DB ID |
|---|---|---:|---:|---|
| Train (Spider) | `train_spider.json` | 7,000 | 140 | |
| Train (bổ sung) | `train_others.json` | 1,659 | 6 | `academic`, `geo`, `imdb`, `restaurants`, `scholar`, `yelp` |
| Dev | `dev.json` | 1,034 | 20 | |
| Test | `test.json` | 2,147 | 40 | |
| **Tổng file chính thức** | | **11,840** | **206** | |

- Con số headline của Spider 1.0 (10,181 câu / 200 DB) tương ứng **train_spider + dev + test** (`7,000 + 1,034 + 2,147 = 10,181`; `140 + 20 + 40 = 200` DB). `train_others.json` là phần bổ sung thêm 1,659 câu / 6 DB (nguồn từ Restaurants, GeoQuery, Scholar, Academic, IMDB, Yelp).
- Tập DB của 4 split **rời nhau hoàn toàn** (mọi giao giữa các cặp split đều rỗng) → test/dev đánh giá đúng khả năng tổng quát hoá trên DB mới.
- Mọi `db_id` đều có metadata trong `tables.json` / `test_tables.json` và đều có file `.sqlite` tương ứng.

---

## 2. Thống kê độ dài câu hỏi & SQL

### Theo split

| Split | Question tokens (mean / median / p95 / max) | SQL tokens (mean / median / p95 / max) |
|---|---|---:|
| `train_spider` | 14.18 / 14 / 22 / 44 | 18.49 / 16 / 36 / 90 |
| `train_others` | 9.23 / 9 / 16 / 25 | 31.61 / 31 / 57 / 81 |
| `dev` | 13.74 / 13 / 22 / 33 | 18.32 / 16 / 37 / 63 |
| `test` | 13.85 / 13 / 22 / 36 | 18.93 / 16 / 39 / 75 |
| **Tất cả** | **13.39 / 13 / 22 / 44** | **20.40 / 17 / 45 / 90** |

- Câu hỏi khá ngắn (trung bình ~13 token, tối đa 44).
- `train_others` có SQL dài và khác phân bố hơn hẳn (mean 31.6 token; 62.75% có JOIN, 95.78% có WHERE) so với phần Spider thuần.

---

## 3. Thống kê database & schema (206 DB)

### Bảng / cột / khoá

| Chỉ số | Mean | Median | p95 | Max |
|---|---:|---:|---:|---:|
| Số bảng / DB | 5.13 | 4 | 13 | 26 |
| Số cột / DB | 25.67 | 19 | 64 | 352 |
| Primary keys / DB | 4.61 | 3 | 11 | 18 |
| Foreign keys / DB | 4.56 | 3 | 14 | 25 |

- Số cột trung bình trên mỗi bảng: **5.01**.
- Tổng số cột (không tính wildcard): 5,288.
- Phân bố kiểu dữ liệu cột: `number` 2,548 (48.2%), `text` 2,481 (46.9%), `time` 241 (4.6%), `others` 13 (0.25%), `boolean` 5 (0.09%).
- Có 3 DB chứa bảng hệ thống `sqlite_sequence` trong metadata.

### Kích thước schema text (ước lượng)

| Chỉ số / DB | Mean | Median | p95 | Max |
|---|---:|---:|---:|---:|
| Whitespace words | 75.7 | 52 | 201.75 | 640 |
| Lexical tokens (ước lượng) | 106.5 | 73.5 | 270.25 | 1,018 |
| Ký tự | 473.6 | 321 | 1,289.5 | 3,347 |

→ Schema Spider 1.0 khá gọn, kể cả DB lớn nhất cũng chỉ ~640 từ / ~3.3k ký tự, hoàn toàn nằm gọn trong context của model 3B.

### File SQLite

- 206/206 file `.sqlite` mở được, `PRAGMA integrity_check` đều `ok`.
- 206/206 DB có tập tên bảng thực tế khớp metadata (sau khi bỏ qua bảng `sqlite_*`).
- Tổng dung lượng SQLite: **469.0 MiB** (`491,814,912` bytes).
- Tổng số dòng dữ liệu (đếm trên toàn bộ bảng người dùng): **1,849,903**.
- Số dòng / DB: mean 8,980, median 38, p95 13,030, max 553,693.
- Dung lượng / DB: median 28 KB, max ~302 MB (một DB lớn chiếm phần lớn dung lượng).

---

## 4. Phân bố độ phức tạp SQL

### 4.1. Feature xuất hiện trong gold SQL (% câu, không loại trừ nhau)

| Feature | Tất cả (11,840) | train_spider | train_others | dev | test |
|---|---:|---:|---:|---:|---:|
| `WHERE` | 55.19 | 50.03 | 95.78 | 47.68 | 44.29 |
| Aggregation (`COUNT/SUM/AVG/MAX/MIN`) | 47.26 | 46.71 | 43.16 | 53.29 | 49.28 |
| `JOIN` | 42.92 | 39.59 | 62.75 | 39.46 | 40.15 |
| `GROUP BY` | 24.01 | 25.36 | 10.73 | 26.79 | 28.55 |
| `ORDER BY` | 21.54 | 23.26 | 10.55 | 22.92 | 23.75 |
| Có nested SELECT (>1 SELECT) | 15.67 | 14.56 | 19.95 | 15.38 | 16.12 |
| `LIMIT` | 14.27 | 15.81 | 3.50 | 18.28 | 15.60 |
| `AND` | 11.88 | 8.46 | 38.28 | 5.80 | 5.54 |
| `DISTINCT` | 10.75 | 6.63 | 34.54 | 4.84 | 8.66 |
| Set operation (UNION/INTERSECT/EXCEPT) | 6.65 | 7.51 | 0.00 | 7.74 | 8.43 |
| `HAVING` | 5.84 | 6.10 | 1.45 | 7.64 | 7.55 |
| `IN (...)` | 4.33 | 3.89 | 6.39 | 4.84 | 3.96 |
| `INTERSECT` | 3.16 | 3.57 | 0.00 | 3.87 | 3.91 |
| `OR` | 2.72 | 2.97 | 0.00 | 3.68 | 3.54 |
| `EXCEPT` | 2.66 | 2.99 | 0.00 | 3.00 | 3.49 |
| `LIKE` | 2.24 | 2.44 | 1.08 | 1.35 | 2.89 |
| `UNION` | 0.84 | 0.96 | 0.00 | 1.06 | 1.02 |
| `BETWEEN` | 0.84 | 1.06 | 0.00 | 0.77 | 0.79 |
| `EXISTS` | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| `CASE` | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |

### 4.2. Phân loại loại trừ (mỗi câu 1 nhóm, theo ưu tiên)

| Nhóm | Tất cả | train_spider | train_others | dev | test |
|---|---:|---:|---:|---:|---:|
| `simple_select` | 1,888 (15.95%) | 1,159 (16.56%) | 254 (15.31%) | 157 (15.18%) | 318 (14.81%) |
| `order_limit` | 959 (8.10%) | 656 (9.37%) | 2 (0.12%) | 95 (9.19%) | 206 (9.59%) |
| `aggregation` | 2,752 (23.24%) | 1,794 (25.63%) | 90 (5.42%) | 292 (28.24%) | 576 (26.83%) |
| `join` | 4,386 (37.04%) | 2,372 (33.89%) | 982 (59.19%) | 331 (32.01%) | 701 (32.65%) |
| `nested` | 1,068 (9.02%) | 493 (7.04%) | 331 (19.95%) | 79 (7.64%) | 165 (7.69%) |
| `set_operation` | 787 (6.65%) | 526 (7.51%) | 0 (0.00%) | 80 (7.74%) | 181 (8.43%) |

> **Nhận xét:** chỉ ~16% câu là SELECT đơn giản; ~37% cần JOIN, ~23% aggregation, ~9% nested, ~6.65% set operation. Đây không phải dataset "toàn câu dễ" — phù hợp để phân tầng khi chọn subset ~200 câu / 20 DB thay vì lấy ngẫu nhiên.

### 4.3. Từ đầu tiên của câu hỏi (top 8 toàn bộ)

`what` (4,345), `find` (1,530), `how` (1,298), `show` (1,014), `list` (759), `which` (709), `return` (582), `give` (286).

---

## 5. Kiểm tra chất lượng dữ liệu

### 5.1. Gold SQL thực thi được trên SQLite (read-only, timeout 2s/câu)

| Split | Thực thi được | Tỉ lệ |
|---|---:|---:|
| `train_spider` | 6,997 / 7,000 | 99.96% |
| `train_others` | 1,659 / 1,659 | 100.00% |
| `dev` | 1,034 / 1,034 | 100.00% |
| `test` | 2,147 / 2,147 | 100.00% |
| **Tổng** | **11,837 / 11,840** | **99.975%** |

3 câu lỗi đều ở `train_spider`:
1. `assets_maintenance` – *"What is the description of the type of the company who concluded its contracts most recently?"*
   - Lỗi: `no such table: Ref_Company_Types` (gold SQL tham chiếu bảng không có trong SQLite).
2. `document_management` – 2 câu dùng chung 1 SQL:
   - Lỗi: `ORDER BY clause should come after INTERSECT not before` (SQLite không chấp nhận `ORDER BY ... LIMIT` bên trong nhánh trước `INTERSECT` khi không có ngoặc).

→ Khi train/eval nên lọc hoặc ghi nhận 3 case này để không làm nhiễu reward/metric.

### 5.2. Trùng lặp & xung đột nhãn

| Split | Câu hỏi trùng (normalized) | Số lượt trùng dư | Cùng DB + câu hỏi nhưng khác SQL | Cặp `(db_id, SQL)` trùng dư |
|---|---:|---:|---:|---:|
| `train_spider` | 33 | 40 | 1 | 3,021 |
| `train_others` | 15 | 15 | 0 | 909 |
| `dev` | 0 | 0 | 0 | 470 |
| `test` | 5 | 5 | 0 | 960 |

- Case xung đột SQL duy nhất (`hr_1`): 2 SQL khác nhau về alias (`T2.department_name` vs `department_name`), **tương đương ngữ nghĩa** → không phải lỗi nhãn thực sự.
- Số cặp `(db_id, SQL)` trùng lặp cao là bình thường vì Spider có nhiều câu hỏi template khác nhau ánh xạ về cùng một SQL.
- 23 câu hỏi (0.19%) có ký tự non-ASCII (dấu nháy cong `‘ ’ “ ”`, một số tên riêng) — không ảnh hưởng lớn nhưng cần lưu ý khi normalize text.

### 5.3. Khác biệt metadata

- `tables.json`: 166 DB (train_spider + train_others + dev).
- `test_tables.json`: 206 DB (bao gồm cả test).
- 2 DB `scholar` và `formula_1` có schema entry khác nhau giữa hai file về thứ tự/tên chuẩn hoá bảng-cột, nhưng cùng số lượng (scholar: 10 bảng / 26 cột; formula_1: 13 bảng / 95 cột).
  - Dùng `tables.json` cho train/dev và `test_tables.json` cho test để khớp metadata gốc của từng split.
- Cả 2 file đều không thiếu DB nào của tập hợp tương ứng.

---

## 6. Hàm ý cho thực nghiệm (bước 3+)

1. **Chọn subset:** nếu lấy ~200 câu / 20 DB từ dev, nên phân tầng theo `kind` (join/aggregation/nested/set_operation) và số bảng/cột thay vì random thuần, vì phân bố lệch mạnh về JOIN/aggregation.
2. **Độ khó thực tế:** chỉ ~24% câu simple/order_limit; phần lớn còn lại cần JOIN/aggregation/nested/set op. Với model 3B zero-shot, kỳ vọng accuracy thấp nếu không có schema linking/prompt tốt; nên đo riêng từng nhóm.
3. **Context:** schema rất ngắn (p95 ~270 lexical token, max ~1,018) → model 3B chạy local hoàn toàn đủ context cho schema + câu hỏi + sinh SQL.
4. **Đánh giá:** bản 2024 đã công khai test set kèm gold SQL (test 2,147 câu / 40 DB mới, tách khỏi train/dev), nên có thể đánh giá offline đầy đủ trên cả dev + test.
5. **Lưu ý dữ liệu:** 3 gold SQL lỗi ở train_spider cần loại/ghi nhận; `train_others` khác phân bố mạnh so với Spider thuần nên nếu báo cáo thống kê train nên tách riêng hoặc nêu rõ.
6. **Việc chưa làm:** các bước 3–5 (tạo venv, tải model 3B, sửa runtime, chạy inference) chưa được thực hiện theo yêu cầu.

---

## 7. Trạng thái dọn dẹp dữ liệu

Đã xoá khỏi repo các artifact ViText2SQL/demo không liên quan:
- `database/schema.sql`, `database/seed.sql` (DB demo sinh viên)
- `evaluation/final_metrics.json` (metrics ViText2SQL cũ)
- `notebook/` (3 notebook train ViText2SQL cũ)

Đã giữ lại source code, `docs/plan.md`, `README.md` (README hiện vẫn mô tả layout ViText2SQL cũ — sẽ cần cập nhật ở bước sau nếu muốn).
