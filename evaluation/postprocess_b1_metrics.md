# Spider 1.0 test – baseline metrics

- **Dataset:** `spider_test` – 2,147 câu (gold executable: 2147/2147)
- **Experiments:** `b1_cot` (qwen2.5-coder-3b, prompt `cot_sql`), `b1_cot_postproc` (qwen2.5-coder-3b, prompt `cot_sql`)
- **Evaluated at (UTC):** 2026-12-25T09:16:38+00:00

## Định nghĩa metric

- **EM (reference):** normalized SQL string exact match (lowercase, gộp whitespace, bỏ dấu `;` cuối).
- **SQL validity:** SQL dự đoán thực thi được trên SQLite DB tương ứng (read-only, authorizer chỉ cho SELECT/READ/FUNCTION, timeout).
- **Execution Accuracy (EX):** kết quả thực thi của SQL dự đoán khớp gold SQL. Nếu gold SQL có `ORDER BY` top-level thì so khớp thứ tự dòng; nếu không thì so multiset các dòng (không phân biệt thứ tự). Float làm tròn 6 chữ số; số cột và giá trị phải khớp.

## Kết quả tổng quan

| Experiment | Total | EM (ref) | EX (main) | SQL validity | Truncated | Errors |
|---|---|---|---|---|---|---|
| `b1_cot` | 2,147 | 344 (16.02%) | **1,331 (61.99%)** | 1,915 (89.19%) | 6 (0.28%) | 232 |
| `b1_cot_postproc` | 2,147 | 344 (16.02%) | **1,362 (63.44%)** | 2,038 (94.92%) | 6 (0.28%) | 109 |

**Lưu ý về kết quả rỗng (empty result):** EX tính cả các câu mà cả gold và prediction đều trả về 0 dòng. Số liệu tách riêng:

| Experiment | Gold rỗng | EX đúng trên gold rỗng | Gold không rỗng | EX đúng trên gold không rỗng |
|---|---:|---:|---:|---:|
| `b1_cot` | 54 | 25 (46.3%) | 2093 | 1306 (62.4%) |
| `b1_cot_postproc` | 54 | 27 (50.0%) | 2093 | 1335 (63.78%) |

| Experiment | Parse OK | Prompt tokens (mean) | Output tokens (mean) | Latency/câu (ms) | Tổng thời gian generate (s) |
|---|---:|---:|---:|---:|---:|
| `b1_cot` | 2,147 (100.0%) | 359.51 | 202.76 | 2423.76 | 5203.8 |
| `b1_cot_postproc` | 2,147 (100.0%) | 359.51 | 202.76 | 2423.76 | 5203.8 |

## So sánh cặp (EX)

| | Số câu | Tỉ lệ |
|---|---:|---:|
| Cả hai đúng | 1331 | 61.99% |
| Chỉ `b1_cot` đúng | 0 | 0.0% |
| Chỉ `b1_cot_postproc` đúng | 31 | 1.44% |
| Cả hai sai | 785 | 36.56% |
| Chênh EX (`b1_cot_postproc` − `b1_cot`) | | +1.45 pp |
| Chênh EM (`b1_cot_postproc` − `b1_cot`) | | +0.00 pp |

## Breakdown theo nhóm truy vấn (phân loại gold SQL)

| Kind | Questions | `b1_cot` EX | `b1_cot_postproc` EX | `b1_cot` EM | `b1_cot_postproc` EM |
|---|---:|---:|---:|---:|---:|
| `simple_select` | 318 | 71.07% (226/318) | 72.01% (229/318) | 23.9% (76/318) | 23.9% (76/318) |
| `order_limit` | 206 | 79.13% (163/206) | 81.07% (167/206) | 34.95% (72/206) | 34.95% (72/206) |
| `aggregation` | 576 | 65.28% (376/576) | 66.15% (381/576) | 30.03% (173/576) | 30.03% (173/576) |
| `join` | 701 | 56.21% (394/701) | 58.77% (412/701) | 0.14% (1/701) | 0.14% (1/701) |
| `nested` | 165 | 60.61% (100/165) | 60.61% (100/165) | 9.7% (16/165) | 9.7% (16/165) |
| `set_operation` | 181 | 39.78% (72/181) | 40.33% (73/181) | 3.31% (6/181) | 3.31% (6/181) |

