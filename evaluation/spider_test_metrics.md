# Spider 1.0 test – baseline metrics

- **Dataset:** `spider_test` – 2,147 câu (gold executable: 2147/2147)
- **Experiments:** `b0_direct` (qwen2.5-coder-3b, prompt `direct_sql`), `b1_cot` (qwen2.5-coder-3b, prompt `cot_sql`)
- **Evaluated at (UTC):** 2026-12-25T09:15:55+00:00

## Định nghĩa metric

- **EM (reference):** normalized SQL string exact match (lowercase, gộp whitespace, bỏ dấu `;` cuối).
- **SQL validity:** SQL dự đoán thực thi được trên SQLite DB tương ứng (read-only, authorizer chỉ cho SELECT/READ/FUNCTION, timeout).
- **Execution Accuracy (EX):** kết quả thực thi của SQL dự đoán khớp gold SQL. Nếu gold SQL có `ORDER BY` top-level thì so khớp thứ tự dòng; nếu không thì so multiset các dòng (không phân biệt thứ tự). Float làm tròn 6 chữ số; số cột và giá trị phải khớp.

## Kết quả tổng quan

| Experiment | Total | EM (ref) | EX (main) | SQL validity | Truncated | Errors |
|---|---|---|---|---|---|---|
| `b0_direct` | 2,147 | 395 (18.4%) | **1,442 (67.16%)** | 1,981 (92.27%) | 0 (0.0%) | 166 |
| `b1_cot` | 2,147 | 344 (16.02%) | **1,331 (61.99%)** | 1,915 (89.19%) | 6 (0.28%) | 232 |

**Lưu ý về kết quả rỗng (empty result):** EX tính cả các câu mà cả gold và prediction đều trả về 0 dòng. Số liệu tách riêng:

| Experiment | Gold rỗng | EX đúng trên gold rỗng | Gold không rỗng | EX đúng trên gold không rỗng |
|---|---:|---:|---:|---:|
| `b0_direct` | 54 | 28 (51.85%) | 2093 | 1414 (67.56%) |
| `b1_cot` | 54 | 25 (46.3%) | 2093 | 1306 (62.4%) |

| Experiment | Parse OK | Prompt tokens (mean) | Output tokens (mean) | Latency/câu (ms) | Tổng thời gian generate (s) |
|---|---:|---:|---:|---:|---:|
| `b0_direct` | 2,147 (100.0%) | 336.54 | 36.91 | 526.26 | 1129.9 |
| `b1_cot` | 2,147 (100.0%) | 359.51 | 202.76 | 2423.76 | 5203.8 |

## So sánh cặp (EX)

| | Số câu | Tỉ lệ |
|---|---:|---:|
| Cả hai đúng | 1168 | 54.4% |
| Chỉ `b0_direct` đúng | 274 | 12.76% |
| Chỉ `b1_cot` đúng | 163 | 7.59% |
| Cả hai sai | 542 | 25.24% |
| Chênh EX (`b1_cot` − `b0_direct`) | | -5.17 pp |
| Chênh EM (`b1_cot` − `b0_direct`) | | -2.38 pp |

## Breakdown theo nhóm truy vấn (phân loại gold SQL)

| Kind | Questions | `b0_direct` EX | `b1_cot` EX | `b0_direct` EM | `b1_cot` EM |
|---|---:|---:|---:|---:|---:|
| `simple_select` | 318 | 78.3% (249/318) | 71.07% (226/318) | 25.79% (82/318) | 23.9% (76/318) |
| `order_limit` | 206 | 74.76% (154/206) | 79.13% (163/206) | 31.55% (65/206) | 34.95% (72/206) |
| `aggregation` | 576 | 70.49% (406/576) | 65.28% (376/576) | 33.51% (193/576) | 30.03% (173/576) |
| `join` | 701 | 60.2% (422/701) | 56.21% (394/701) | 0.14% (1/701) | 0.14% (1/701) |
| `nested` | 165 | 74.55% (123/165) | 60.61% (100/165) | 27.88% (46/165) | 9.7% (16/165) |
| `set_operation` | 181 | 48.62% (88/181) | 39.78% (72/181) | 4.42% (8/181) | 3.31% (6/181) |

