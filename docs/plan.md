---
title: Text2SQL: baseline với các phương pháp hot nhất — và vì sao đây là bài toán lý tưởng cho RL cho LLM
description: Thử nghiệm các baseline Text2SQL từ zero-shot, CoT, schema linking, self-consistency, agentic self-correction đến GRPO với execution reward trên một dataset dễ đã được kiểm soát — và phân tích sâu lỗi do model lẫn lỗi annotation của dữ liệu.
date: 2026-12-??   # TODO: ngày publish
lang: vi
tags: ['Ngó Kĩ', 'Text-to-SQL', 'Reinforcement Learning', 'LLMs']
# cover: https://image.ngocngotech.com/blog/...   # TODO
# coverAlt: ...
---

<!--
GHI CHÚ SOẠN BÀI
- [TODO] = số liệu/kết quả điền sau khi chạy thí nghiệm.
- Dataset đề xuất: Spider 1.0 dev, subset ~200 câu / 20 DB (fallback: DB nhỏ tự dựng kiểu Chinook, 100–150 câu).
- Repo/notebook thí nghiệm: [TODO: link GitHub].
-->

# Outline bài viết

## 1. Mở đầu: vì sao là Text2SQL ở thời điểm này

- Text2SQL (NL2SQL) là gì, use case thực tế (BI self-service, trợ lý dữ liệu nội bộ, agent gọi tool SQL).
- Nghịch lý hiện tại: model ngày càng mạnh nhưng **benchmark dùng để đo lại đang có lỗi annotation** — dẫn paper VLDB 2026 *Pervasive Annotation Errors Break Text-to-SQL Benchmarks and Leaderboards* (BIRD mini-dev ~52.8%, Spider 2.0-Snow ~62.8% lỗi trong mẫu khảo sát; cộng đồng vẫn đang sửa). Vì vậy chạy đua leaderboard lúc này dễ đo sai.
- Câu hỏi của bài:
  1. Trên một dataset **dễ nhưng được kiểm soát**, các phương pháp đang hot đạt gì và sai ở đâu?
  2. Lỗi nào đến từ model, lỗi nào đến từ chính dữ liệu?
  3. Vì sao Text2SQL là bài toán lý tưởng để nói về **RL cho LLM** (verifiable reward)?
- Phạm vi: không nhằm SOTA, nhằm minh hoạ pipeline, so sánh công bằng và phân tích lỗi có kiểm chứng.

## 2. Một ví dụ trước khi vào chi tiết

- Walkthrough 1 câu hỏi trên 1 DB nhỏ: schema → câu hỏi tiếng Việt/Anh → SQL → chạy trên SQLite → bảng kết quả.
- Chỉ ra ngay 3 điểm khó xuất hiện trong ví dụ:
  - **Schema linking**: câu hỏi dùng từ tự nhiên ("doanh thu", "khách hàng mới") ↔ tên bảng/cột thật.
  - **Join + aggregation**: cần nối bảng và `GROUP BY`/`HAVING` đúng.
  - **Ambiguity**: câu hỏi mơ hồ, SQL đúng phụ thuộc giả định.
- Chốt ý dẫn sang RL: SQL chạy được và so được kết quả → **reward kiểm chứng được bằng chương trình**, không cần reward model.

## 3. Setup thực nghiệm & thống kê sơ bộ

### 3.1 Dataset
- **Spider 1.0 dev**, subset ~200 câu / 20 DB:
  - Lý do chọn: dễ hơn BIRD/Spider 2.0, ít dính lỗi annotation hơn theo paper VLDB 2026, public và nhẹ.
  - Cách chọn subset: [TODO: chiến lược chia đều DB / độ khó / loại câu hỏi].
- Thống kê sơ bộ (bảng):
  - Số DB, số bảng/DB, số cột trung bình, tổng schema tokens.
  - Số câu hỏi theo loại: `SELECT` đơn giản / aggregation / `JOIN` / nested / `ORDER BY`+`LIMIT`.
  - Độ khó: easy / medium / hard / extra.
  - Độ dài SQL trung bình, số bảng tham gia trung bình.

### 3.2 Metric
- **Execution Accuracy (EX)** là metric chính: chạy SQL dự đoán và SQL vàng trên cùng DB, so sánh kết quả sau chuẩn hoá (thứ tự dòng khi không có `ORDER BY`, thứ tự cột, làm tròn số).
- Exact-match/String-match chỉ dùng tham khảo (không phản ánh SQL tương đương).
- Kèm **cost (token, $/1000 câu)**, **latency**, và **pass@N / self-consistency N mẫu**.
- Ghi chú các trường hợp EX có thể "đúng giả" (kết quả trùng ngẫu nhiên) → cần audit thủ công.