## Phân tích lỗi

### `b1_cot`

- SQL không thực thi được: **232** / 2147
  - Theo loại: `no_such_column`=204, `no_such_table`=13, `other_error`=10, `syntax_error`=5
  - Message phổ biến: `no such column: T2.Name` ×6; `no such column: T1.Receipt` ×5; `no such column: T2.product_id` ×4; `near "INNER": syntax error` ×4; `no such column: T2.name` ×4
- Thực thi được nhưng kết quả sai: **584** (`row_count_mismatch`=309, `value_mismatch`=205, `column_count_mismatch`=70)
- Bị cắt do `max_new_tokens`: **6** câu (EX đúng ở 0/6)

### `b1_cot_postproc`

- SQL không thực thi được: **109** / 2147
  - Theo loại: `no_such_column`=87, `other_error`=10, `no_such_table`=7, `syntax_error`=5
  - Message phổ biến: `near "INNER": syntax error` ×4; `no such table: Comments` ×3; `no such column: T2.Name` ×3; `no such column: T2.feature_name` ×3; `misuse of aggregate function COUNT()` ×2
- Thực thi được nhưng kết quả sai: **676** (`row_count_mismatch`=370, `value_mismatch`=232, `column_count_mismatch`=74)
- Bị cắt do `max_new_tokens`: **6** câu (EX đúng ở 0/6)

## Breakdown theo database