## Phân tích lỗi

### `b0_direct`

- SQL không thực thi được: **166** / 2147
  - Theo loại: `no_such_column`=151, `other_error`=9, `no_such_table`=4, `syntax_error`=2
  - Message phổ biến: `no such column: T2.Name` ×7; `no such column: T2.Id` ×7; `no such column: T2.location` ×5; `misuse of aggregate function COUNT()` ×4; `no such column: T2.Country` ×3
- Thực thi được nhưng kết quả sai: **539** (`row_count_mismatch`=285, `value_mismatch`=208, `column_count_mismatch`=46)
- Bị cắt do `max_new_tokens`: **0** câu (EX đúng ở 0/0)

### `b1_cot`

- SQL không thực thi được: **232** / 2147
  - Theo loại: `no_such_column`=204, `no_such_table`=13, `other_error`=10, `syntax_error`=5
  - Message phổ biến: `no such column: T2.Name` ×6; `no such column: T1.Receipt` ×5; `no such column: T2.product_id` ×4; `near "INNER": syntax error` ×4; `no such column: T2.name` ×4
- Thực thi được nhưng kết quả sai: **584** (`row_count_mismatch`=309, `value_mismatch`=205, `column_count_mismatch`=70)
- Bị cắt do `max_new_tokens`: **6** câu (EX đúng ở 0/6)

## Breakdown theo database