### 3.3 Model & môi trường
- Model API dùng cho baseline inference: [TODO: chốt danh sách, ví dụ 1 model mạnh + 1 model nhỏ].
- Open-weight model cho SFT/GRPO: [TODO: ví dụ Qwen2.5-Coder-0.5B/1.5B/7B].
- Tham số: temperature, seed, số lần chạy; ngân sách token dự kiến [TODO].

## 4. Các phương pháp thử nghiệm (baseline ladder)

Giới thiệu thứ tự tăng dần theo độ phức tạp, mỗi mục: ý tưởng → cách làm/prompt → chi phí → kết quả (điền ở mục 5) → ví dụ lỗi điển hình.

### 4.1 B0 — Zero-shot
- Schema dạng text + câu hỏi → SQL, không ví dụ.

### 4.2 B1 — Few-shot CoT + schema linking (kiểu DIN-SQL)
- Phân rã 3 bước: schema linking → phân loại câu hỏi → viết SQL kèm suy luận ngắn.

### 4.3 B2 — Structured schema (kiểu M-Schema / XiYan-SQL)
- Biểu diễn schema có cấu trúc (bảng, khóa chính/ngoại, kiểu dữ liệu, mô tả ngắn), giảm token và giảm nhầm tên cột.

### 4.4 B3 — Self-consistency / execution voting
- Sinh N ứng viên (temperature > 0), chạy tất cả, bỏ ứng viên lỗi execution, vote theo **kết quả trả về** (không vote theo chuỗi SQL).
- Phân tích trade-off N vs accuracy vs cost.

### 4.5 B4 — Agentic execution-guided self-correction (kiểu MAC-SQL / CHESS / ReFoRCE)
- Vòng lặp: sinh SQL → execute → đọc lỗi/không có kết quả → suy luận sửa → execute lại (giới hạn K vòng).
- Có thể thêm tool: liệt kê giá trị phân biệt của cột, xem schema chi tiết khi cần.
- Ghi chú rủi ro: agent tự "sửa" đúng cú pháp nhưng lệch ý nghĩa câu hỏi; cần giới hạn vòng và bước xác nhận.

### 4.6 B5 — SFT + GRPO với execution reward
- SFT trên một split train nhỏ [TODO: nguồn train] → policy model.
- Reward thiết kế:
  - Outcome reward: 1 nếu execution khớp kết quả vàng, 0 nếu không/chạy lỗi.
  - Partial reward (tuỳ chọn): format/đúng tên bảng cột/đúng schema.
  - Công thức [TODO: viết gọn reward = r_outcome + λ·r_partial].
- GRPO: lấy N rollout/câu hỏi, tính advantage tương đối trong nhóm, cập nhật policy; dẫn paper DeepSeekMath/DeepSeek-R1 cho GRPO và các công trình Text2SQL-RL (SQL-R1, Reasoning-SQL, RewardSQL, MTIR-SQL).
- Nếu cannot train đủ: chỉ thí nghiệm quy mô nhỏ (model 0.5B–1.5B, vài trăm câu, LoRA) để minh hoạ.
- Cảnh báo **reward hacking**: SQL sai nhưng tình cờ khớp kết quả trên 1 DB; dẫn paper *Single-Database Rewards Are Hackable: Counterfactual Execution for Trustworthy Text-to-SQL RL* (reward hack 54.1% → 1.9% khi dùng counterfactual DB reward).

## 5. Kết quả tổng quan

- Bảng chính: `Method | EX (overall) | EX (theo loại câu hỏi) | tokens/câu | latency | $/1000 câu`.
- Biểu đồ/bảng so sánh B0–B5.
- Nhận xét chính:
  - Method nào cải thiện mạnh nhất trên câu dễ / câu khó?
  - Test-time compute (self-consistency, self-correction) lợi bao nhiêu so với chi phí?
  - Khoảng cách model API mạnh vs model nhỏ + SFT/RL.
  - Trên dataset dễ, bức tranh có khác gì so với leaderboard BIRD/Spider 2.0?

## 6. Phân tích lỗi & thống kê sâu về vấn đề dữ liệu

### 6.1 Taxonomy lỗi của model
- Phân loại 50–100 case sai:
  - Hallucination tên bảng/cột.
  - Schema linking sai (chọn nhầm bảng/cột tương tự).
  - Join sai / thiếu join.
  - Sai aggregation, `GROUP BY`, `HAVING`, điều kiện lọc.
  - Hiểu sai câu hỏi (ambiguity, temporal semantics).
  - Sai dialect/function (`strftime`, date, cast...).
  - Đúng ý nhưng sai định dạng kết quả.
- Bảng: tỷ lệ từng loại lỗi theo từng baseline; ví dụ minh hoạ cho loại phổ biến nhất.