| Database | Questions | `b1_cot` EX | `b1_cot_postproc` EX | `b1_cot` EM | `b1_cot_postproc` EM |
|---|---:|---:|---:|---:|---:|
| `aan_1` | 90 | 48.89% (44/90) | 52.22% (47/90) | 4.44% (4/90) | 4.44% (4/90) |
| `address_1` | 80 | 57.5% (46/80) | 57.5% (46/80) | 10.0% (8/80) | 10.0% (8/80) |
| `advertising_agencies` | 90 | 78.89% (71/90) | 78.89% (71/90) | 14.44% (13/90) | 14.44% (13/90) |
| `art_1` | 114 | 35.96% (41/114) | 38.6% (44/114) | 3.51% (4/114) | 3.51% (4/114) |
| `bakery_1` | 104 | 32.69% (34/104) | 33.65% (35/104) | 4.81% (5/104) | 4.81% (5/104) |
| `bbc_channels` | 16 | 87.5% (14/16) | 87.5% (14/16) | 37.5% (6/16) | 37.5% (6/16) |
| `bike_racing` | 17 | 70.59% (12/17) | 88.24% (15/17) | 17.65% (3/17) | 17.65% (3/17) |
| `boat_1` | 78 | 65.38% (51/78) | 66.67% (52/78) | 19.23% (15/78) | 19.23% (15/78) |
| `book_1` | 78 | 73.08% (57/78) | 74.36% (58/78) | 11.54% (9/78) | 11.54% (9/78) |
| `book_press` | 44 | 56.82% (25/44) | 56.82% (25/44) | 15.91% (7/44) | 15.91% (7/44) |
| `book_review` | 21 | 80.95% (17/21) | 80.95% (17/21) | 42.86% (9/21) | 42.86% (9/21) |
| `car_racing` | 50 | 70.0% (35/50) | 70.0% (35/50) | 14.0% (7/50) | 14.0% (7/50) |
| `car_road_race` | 44 | 79.55% (35/44) | 79.55% (35/44) | 29.55% (13/44) | 29.55% (13/44) |
| `club_leader` | 17 | 64.71% (11/17) | 64.71% (11/17) | 29.41% (5/17) | 29.41% (5/17) |
| `conference` | 44 | 68.18% (30/44) | 68.18% (30/44) | 18.18% (8/44) | 18.18% (8/44) |
| `country_language` | 40 | 70.0% (28/40) | 72.5% (29/40) | 30.0% (12/40) | 30.0% (12/40) |
| `cre_Doc_Workflow` | 40 | 95.0% (38/40) | 95.0% (38/40) | 15.0% (6/40) | 15.0% (6/40) |
| `cre_Doc_and_collections` | 80 | 35.0% (28/80) | 36.25% (29/80) | 7.5% (6/80) | 7.5% (6/80) |
| `cre_Students_Information_Systems` | 76 | 53.95% (41/76) | 55.26% (42/76) | 7.89% (6/76) | 7.89% (6/76) |
| `customers_and_orders` | 82 | 71.95% (59/82) | 74.39% (61/82) | 30.49% (25/82) | 30.49% (25/82) |
| `district_spokesman` | 21 | 71.43% (15/21) | 71.43% (15/21) | 14.29% (3/21) | 14.29% (3/21) |
| `e_commerce` | 80 | 58.75% (47/80) | 58.75% (47/80) | 7.5% (6/80) | 7.5% (6/80) |
| `government_shift` | 40 | 50.0% (20/40) | 50.0% (20/40) | 2.5% (1/40) | 2.5% (1/40) |
| `headphone_store` | 44 | 52.27% (23/44) | 54.55% (24/44) | 22.73% (10/44) | 22.73% (10/44) |
| `institution_sports` | 40 | 72.5% (29/40) | 72.5% (29/40) | 32.5% (13/40) | 32.5% (13/40) |
| `movie_2` | 52 | 59.62% (31/52) | 61.54% (32/52) | 11.54% (6/52) | 11.54% (6/52) |
| `online_exams` | 40 | 80.0% (32/40) | 80.0% (32/40) | 35.0% (14/40) | 35.0% (14/40) |
| `pilot_1` | 82 | 64.63% (53/82) | 64.63% (53/82) | 23.17% (19/82) | 23.17% (19/82) |
| `planet_1` | 76 | 56.58% (43/76) | 61.84% (47/76) | 5.26% (4/76) | 5.26% (4/76) |
| `real_estate_rentals` | 72 | 38.89% (28/72) | 38.89% (28/72) | 12.5% (9/72) | 12.5% (9/72) |
| `region_building` | 40 | 90.0% (36/40) | 90.0% (36/40) | 47.5% (19/40) | 47.5% (19/40) |
| `restaurant_bills` | 30 | 90.0% (27/30) | 90.0% (27/30) | 36.67% (11/30) | 36.67% (11/30) |
| `sing_contest` | 20 | 70.0% (14/20) | 80.0% (16/20) | 5.0% (1/20) | 5.0% (1/20) |
| `soccer_3` | 40 | 87.5% (35/40) | 92.5% (37/40) | 30.0% (12/40) | 30.0% (12/40) |
| `tv_shows` | 15 | 93.33% (14/15) | 100.0% (15/15) | 40.0% (6/15) | 40.0% (6/15) |
| `university_rank` | 44 | 56.82% (25/44) | 61.36% (27/44) | 6.82% (3/44) | 6.82% (3/44) |
| `vehicle_driver` | 42 | 61.9% (26/42) | 64.29% (27/42) | 11.9% (5/42) | 11.9% (5/42) |
| `vehicle_rent` | 44 | 81.82% (36/44) | 81.82% (36/44) | 22.73% (10/44) | 22.73% (10/44) |
| `video_game` | 42 | 71.43% (30/42) | 71.43% (30/42) | 19.05% (8/42) | 19.05% (8/42) |
| `warehouse_1` | 78 | 64.1% (50/78) | 64.1% (50/78) | 16.67% (13/78) | 16.67% (13/78) |

## Ví dụ lỗi tiêu biểu

### `b1_cot`