| Database | Questions | `b0_direct` EX | `b1_cot` EX | `b0_direct` EM | `b1_cot` EM |
|---|---:|---:|---:|---:|---:|
| `aan_1` | 90 | 54.44% (49/90) | 48.89% (44/90) | 4.44% (4/90) | 4.44% (4/90) |
| `address_1` | 80 | 65.0% (52/80) | 57.5% (46/80) | 10.0% (8/80) | 10.0% (8/80) |
| `advertising_agencies` | 90 | 77.78% (70/90) | 78.89% (71/90) | 11.11% (10/90) | 14.44% (13/90) |
| `art_1` | 114 | 46.49% (53/114) | 35.96% (41/114) | 10.53% (12/114) | 3.51% (4/114) |
| `bakery_1` | 104 | 40.38% (42/104) | 32.69% (34/104) | 5.77% (6/104) | 4.81% (5/104) |
| `bbc_channels` | 16 | 75.0% (12/16) | 87.5% (14/16) | 25.0% (4/16) | 37.5% (6/16) |
| `bike_racing` | 17 | 70.59% (12/17) | 70.59% (12/17) | 11.76% (2/17) | 17.65% (3/17) |
| `boat_1` | 78 | 70.51% (55/78) | 65.38% (51/78) | 25.64% (20/78) | 19.23% (15/78) |
| `book_1` | 78 | 71.79% (56/78) | 73.08% (57/78) | 8.97% (7/78) | 11.54% (9/78) |
| `book_press` | 44 | 59.09% (26/44) | 56.82% (25/44) | 18.18% (8/44) | 15.91% (7/44) |
| `book_review` | 21 | 85.71% (18/21) | 80.95% (17/21) | 38.1% (8/21) | 42.86% (9/21) |
| `car_racing` | 50 | 78.0% (39/50) | 70.0% (35/50) | 34.0% (17/50) | 14.0% (7/50) |
| `car_road_race` | 44 | 88.64% (39/44) | 79.55% (35/44) | 43.18% (19/44) | 29.55% (13/44) |
| `club_leader` | 17 | 76.47% (13/17) | 64.71% (11/17) | 41.18% (7/17) | 29.41% (5/17) |
| `conference` | 44 | 68.18% (30/44) | 68.18% (30/44) | 25.0% (11/44) | 18.18% (8/44) |
| `country_language` | 40 | 77.5% (31/40) | 70.0% (28/40) | 25.0% (10/40) | 30.0% (12/40) |
| `cre_Doc_Workflow` | 40 | 92.5% (37/40) | 95.0% (38/40) | 17.5% (7/40) | 15.0% (6/40) |
| `cre_Doc_and_collections` | 80 | 33.75% (27/80) | 35.0% (28/80) | 8.75% (7/80) | 7.5% (6/80) |
| `cre_Students_Information_Systems` | 76 | 67.11% (51/76) | 53.95% (41/76) | 6.58% (5/76) | 7.89% (6/76) |
| `customers_and_orders` | 82 | 85.37% (70/82) | 71.95% (59/82) | 25.61% (21/82) | 30.49% (25/82) |
| `district_spokesman` | 21 | 76.19% (16/21) | 71.43% (15/21) | 19.05% (4/21) | 14.29% (3/21) |
| `e_commerce` | 80 | 66.25% (53/80) | 58.75% (47/80) | 10.0% (8/80) | 7.5% (6/80) |
| `government_shift` | 40 | 65.0% (26/40) | 50.0% (20/40) | 12.5% (5/40) | 2.5% (1/40) |
| `headphone_store` | 44 | 65.91% (29/44) | 52.27% (23/44) | 36.36% (16/44) | 22.73% (10/44) |
| `institution_sports` | 40 | 77.5% (31/40) | 72.5% (29/40) | 27.5% (11/40) | 32.5% (13/40) |
| `movie_2` | 52 | 51.92% (27/52) | 59.62% (31/52) | 13.46% (7/52) | 11.54% (6/52) |
| `online_exams` | 40 | 80.0% (32/40) | 80.0% (32/40) | 40.0% (16/40) | 35.0% (14/40) |
| `pilot_1` | 82 | 60.98% (50/82) | 64.63% (53/82) | 23.17% (19/82) | 23.17% (19/82) |
| `planet_1` | 76 | 68.42% (52/76) | 56.58% (43/76) | 5.26% (4/76) | 5.26% (4/76) |
| `real_estate_rentals` | 72 | 54.17% (39/72) | 38.89% (28/72) | 11.11% (8/72) | 12.5% (9/72) |
| `region_building` | 40 | 92.5% (37/40) | 90.0% (36/40) | 40.0% (16/40) | 47.5% (19/40) |
| `restaurant_bills` | 30 | 90.0% (27/30) | 90.0% (27/30) | 43.33% (13/30) | 36.67% (11/30) |
| `sing_contest` | 20 | 70.0% (14/20) | 70.0% (14/20) | 5.0% (1/20) | 5.0% (1/20) |
| `soccer_3` | 40 | 82.5% (33/40) | 87.5% (35/40) | 45.0% (18/40) | 30.0% (12/40) |
| `tv_shows` | 15 | 93.33% (14/15) | 93.33% (14/15) | 46.67% (7/15) | 40.0% (6/15) |
| `university_rank` | 44 | 75.0% (33/44) | 56.82% (25/44) | 13.64% (6/44) | 6.82% (3/44) |
| `vehicle_driver` | 42 | 71.43% (30/42) | 61.9% (26/42) | 9.52% (4/42) | 11.9% (5/42) |
| `vehicle_rent` | 44 | 72.73% (32/44) | 81.82% (36/44) | 22.73% (10/44) | 22.73% (10/44) |
| `video_game` | 42 | 85.71% (36/42) | 71.43% (30/42) | 33.33% (14/42) | 19.05% (8/42) |
| `warehouse_1` | 78 | 62.82% (49/78) | 64.1% (50/78) | 19.23% (15/78) | 16.67% (13/78) |

## Ví dụ lỗi tiêu biểu

### `b0_direct`

- `spider_test::1041` (`aan_1`): Find the number of papers published in different conferences each year.
  - Gold: `SELECT count(*) ,  venue ,  YEAR FROM Paper GROUP BY venue ,  YEAR`
  - Pred: `SELECT COUNT(DISTINCT T2.paper_id), T1.year
FROM Venue AS T1
JOIN Paper AS T2 ON T1.venue_id = T2.venue_id
GROUP BY T1.year`
  - Error: `no such table: Venue`
