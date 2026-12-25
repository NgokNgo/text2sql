# Schema linking (B2) – thống kê mức giảm context

- Dataset: `spider_test` – 2,147 câu
- Cấu hình: `experiments/configs/exp_b2_schema_linked.yaml` (max_tables=5, max_columns_per_table=12, small_table_columns=8, fk_bridge_hops=3)
- Fallback full schema (không match được token nào): **10** câu (0.47%)

| Chỉ số / câu hỏi | Full schema | Linked schema | Giảm |
|---|---:|---:|---:|
| Số bảng | 4.89 | 3.03 | **38.03%** |
| Số cột | 20.91 | 12.31 | **41.11%** |

Phân bố số bảng được chọn / câu hỏi:

| Số bảng | Số câu |
|---:|---:|
| 1 | 276 |
| 2 | 638 |
| 3 | 475 |
| 4 | 263 |
| 5 | 495 |

Token prompt (tokenizer Qwen2.5-Coder-3B-Instruct, test 2,147 câu): B2 linked mean **235.48**, p95 **385**, max **419** (so với B0 full schema: mean 336.54, p95 900.7, max 924; giảm ~30% token input). Chi tiết xem `docs/length_stats/b2_schema_linked__qwen2.5-coder-3b__spider_test.md`.