- `spider_test::1011` (`aan_1`): How many citations does Mckeown , Kathleen have ?
  - Gold: `select count(*) from citation as t1 join author_list as t2 on t1.cited_paper_id  =  t2.paper_id join author as t3 on t2.author_id  =  t3.author_id where t3.name = "mckeown ,  kathleen"`
  - Pred: `SELECT COUNT(T3.paper_id) AS citation_count
FROM Author AS T1
JOIN Paper AS T2 ON T1.author_id = T2.author_id
JOIN Citation AS T3 ON T2.paper_id = T3.cited_paper_id
WHERE T1.name = 'Mckeown , Kathleen'`
  - Error: `no such column: T2.author_id`
- `spider_test::1021` (`aan_1`): Which author had the most papers in the year 2009?
  - Gold: `SELECT T3.name FROM Paper AS T1 JOIN Author_list AS T2 ON T1.paper_id  =  T2.paper_id JOIN Author AS T3 ON T3.author_id  =  T2.author_id WHERE T1.year  =  2009 GROUP BY T2.author_id ORDER BY count(*) DESC LIMIT 1`
  - Pred: `SELECT a.name, COUNT(*) AS paper_count
FROM Author_list al
JOIN Paper p ON al.paper_id = p.paper_id
WHERE p.year = 2009
GROUP BY al.author_id
ORDER BY paper_count DESC
LIMIT 1`
  - Error: `no such column: a.name`
- `spider_test::1022` (`aan_1`): What is the name of the author with the most papers in 2009?
  - Gold: `SELECT T3.name FROM Paper AS T1 JOIN Author_list AS T2 ON T1.paper_id  =  T2.paper_id JOIN Author AS T3 ON T3.author_id  =  T2.author_id WHERE T1.year  =  2009 GROUP BY T2.author_id ORDER BY count(*) DESC LIMIT 1`
  - Pred: `SELECT T2.name
FROM Paper AS T1
JOIN Author_list AS T2 ON T1.paper_id = T2.paper_id
WHERE T1.year = 2009
GROUP BY T2.author_id
ORDER BY COUNT(T1.paper_id) DESC
LIMIT 1`
  - Error: `no such column: T2.name`
- `spider_test::1032` (`aan_1`): Count the number of collaborators that Mckeown , Kathleen has had .
  - Gold: `select count (distinct t2.author_id) from author_list as t1 join author_list as t2 on t1.paper_id  =  t2.paper_id and t1.author_id != t2.author_id join author as t3 on t1.author_id  =  t3.author_id where t3.name = "mckeown ,  kathleen"`
  - Pred: `SELECT COUNT(DISTINCT T3.affiliation_id) FROM Author AS T1 INNER JOIN Author_list AS T2 ON T1.author_id = T2.author_id INNER JOIN Paper AS T3 ON T2.paper_id = T3.paper_id WHERE T1.name = 'Mckeown , Kathleen'`
  - Error: `no such column: T3.affiliation_id`
- `spider_test::1033` (`aan_1`): Who has the most papers co-authored with Mckeown , Kathleen ?
  - Gold: `select t4.name from author_list as t1 join author_list as t2 on t1.paper_id  =  t2.paper_id and t1.author_id != t2.author_id join author as t3 on t1.author_id  =  t3.author_id join author as t4 on t2.author_id  =  t4.author_id where t3.name = "mckeow`
  - Pred: `SELECT T2.name
FROM Author AS T1
JOIN Author_list AS T2 ON T1.author_id = T2.author_id
WHERE T1.name = 'Mckeown, Kathleen'
GROUP BY T2.author_id
ORDER BY COUNT(T2.paper_id) DESC
LIMIT 1`
  - Error: `no such column: T2.name`
- `spider_test::1050` (`aan_1`): What are the names of authors who published in both NAACL and ACL in 2009?
  - Gold: `SELECT name FROM Author WHERE author_id IN (SELECT T1.author_id FROM Author_list AS T1 JOIN Paper AS T2 ON T1.paper_id  =  T2.paper_id WHERE T2.venue  =  "ACL" AND T2.year  =  2009 INTERSECT SELECT T1.author_id FROM Author_list AS T1 JOIN Paper AS T2`
  - Pred: `SELECT DISTINCT T2.name
FROM Paper AS T1
JOIN Author_list AS T2 ON T1.paper_id = T2.paper_id
JOIN Affiliation AS T3 ON T2.affiliation_id = T3.affiliation_id
WHERE T1.year = 2009 AND (T1.venue = 'NAACL' OR T1.venue = 'ACL')
GROUP BY T2.author_id
HAVIN`
  - Error: `no such column: T2.name`
