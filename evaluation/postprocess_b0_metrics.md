# Spider 1.0 test – baseline metrics

- **Dataset:** `spider_test` – 2,147 câu (gold executable: 2147/2147)
- **Experiments:** `b0_direct` (qwen2.5-coder-3b, prompt `direct_sql`), `b0_direct_postproc` (qwen2.5-coder-3b, prompt `direct_sql`)
- **Evaluated at (UTC):** 2026-12-25T09:16:17+00:00

## Định nghĩa metric

- **EM (reference):** normalized SQL string exact match (lowercase, gộp whitespace, bỏ dấu `;` cuối).
- **SQL validity:** SQL dự đoán thực thi được trên SQLite DB tương ứng (read-only, authorizer chỉ cho SELECT/READ/FUNCTION, timeout).
- **Execution Accuracy (EX):** kết quả thực thi của SQL dự đoán khớp gold SQL. Nếu gold SQL có `ORDER BY` top-level thì so khớp thứ tự dòng; nếu không thì so multiset các dòng (không phân biệt thứ tự). Float làm tròn 6 chữ số; số cột và giá trị phải khớp.

## Kết quả tổng quan

| Experiment | Total | EM (ref) | EX (main) | SQL validity | Truncated | Errors |
|---|---|---|---|---|---|---|
| `b0_direct` | 2,147 | 395 (18.4%) | **1,442 (67.16%)** | 1,981 (92.27%) | 0 (0.0%) | 166 |
| `b0_direct_postproc` | 2,147 | 395 (18.4%) | **1,465 (68.23%)** | 2,080 (96.88%) | 0 (0.0%) | 67 |

**Lưu ý về kết quả rỗng (empty result):** EX tính cả các câu mà cả gold và prediction đều trả về 0 dòng. Số liệu tách riêng:

| Experiment | Gold rỗng | EX đúng trên gold rỗng | Gold không rỗng | EX đúng trên gold không rỗng |
|---|---:|---:|---:|---:|
| `b0_direct` | 54 | 28 (51.85%) | 2093 | 1414 (67.56%) |
| `b0_direct_postproc` | 54 | 32 (59.26%) | 2093 | 1433 (68.47%) |

| Experiment | Parse OK | Prompt tokens (mean) | Output tokens (mean) | Latency/câu (ms) | Tổng thời gian generate (s) |
|---|---:|---:|---:|---:|---:|
| `b0_direct` | 2,147 (100.0%) | 336.54 | 36.91 | 526.26 | 1129.9 |
| `b0_direct_postproc` | 2,147 (100.0%) | 336.54 | 36.91 | 526.26 | 1129.9 |

## So sánh cặp (EX)

| | Số câu | Tỉ lệ |
|---|---:|---:|
| Cả hai đúng | 1442 | 67.16% |
| Chỉ `b0_direct` đúng | 0 | 0.0% |
| Chỉ `b0_direct_postproc` đúng | 23 | 1.07% |
| Cả hai sai | 682 | 31.77% |
| Chênh EX (`b0_direct_postproc` − `b0_direct`) | | +1.07 pp |
| Chênh EM (`b0_direct_postproc` − `b0_direct`) | | +0.00 pp |

## Breakdown theo nhóm truy vấn (phân loại gold SQL)

| Kind | Questions | `b0_direct` EX | `b0_direct_postproc` EX | `b0_direct` EM | `b0_direct_postproc` EM |
|---|---:|---:|---:|---:|---:|
| `simple_select` | 318 | 78.3% (249/318) | 78.93% (251/318) | 25.79% (82/318) | 25.79% (82/318) |
| `order_limit` | 206 | 74.76% (154/206) | 77.18% (159/206) | 31.55% (65/206) | 31.55% (65/206) |
| `aggregation` | 576 | 70.49% (406/576) | 70.83% (408/576) | 33.51% (193/576) | 33.51% (193/576) |
| `join` | 701 | 60.2% (422/701) | 61.91% (434/701) | 0.14% (1/701) | 0.14% (1/701) |
| `nested` | 165 | 74.55% (123/165) | 74.55% (123/165) | 27.88% (46/165) | 27.88% (46/165) |
| `set_operation` | 181 | 48.62% (88/181) | 49.72% (90/181) | 4.42% (8/181) | 4.42% (8/181) |

## Phân tích lỗi

### `b0_direct`

- SQL không thực thi được: **166** / 2147
  - Theo loại: `no_such_column`=151, `other_error`=9, `no_such_table`=4, `syntax_error`=2
  - Message phổ biến: `no such column: T2.Name` ×7; `no such column: T2.Id` ×7; `no such column: T2.location` ×5; `misuse of aggregate function COUNT()` ×4; `no such column: T2.Country` ×3
- Thực thi được nhưng kết quả sai: **539** (`row_count_mismatch`=285, `value_mismatch`=208, `column_count_mismatch`=46)
- Bị cắt do `max_new_tokens`: **0** câu (EX đúng ở 0/0)