### 6.2 Audit annotation của dataset
- Chọn mẫu [TODO: 50–100 câu], tự kiểm chứng theo protocol của paper VLDB 2026: chạy SQL vàng, soát câu hỏi ↔ SQL ↔ kết quả.
- Phân loại lỗi annotation: question–SQL mismatch, thiếu external knowledge/schema, ambiguous, sai kết quả khi chạy.
- Tỷ lệ lỗi tìm thấy trên subset so với con số công bố của BIRD mini-dev / Spider 2.0-Snow.
- **Loss breakdown** hoặc bảng đối chiếu: "EX gốc" vs "EX sau khi loại/ sửa các case lỗi annotation" — cho thấy chênh lệch có thể tới [TODO] điểm.
- Nhấn mạnh: đây là lý do vì sao cộng đồng đang fix data, và việc fix tốn thời gian/khó tự động.

### 6.3 Khi nào lỗi thuộc về model, khi nào thuộc về data
- Ranh giới mờ: nếu câu hỏi mơ hồ thì "SQL sai" có thể không thực sự sai.
- Bàn về việc benchmark cần: annotation nhiều người kiểm, test-suite, hoặc thay bằng đánh giá theo kết quả + kiểm tra tính hợp lệ.

### 6.4 Reward hacking và chất lượng reward
- Liên hệ lỗi annotation ↔ reward noise: nhãn sai thì reward phạt đúng, thưởng sai.
- Execution reward trên 1 DB snapshot có thể bị hack → cần counterfactual DB, nhiều seed dữ liệu, hoặc kiểm tra ngữ nghĩa SQL.

## 7. Các vấn đề được giải quyết

- Bảng map: vấn đề → phương pháp giải quyết được → mức độ hiệu quả:
  - Thiếu ngữ cảnh schema / schema dài → B1/B2.
  - Bất định khi sinh SQL → B3 (majority theo execution).
  - Lỗi cú pháp / lỗi execution → B4 (feedback loop).
  - Kém tổng quát hoá, phụ thuộc prompt → B5 (SFT + RL với reward kiểm chứng).
- Điều gì **không** giải quyết được: ambiguity trong câu hỏi, schema quá lớn vượt context, lỗi annotation của nhãn vàng.
- Kết luận trung thực: trên dataset dễ, nhiều phương pháp đã bão hoà → cần dataset khó hơn hoặc phân tích chất lượng dữ liệu thay vì chỉ nhìn accuracy.

## 8. Ứng dụng thực tế

- Pipeline production gợi ý:
  - Schema indexing / retrieval (RAG schema) cho DB nhiều bảng.
  - Guardrail: DB user read-only, timeout, `LIMIT`, validate SQL bằng parser (SQLGlot), chặn DDL/DML.
  - Kiểm tra kết quả rỗng bất thường → hỏi lại người dùng thay vì đoán.
  - Logging & feedback loop: lưu câu hỏi, SQL, kết quả để cải thiện.
- Khi nào dùng prompt + vài tool là đủ, khi nào cần fine-tune/RL (chi phí, độ tin cậy, domain riêng).
- Use case: BI tự phục vụ, trợ lý dữ liệu nội bộ, agent gọi SQL như một tool.

## 9. Hạn chế & hướng cải thiện tương lai

- Hạn chế thí nghiệm: subset nhỏ, một dialect (SQLite), không có multi-turn, chưa có schema doanh nghiệp lớn, số seed hạn chế.
- Dữ liệu: cần benchmark sạch hơn (Spider 2.0, BIRD-Critic, các nỗ lực cộng đồng sửa annotation); quy trình audit annotation có thể tái sử dụng.
- RL/reward: counterfactual execution reward, process reward, reward model; tránh reward hacking.
- Hướng mở rộng:
  - Test-time scaling có kiểm soát (chi phí/độ chính xác).
  - Tool-integrated RL (MTIR-SQL), RL cho agent dùng code interpreter.
  - Sinh dữ liệu tổng hợp (kiểu OmniSQL) kết hợp lọc chất lượng.
  - Đánh giá thêm độ hiệu quả truy vấn và an toàn, không chỉ EX.

## 10. Kết luận

- Tóm tắt kết quả chính và bài học về data quality + reward quality.
- Chốt thông điệp nối 2 bài trước: từ post-training LLM (`how-llm-trained`) và Q-learning (`rl-with-snake-game`) → Text2SQL là ví dụ gọn để hiểu RLVR/GRPO, nhưng data lỗi thì RL cũng học sai.
- Link repo/notebook và lời mời thảo luận.

## Tài liệu tham khảo

- Spider 1.0 (Yu et al., 2018)
- DIN-SQL, MAC-SQL, CHESS, ReFoRCE, M-Schema / XiYan-SQL
- DeepSeekMath / DeepSeek-R1 (GRPO)
- SQL-R1, Reasoning-SQL, RewardSQL, MTIR-SQL
- *Pervasive Annotation Errors Break Text-to-SQL Benchmarks and Leaderboards* (VLDB 2026)
- *Single-Database Rewards Are Hackable: Counterfactual Execution for Trustworthy Text-to-SQL RL* (2026)
- [TODO: bổ sung link cụ thể cho từng tài liệu khi viết]