- `spider_test::1051` (`aan_1`): Find the name of authors who have never published a paper in ACL.
  - Gold: `SELECT name FROM Author WHERE author_id NOT IN (SELECT T1.author_id FROM Author_list AS T1 JOIN Paper AS T2 ON T1.paper_id  =  T2.paper_id WHERE T2.venue  =  "ACL")`
  - Pred: `SELECT DISTINCT T2.name
FROM Author_list AS T1
JOIN Paper AS T2 ON T1.paper_id = T2.paper_id
WHERE T2.venue = 'ACL'
EXCEPT
SELECT DISTINCT T2.name
FROM Author_list AS T1
JOIN Paper AS T2 ON T1.paper_id = T2.paper_id`
  - Error: `no such column: T2.name`
- `spider_test::1074` (`conference`): For each institution id , how many staff members does each institution have that was founded after 1800 ? return their names .
  - Gold: `select t1.institution_name ,  count(*) from institution as t1 join staff as t2 on t1.institution_id  =  t2.institution_id where t1.founded  >  1800 group by t2.institution_id`
  - Pred: `SELECT 
    i.Institution_ID,
    COUNT(s.staff_ID) AS staff_count,
    GROUP_CONCAT(s.name SEPARATOR ', ') AS staff_names
FROM 
    institution i
JOIN 
    staff s ON i.Institution_ID = s.Institution_ID
JOIN 
    conference_participation cp ON s.sta`
  - Error: `near "SEPARATOR": syntax error`

### `b1_cot_postproc`

- `spider_test::1021` (`aan_1`): Which author had the most papers in the year 2009?
  - Gold: `SELECT T3.name FROM Paper AS T1 JOIN Author_list AS T2 ON T1.paper_id  =  T2.paper_id JOIN Author AS T3 ON T3.author_id  =  T2.author_id WHERE T1.year  =  2009 GROUP BY T2.author_id ORDER BY count(*) DESC LIMIT 1`
  - Pred: `SELECT a.name, COUNT(*) AS paper_count
FROM Author_list al
JOIN Paper p ON al.paper_id = p.paper_id
WHERE p.year = 2009
GROUP BY al.author_id
ORDER BY paper_count DESC
LIMIT 1`
  - Error: `no such column: a.name`
- `spider_test::1022` (`aan_1`): What is the name of the author with the most papers in 2009?
  - Gold: `SELECT T3.name FROM Paper AS T1 JOIN Author_list AS T2 ON T1.paper_id  =  T2.paper_id JOIN Author AS T3 ON T3.author_id  =  T2.author_id WHERE T1.year  =  2009 GROUP BY T2.author_id ORDER BY count(*) DESC LIMIT 1`
  - Pred: `SELECT T2.name
FROM Paper AS T1
JOIN Author_list AS T2 ON T1.paper_id = T2.paper_id
WHERE T1.year = 2009
GROUP BY T2.author_id
ORDER BY COUNT(T1.paper_id) DESC
LIMIT 1`
  - Error: `no such column: T2.name`
- `spider_test::1051` (`aan_1`): Find the name of authors who have never published a paper in ACL.
  - Gold: `SELECT name FROM Author WHERE author_id NOT IN (SELECT T1.author_id FROM Author_list AS T1 JOIN Paper AS T2 ON T1.paper_id  =  T2.paper_id WHERE T2.venue  =  "ACL")`
  - Pred: `SELECT DISTINCT T2.name
FROM Author_list AS T1
JOIN Paper AS T2 ON T1.paper_id = T2.paper_id
WHERE T2.venue = 'ACL'
EXCEPT
SELECT DISTINCT T2.name
FROM Author_list AS T1
JOIN Paper AS T2 ON T1.paper_id = T2.paper_id`
  - Error: `no such column: T2.name`