### `b0_direct_postproc`

- SQL không thực thi được: **67** / 2147
  - Theo loại: `no_such_column`=52, `other_error`=9, `no_such_table`=4, `syntax_error`=2
  - Message phổ biến: `misuse of aggregate function COUNT()` ×4; `no such column: oi.quantity` ×3; `no such column: T2.customer_first_name` ×2; `no such column: Racing_Series` ×2; `no such column: T2.address_details` ×2
- Thực thi được nhưng kết quả sai: **615** (`row_count_mismatch`=346, `value_mismatch`=221, `column_count_mismatch`=48)
- Bị cắt do `max_new_tokens`: **0** câu (EX đúng ở 0/0)

## Breakdown theo database

| Database | Questions | `b0_direct` EX | `b0_direct_postproc` EX | `b0_direct` EM | `b0_direct_postproc` EM |
|---|---:|---:|---:|---:|---:|
| `aan_1` | 90 | 54.44% (49/90) | 54.44% (49/90) | 4.44% (4/90) | 4.44% (4/90) |
| `address_1` | 80 | 65.0% (52/80) | 66.25% (53/80) | 10.0% (8/80) | 10.0% (8/80) |
| `advertising_agencies` | 90 | 77.78% (70/90) | 77.78% (70/90) | 11.11% (10/90) | 11.11% (10/90) |
| `art_1` | 114 | 46.49% (53/114) | 49.12% (56/114) | 10.53% (12/114) | 10.53% (12/114) |
| `bakery_1` | 104 | 40.38% (42/104) | 41.35% (43/104) | 5.77% (6/104) | 5.77% (6/104) |
| `bbc_channels` | 16 | 75.0% (12/16) | 75.0% (12/16) | 25.0% (4/16) | 25.0% (4/16) |
| `bike_racing` | 17 | 70.59% (12/17) | 70.59% (12/17) | 11.76% (2/17) | 11.76% (2/17) |
| `boat_1` | 78 | 70.51% (55/78) | 70.51% (55/78) | 25.64% (20/78) | 25.64% (20/78) |
| `book_1` | 78 | 71.79% (56/78) | 79.49% (62/78) | 8.97% (7/78) | 8.97% (7/78) |
| `book_press` | 44 | 59.09% (26/44) | 59.09% (26/44) | 18.18% (8/44) | 18.18% (8/44) |
| `book_review` | 21 | 85.71% (18/21) | 85.71% (18/21) | 38.1% (8/21) | 38.1% (8/21) |
| `car_racing` | 50 | 78.0% (39/50) | 78.0% (39/50) | 34.0% (17/50) | 34.0% (17/50) |
| `car_road_race` | 44 | 88.64% (39/44) | 88.64% (39/44) | 43.18% (19/44) | 43.18% (19/44) |
| `club_leader` | 17 | 76.47% (13/17) | 76.47% (13/17) | 41.18% (7/17) | 41.18% (7/17) |
| `conference` | 44 | 68.18% (30/44) | 68.18% (30/44) | 25.0% (11/44) | 25.0% (11/44) |
| `country_language` | 40 | 77.5% (31/40) | 80.0% (32/40) | 25.0% (10/40) | 25.0% (10/40) |
| `cre_Doc_Workflow` | 40 | 92.5% (37/40) | 92.5% (37/40) | 17.5% (7/40) | 17.5% (7/40) |
| `cre_Doc_and_collections` | 80 | 33.75% (27/80) | 33.75% (27/80) | 8.75% (7/80) | 8.75% (7/80) |
| `cre_Students_Information_Systems` | 76 | 67.11% (51/76) | 67.11% (51/76) | 6.58% (5/76) | 6.58% (5/76) |
| `customers_and_orders` | 82 | 85.37% (70/82) | 85.37% (70/82) | 25.61% (21/82) | 25.61% (21/82) |
| `district_spokesman` | 21 | 76.19% (16/21) | 76.19% (16/21) | 19.05% (4/21) | 19.05% (4/21) |
| `e_commerce` | 80 | 66.25% (53/80) | 66.25% (53/80) | 10.0% (8/80) | 10.0% (8/80) |
| `government_shift` | 40 | 65.0% (26/40) | 67.5% (27/40) | 12.5% (5/40) | 12.5% (5/40) |
| `headphone_store` | 44 | 65.91% (29/44) | 68.18% (30/44) | 36.36% (16/44) | 36.36% (16/44) |
| `institution_sports` | 40 | 77.5% (31/40) | 77.5% (31/40) | 27.5% (11/40) | 27.5% (11/40) |
| `movie_2` | 52 | 51.92% (27/52) | 53.85% (28/52) | 13.46% (7/52) | 13.46% (7/52) |
| `online_exams` | 40 | 80.0% (32/40) | 82.5% (33/40) | 40.0% (16/40) | 40.0% (16/40) |
| `pilot_1` | 82 | 60.98% (50/82) | 60.98% (50/82) | 23.17% (19/82) | 23.17% (19/82) |
| `planet_1` | 76 | 68.42% (52/76) | 72.37% (55/76) | 5.26% (4/76) | 5.26% (4/76) |
| `real_estate_rentals` | 72 | 54.17% (39/72) | 55.56% (40/72) | 11.11% (8/72) | 11.11% (8/72) |
| `region_building` | 40 | 92.5% (37/40) | 92.5% (37/40) | 40.0% (16/40) | 40.0% (16/40) |
| `restaurant_bills` | 30 | 90.0% (27/30) | 90.0% (27/30) | 43.33% (13/30) | 43.33% (13/30) |
| `sing_contest` | 20 | 70.0% (14/20) | 70.0% (14/20) | 5.0% (1/20) | 5.0% (1/20) |
| `soccer_3` | 40 | 82.5% (33/40) | 90.0% (36/40) | 45.0% (18/40) | 45.0% (18/40) |
| `tv_shows` | 15 | 93.33% (14/15) | 93.33% (14/15) | 46.67% (7/15) | 46.67% (7/15) |
| `university_rank` | 44 | 75.0% (33/44) | 75.0% (33/44) | 13.64% (6/44) | 13.64% (6/44) |
| `vehicle_driver` | 42 | 71.43% (30/42) | 71.43% (30/42) | 9.52% (4/42) | 9.52% (4/42) |
| `vehicle_rent` | 44 | 72.73% (32/44) | 72.73% (32/44) | 22.73% (10/44) | 22.73% (10/44) |
| `video_game` | 42 | 85.71% (36/42) | 85.71% (36/42) | 33.33% (14/42) | 33.33% (14/42) |
| `warehouse_1` | 78 | 62.82% (49/78) | 62.82% (49/78) | 19.23% (15/78) | 19.23% (15/78) |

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

