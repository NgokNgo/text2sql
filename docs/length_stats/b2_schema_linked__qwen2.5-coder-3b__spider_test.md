# Length statistics: b2_schema_linked

- **Model:** `qwen2.5-coder-3b` (`Qwen/Qwen2.5-Coder-3B-Instruct`)
- **Dataset:** `spider_test` - 2147 cau hoi
- **Prompt:** `direct_sql_linked` (`output_mode=direct`)
- **max_new_tokens hien tai:** 192
- **max_context_tokens:** 32768

## Input prompt tokens (full schema + cau hoi + chat template)

| count | mean | median | p90 | p95 | p99 | max |
|---:|---:|---:|---:|---:|---:|---:|
| 2147 | 235.48 | 220.0 | 361.4 | 385.0 | 405.0 | 419 |

- So cau vuot context (`prompt_tokens + max_new_tokens > max_context_tokens`): **0**
- Headroom con lai sau khi tru max_new_tokens hien tai: **32157** tokens
- Top prompt dai nhat:
  - `spider_test::224` (online_exams): 419 tokens
  - `spider_test::223` (online_exams): 417 tokens
  - `spider_test::220` (online_exams): 416 tokens
  - `spider_test::2051` (cre_Doc_Workflow): 415 tokens
  - `spider_test::2052` (cre_Doc_Workflow): 414 tokens

## Output tokens: gold SQL (tokenizer cua model)

| count | mean | median | p90 | p95 | p99 | max |
|---:|---:|---:|---:|---:|---:|---:|
| 2147 | 31.62 | 22.0 | 62.0 | 77.0 | 121.0 | 146 |

## De xuat

- `max_new_tokens` cho direct SQL (B0): **192** (tu p99: 160, tu max: 192)
- `max_new_tokens` cho reasoning (B1): **None** - chua co pilot reasoning; chay lai voi --pilot N de do do dai reasoning thuc te.

## Ghi chu

- Token duoc dem bang tokenizer that cua model; prompt gom chat template.
- B0 (direct) co the chot `max_new_tokens` tu phan bo gold SQL.
- B1 (reasoning) can chay pilot (`--pilot N`) de do do dai reasoning thuc te truoc khi chot cap.
- File JSON day du: `D:\text2sql\docs\length_stats\b2_schema_linked__qwen2.5-coder-3b__spider_test.json`