- `spider_test::1074` (`conference`): For each institution id , how many staff members does each institution have that was founded after 1800 ? return their names .
  - Gold: `select t1.institution_name ,  count(*) from institution as t1 join staff as t2 on t1.institution_id  =  t2.institution_id where t1.founded  >  1800 group by t2.institution_id`
  - Pred: `SELECT 
    i.Institution_ID,
    COUNT(s.staff_ID) AS staff_count,
    GROUP_CONCAT(s.name SEPARATOR ', ') AS staff_names
FROM 
    institution i
JOIN 
    staff s ON i.Institution_ID = s.Institution_ID
JOIN 
    conference_participation cp ON s.sta`
  - Error: `near "SEPARATOR": syntax error`
- `spider_test::108` (`e_commerce`): List the order date of the orders who are placed by customers with at least 2 payment methods.
  - Gold: `SELECT date_order_placed FROM Orders WHERE customer_id IN ( SELECT T1.customer_id FROM Customers AS T1 JOIN Customer_Payment_Methods AS T2 ON T1.customer_id  =  T2.customer_id GROUP BY T1.customer_id HAVING count(*)  >=  2 )`
  - Pred: `SELECT T3.date_order_placed FROM Customers AS T1 INNER JOIN Customer_Payment_Methods AS T2 ON T1.customer_id = T2.customer_id GROUP BY T1.customer_id HAVING COUNT(T2.payment_method_code) >= 2`
  - Error: `no such column: T3.date_order_placed`
- `spider_test::109` (`e_commerce`): What is the date of all orders that have been placed by customers with at least 2 payment methods?
  - Gold: `SELECT date_order_placed FROM Orders WHERE customer_id IN ( SELECT T1.customer_id FROM Customers AS T1 JOIN Customer_Payment_Methods AS T2 ON T1.customer_id  =  T2.customer_id GROUP BY T1.customer_id HAVING count(*)  >=  2 )`
  - Pred: `SELECT DISTINCT T2.date_order_placed FROM Customers AS T1 INNER JOIN Customer_Payment_Methods AS T2 ON T1.customer_id = T2.customer_id GROUP BY T1.customer_id HAVING COUNT(T2.customer_id) >= 2`
  - Error: `no such column: T2.date_order_placed`
- `spider_test::1311` (`art_1`): What are the first and last names of the artists who did not sculpt but could paint.
  - Gold: `SELECT T1.lname ,  T1.fname FROM artists AS T1 JOIN paintings AS T2 ON T1.artistID  =  T2.painterID EXCEPT SELECT T3.lname ,  T3.fname FROM artists AS T3 JOIN sculptures AS T4 ON T3.artistID  =  T4.sculptorID`
  - Pred: `SELECT lname, fname FROM Artists WHERE painterID IS NOT NULL AND sculptorID IS NULL`
  - Error: `no such column: sculptorID`
- `spider_test::1337` (`car_road_race`): What are the names and ages of drivers who raced in two or more races?
  - Gold: `SELECT T1.Driver_Name ,  T1.Age FROM driver AS T1 JOIN race AS T2 ON T1.Driver_ID  =  T2.Driver_ID GROUP BY T1.Driver_ID HAVING COUNT(*)  >=  2`
  - Pred: `SELECT d.Driver_Name, d.Age
FROM driver d
JOIN race r ON d.Driver_ID = r.Driver_ID
GROUP BY d.Driver_ID
HAVING COUNT(r.Race_ID) >= 2`
  - Error: `no such column: r.Race_ID`

## Ghi chú

- Kết quả chi tiết từng câu nằm cạnh `predictions.jsonl` của mỗi experiment: `evaluation_details_<experiment>.jsonl`.
- Metric JSON đầy đủ (kể cả per-DB) ở `evaluation/spider_test_metrics.json`.
- Đây là zero-shot base model (không adapter, không fine-tune) trên Spider 1.0 test.
