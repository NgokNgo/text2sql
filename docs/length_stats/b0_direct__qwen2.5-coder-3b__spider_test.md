# Length statistics: b0_direct

- **Model:** `qwen2.5-coder-3b` (`Qwen/Qwen2.5-Coder-3B-Instruct`)
- **Dataset:** `spider_test` - 2147 cau hoi
- **Prompt:** `direct_sql` (`output_mode=direct`)
- **max_new_tokens hien tai:** 192
- **max_context_tokens:** 32768

## Input prompt tokens (full schema + cau hoi + chat template)

| count | mean | median | p90 | p95 | p99 | max |
|---:|---:|---:|---:|---:|---:|---:|
| 2147 | 336.54 | 273.0 | 576.4 | 900.7 | 909.0 | 924 |

- So cau vuot context (`prompt_tokens + max_new_tokens > max_context_tokens`): **0**
- Headroom con lai sau khi tru max_new_tokens hien tai: **31652** tokens
- Top prompt dai nhat:
  - `spider_test::444` (cre_Students_Information_Systems): 924 tokens
  - `spider_test::461` (cre_Students_Information_Systems): 920 tokens
  - `spider_test::443` (cre_Students_Information_Systems): 919 tokens
  - `spider_test::462` (cre_Students_Information_Systems): 919 tokens
  - `spider_test::441` (cre_Students_Information_Systems): 917 tokens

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
- File JSON day du: `D:\text2sql\docs\length_stats\b0_direct__qwen2.5-coder-3b__spider_test.json`