- `spider_test::109` (`e_commerce`): What is the date of all orders that have been placed by customers with at least 2 payment methods?
  - Gold: `SELECT date_order_placed FROM Orders WHERE customer_id IN ( SELECT T1.customer_id FROM Customers AS T1 JOIN Customer_Payment_Methods AS T2 ON T1.customer_id  =  T2.customer_id GROUP BY T1.customer_id HAVING count(*)  >=  2 )`
  - Pred: `SELECT DISTINCT T3.date_order_placed FROM Customers AS T1 INNER JOIN Customer_Payment_Methods AS T2 ON T1.customer_id = T2.customer_id GROUP BY T1.customer_id HAVING COUNT(T2.payment_method_code) >= 2`
  - Error: `no such column: T3.date_order_placed`
- `spider_test::1119` (`pilot_1`): What is the name of the least popular plane?
  - Gold: `SELECT plane_name FROM pilotskills GROUP BY plane_name ORDER BY count(*) LIMIT 1`
  - Pred: `SELECT plane_name FROM Hangar ORDER BY COUNT(*) ASC LIMIT 1`
  - Error: `misuse of aggregate: COUNT()`
- `spider_test::1160` (`pilot_1`): Return the names of the different planes, as well as the names of the oldest pilots who flew each.
  - Gold: `SELECT pilot_name ,  plane_name ,  max(age) FROM pilotskills GROUP BY plane_name`
  - Pred: `SELECT H.plane_name, P.pilot_name
FROM Hangar H
JOIN PilotSkills PS ON H.plane_name = PS.plane_name
JOIN (
    SELECT pilot_name, MAX(age) AS max_age
    FROM PilotSkills
    GROUP BY pilot_name
) AS OldestPilots ON PS.pilot_name = OldestPilots.pilot`
  - Error: `no such column: P.pilot_name`
- `spider_test::1185` (`district_spokesman`): Find the names of districts whose government links use a 'gov' domain.
  - Gold: `SELECT name FROM district WHERE Government_website LIKE "%gov%"`
  - Pred: `SELECT d.Name FROM district d
JOIN spokesman_district sd ON d.District_ID = sd.District_ID
JOIN spokesman sp ON sd.Spokesman_ID = sp.Spokesman_ID
WHERE sp.Government_website LIKE '%gov%'`
  - Error: `no such column: sp.Government_website`
- `spider_test::1187` (`district_spokesman`): Find all spokesman's names and speech titles.
  - Gold: `SELECT name ,  speach_title FROM spokesman`
  - Pred: `SELECT s.Name, sd.Speach_title FROM spokesman s JOIN spokesman_district sd ON s.Spokesman_ID = sd.Spokesman_ID`
  - Error: `no such column: sd.Speach_title`
- `spider_test::1195` (`district_spokesman`): Find the names of the districts which have had both spokesman with rank position 1 and 2.
  - Gold: `SELECT t3.name FROM spokesman AS t1 JOIN spokesman_district AS t2 ON t1.Spokesman_ID  =  t2.Spokesman_ID JOIN district AS t3 ON t3.district_id  =  t2.district_id WHERE t1.rank_position  =  1 INTERSECT SELECT t3.name FROM spokesman AS t1 JOIN spokesma`
  - Pred: `SELECT DISTINCT d.Name 
FROM district d 
JOIN spokesman_district sd ON d.District_ID = sd.District_ID 
WHERE sd.Spokesman_ID IN (
    SELECT sd2.Spokesman_ID 
    FROM spokesman_district sd2 
    WHERE sd2.Rank_position = 1
) 
AND sd.Spokesman_ID IN `
  - Error: `no such column: sd2.Rank_position`
- `spider_test::12` (`soccer_3`): What are the distinct countries of players with earnings higher than 1200000?
  - Gold: `SELECT DISTINCT Country FROM player WHERE Earnings  >  1200000`
  - Pred: `SELECT DISTINCT T2.Country FROM player AS T1 INNER JOIN club AS T2 ON T1.Club_ID = T2.Club_ID WHERE T1.Earnings > 1200000`
  - Error: `no such column: T2.Country`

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

## Ghi chú

- Kết quả chi tiết từng câu nằm cạnh `predictions.jsonl` của mỗi experiment: `evaluation_details_<experiment>.jsonl`.
- Metric JSON đầy đủ (kể cả per-DB) ở `evaluation/spider_test_metrics.json`.
- Đây là zero-shot base model (không adapter, không fine-tune) trên Spider 1.0 test.