### `b0_direct_postproc`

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
- `spider_test::1220` (`art_1`): What are the first and last names of the artist who lived the longest?
  - Gold: `SELECT lname ,  fname FROM artists ORDER BY deathYear - birthYear DESC LIMIT 1`
  - Pred: `SELECT T1.fname, T1.lname
FROM Artists AS T1
JOIN (
    SELECT painterID, MAX(deathYear - birthYear) AS maxAge
    FROM Artists
    GROUP BY painterID
) AS T2 ON T1.artistID = T2.painterID
WHERE T2.maxAge = (SELECT MAX(maxAge) FROM (
    SELECT paint`
  - Error: `no such column: painterID`
- `spider_test::1221` (`art_1`): Give the full name of the artist who lived the longest.
  - Gold: `SELECT lname ,  fname FROM artists ORDER BY deathYear - birthYear DESC LIMIT 1`
  - Pred: `SELECT T1.fname, T1.lname FROM Artists AS T1 INNER JOIN (
    SELECT painterID, MAX(deathYear - birthYear) AS maxAge
    FROM Artists
    GROUP BY painterID
) AS T2 ON T1.artistID = T2.painterID ORDER BY T2.maxAge DESC LIMIT 1`
  - Error: `no such column: painterID`
- `spider_test::126` (`bbc_channels`): Find the name and age of the director who is in charge of the most programs?
  - Gold: `SELECT t2.name ,  t2.age FROM program AS t1 JOIN director AS t2 ON t1.director_id  =  t2.director_id GROUP BY t1.director_id ORDER BY count(*) DESC LIMIT 1`
  - Pred: `SELECT d.Name, d.Age
FROM director d
JOIN director_admin da ON d.Director_ID = da.Director_ID
GROUP BY d.Director_ID
ORDER BY COUNT(da.Program_ID) DESC
LIMIT 1`
  - Error: `no such column: da.Program_ID`
- `spider_test::1299` (`art_1`): Tell me the height and id number of the widest painting in gallery 240.
  - Gold: `SELECT paintingID ,  height_mm FROM paintings WHERE LOCATION  =  'Gallery 240' ORDER BY width_mm DESC LIMIT 1`
  - Pred: `SELECT T1.height_mm, T1.paintingID FROM Paintings AS T1 INNER JOIN Galleries AS T2 ON T1.galleryID = T2.galleryID WHERE T2.galleryID = 240 ORDER BY T1.width_mm DESC LIMIT 1`
  - Error: `no such table: Galleries`

## Ghi chú

- Kết quả chi tiết từng câu nằm cạnh `predictions.jsonl` của mỗi experiment: `evaluation_details_<experiment>.jsonl`.
- Metric JSON đầy đủ (kể cả per-DB) ở `evaluation/spider_test_metrics.json`.
- Đây là zero-shot base model (không adapter, không fine-tune) trên Spider 1.0 test.
