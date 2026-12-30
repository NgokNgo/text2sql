# Baseline experiments (Spider 1.0)

Thư mục này chứa framework chạy các baseline Text-to-SQL có thể cấu hình lại, phục vụ thí nghiệm và lưu output để chạy metric lại mà không cần chạy model.

## Baseline hiện có

| Tên | Config | Prompt | Mô tả |
|---|---|---|---|
| B0 – direct | `configs/exp_b0_direct.yaml` | `prompts/direct_sql.yaml` | Input full schema của DB + câu hỏi, model xuất trực tiếp **chỉ SQL**, không reasoning |
| B1 – reasoning | `configs/exp_b1_cot.yaml` | `prompts/cot_sql.yaml` | Input full schema + câu hỏi, model viết `Reasoning: ...` rồi chốt `Final SQL: ```sql ...```` |

Mặc định cả hai dùng `Qwen/Qwen2.5-Coder-3B-Instruct` (base model, không adapter), greedy decoding (`do_sample: false`), dataset `spider_test` (`data/test.json`, 2,147 câu) vì chỉ đánh giá zero-shot, không train. Prompt tiếng Anh ngắn gọn: schema đầy đủ của DB + câu hỏi.

## Cấu trúc

```text
experiments/
├── cli.py                # entrypoint: lengths / run / run-suite
├── config.py             # load YAML, override, resolve output dir
├── dataset.py            # đọc split JSON + tables metadata + kiểm tra DB
├── schema.py             # build full schema context (bảng/cột/type/PK/FK)
├── prompts.py            # render messages từ prompt config
├── model.py              # load tokenizer/model, generate batch
├── extract.py            # tách SQL từ output direct / CoT
├── stats.py              # thống kê độ dài token + pilot reasoning
├── runner.py             # chạy inference, resume, ghi JSONL/log/summary
├── configs/
│   ├── models/*.yaml
│   ├── datasets/*.yaml
│   ├── prompts/*.yaml
│   ├── exp_b0_direct.yaml
│   ├── exp_b1_cot.yaml
│   └── suite_baselines.yaml
├── tests/test_core.py
└── outputs/              # (gitignored) kết quả từng run
```

## Cài đặt

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

- Trên server NVIDIA: cài PyTorch bản CUDA trước khi `pip install -r requirements.txt`.
- Muốn dùng 4-bit trên CUDA: cài thêm `bitsandbytes` và bật `--load-in-4bit` (hoặc `load_in_4bit: true` trong config model).
- Chạy local CPU cũng được: `device: auto` tự chọn `cuda` nếu có, còn lại `cpu`; dtype auto chọn bfloat16 trên CPU.

## 1. Thống kê độ dài token (chọn max input/output)

Lệnh chỉ tải tokenizer (không tải model weights, không inference):

```powershell
python -m experiments.cli lengths --config exp_b0_direct
python -m experiments.cli lengths --config exp_b1_cot
```

Kết quả ghi vào `docs/length_stats/<exp>__<model>__<dataset>.md` và `.json`, gồm:
- phân bố token prompt thật (full schema + câu hỏi + chat template): mean/median/p90/p95/p99/max, số câu vượt context, headroom;
- top 5 prompt dài nhất;
- phân bố token gold SQL;
- đề xuất `max_new_tokens` cho direct SQL.

Với B1 (reasoning), gold SQL chỉ là lower bound. Cần chạy pilot (có inference) để đo độ dài reasoning thực tế:

```powershell
python -m experiments.cli lengths --config exp_b1_cot --pilot 40 --pilot-max-new-tokens 1024
```

Pilot lưu output tại `docs/length_stats/pilot_b1_cot__...jsonl` và đề xuất cap `max_new_tokens` cho B1. Sau đó cập nhật số vào `generation.max_new_tokens` trong config experiment tương ứng.

Kết quả đã chạy cho `qwen2.5-coder-3b` trên `spider_test` (prompt tiếng Anh ngắn gọn):

| Experiment / dataset | Input tokens (mean / p95 / max) | Gold SQL tokens (mean / p99 / max) | `max_new_tokens` |
|---|---:|---:|---:|
| B0 direct / test | 336.5 / 900.7 / 924 | 31.6 / 121 / 146 | 192 (đã set trong config) |
| B1 cot / test | 359.5 / 923.7 / 947 | 31.6 / 121 / 146 | 512 (đã set; 30-sample thực tế max 345 token) |

Tất cả đều cách xa context 32,768 token (0 câu vượt context). Benchmark 30 sample trên máy local: xem `docs/analysis.md`.

Có thể override nhanh khi đo:

```powershell
python -m experiments.cli lengths --config exp_b0_direct --model qwen2.5-coder-3b --dataset spider_test
```

## 2. Chạy inference

Chạy thử 5 câu:

```powershell
python -m experiments.cli run --config exp_b0_direct --limit 5 --run-tag smoke
```

Chạy full `test` (2,147 câu; dùng trên server hoặc có thể chạy nền):

```powershell
python -m experiments.cli run --config exp_b0_direct
python -m experiments.cli run --config exp_b1_cot
```

Chạy cả hai baseline trong 1 lệnh (phù hợp đẩy lên server chạy AFK):

```powershell
python -m experiments.cli run-suite --config suite_baselines
```

Trên server Linux chỉ cần chạy nền:

```bash
nohup python -m experiments.cli run-suite --config suite_baselines \
  > experiments/outputs/suite_baselines.nohup.log 2>&1 &
```

Mỗi experiment tự có `run.log` riêng trong thư mục output.

### Resume / chạy lại

- Mặc định `resume: true`: chạy lại đúng lệnh cũ sẽ bỏ qua các `id` đã có trong `predictions.jsonl` và chạy tiếp phần còn thiếu.
- Nếu config khác với run cũ trong cùng thư mục output, runner dừng và báo cần `--run-tag` mới (hoặc `--force` để ghi đè).
- `--force`: xoá `predictions.jsonl`/`summary.json` của output dir hiện tại và chạy lại từ đầu.
- `--no-resume`: không đọc kết quả cũ (sẽ báo lỗi nếu file đã tồn tại, trừ khi dùng `--force`).
- Lỗi từng câu được ghi vào JSONL (`error`) và không làm dừng cả run.

## 3. Đổi model / dataset / prompt

Không cần sửa code: tạo file YAML mới trong `experiments/configs/{models,datasets,prompts}/` rồi truyền tên:

```powershell
# Đổi model
python -m experiments.cli run --config exp_b0_direct --model qwen2.5-coder-7b

# Đổi dataset
python -m experiments.cli run --config exp_b0_direct --dataset spider_test

# Đổi cả model + dataset + run tag mới
python -m experiments.cli run --config exp_b1_cot --model qwen2.5-coder-7b --dataset spider_test --run-tag exp002

# Override bất kỳ key nào trong config resolved
python -m experiments.cli run --config exp_b0_direct --set generation.max_new_tokens=192 --limit 20
```

Ví dụ thêm model `experiments/configs/models/qwen2.5-coder-7b.yaml`:

```yaml
name: qwen2.5-coder-7b
path: Qwen/Qwen2.5-Coder-7B-Instruct
device: auto
dtype: auto
load_in_4bit: true
max_context_tokens: 32768
```

Ví dụ thêm dataset mới `experiments/configs/datasets/custom.yaml` (cùng format Spider JSON):

```yaml
name: custom
questions_file: data/custom.json
tables_file: data/tables.json
db_root: database/spider
limit: 200
db_ids: [concert_singer, world_1]
shuffle: false
sample_seed: 42
```

Sau đó thêm dòng tương ứng vào `exp_*.yaml` hoặc truyền `--model/--dataset/--prompt`. Tên output sẽ tự có model name + dataset name để không lẫn kết quả.

## 4. Output phục vụ chạy lại metric

Thư mục output mặc định:

```text
experiments/outputs/<experiment>/<model>/<dataset>[/<run-tag>]/
├── resolved_config.yaml   # cấu hình đầy đủ đã resolve
├── run_meta.json          # git commit, thời gian, command, python, platform
├── predictions.jsonl      # 1 dòng / câu hỏi (append + flush + resume)
├── summary.json           # tổng hợp xong/lỗi/parse_ok/truncated/token/latency
└── run.log                # log tiến độ + ETA
```

Mỗi dòng `predictions.jsonl`:

```json
{
  "id": "spider_test::0",
  "index": 0,
  "db_id": "concert_singer",
  "question": "How many singers do we have?",
  "gold_sql": "SELECT count(*) FROM singer",
  "experiment": "b0_direct",
  "model": "qwen2.5-coder-3b",
  "dataset": "spider_test",
  "prompt": "direct_sql",
  "raw_output": "SELECT count(*) FROM singer",
  "pred_sql": "SELECT count(*) FROM singer",
  "parse_ok": true,
  "extract_method": "code_fence",
  "prompt_tokens": 812,
  "output_tokens": 7,
  "finish_reason": "stop",
  "latency_ms": 421.5,
  "error": null,
  "timestamp": "2026-12-24T15:00:00+00:00"
}
```

- `raw_output` luôn được giữ lại kể cả khi `parse_ok=false`, nên có thể viết lại extractor hoặc chạy lại metric offline.
- `finish_reason = "length"` cho biết output bị cắt bởi `max_new_tokens` → `summary.json` có tỷ lệ `truncated_rate_percent` để kiểm tra cap.
- `id` ổn định theo tên dataset + index gốc trong file JSON, dùng để resume và join với gold.
- `summary.json` chứa thống kê `prompt_tokens/output_tokens/latency_ms` sau khi chạy để đối chiếu với bước `lengths`.

## 5. Thí nghiệm schema linking / oracle

### B2 – Gold oracle (giới hạn trần)

- Config: `experiments/configs/exp_b2_gold_oracle.yaml` (prompt `direct_sql_linked`, `schema_linking.mode: gold_oracle`, `max_new_tokens: 192`).
- Dùng `sqlglot` parse + qualify **gold SQL** để lấy đúng bảng/cột mà gold tham chiếu (alias, subquery, CTE, `SELECT *`), không thêm gì khác. **Không phải baseline công bằng** vì dùng gold lúc tạo context — chỉ để đo trần.
- Context trên `spider_test` (2,147 câu): bảng trung bình 4.89 → **1.57 (−67.9%)**; cột 20.91 → **2.91 (−86.1%)**; input tokens mean **126.9** / p95 194 / max 259; fallback 0.
- Chi tiết: `docs/analysis.md`.
- Chạy:
  ```powershell
  python -m experiments.cli lengths --config exp_b2_gold_oracle
  python -m experiments.cli run --config exp_b2_gold_oracle --run-tag oracle_t4
  ```
  Trên Kaggle T4:
  ```bash
  python -m experiments.cli run --config exp_b2_gold_oracle \
    --dataset spider_test --run-tag t4 --device cuda:0 --dtype float16 \
    --output-root /kaggle/working/experiments_outputs \
    --set runtime.batch_size=4 --set model.path=/kaggle/input/text2sql-assets/model/qwen2.5-coder-3b-instruct
  ```

### B3 – Lexical schema linking / RAG-lite (`b3_schema_linked`)

- Config: `experiments/configs/exp_b3_schema_linked.yaml` (prompt `direct_sql_linked`, mode `lexical`).
- Code: `experiments/schema_linking.py` (`PromptContextBuilder`, `link_schema`, `extract_gold_schema`, `link_schema_gold`).
- Cách hoạt động:
  - Tokenize tên bảng/cột (tách snake_case/camelCase, stem số ít/động từ), chấm điểm bảng theo overlap với câu hỏi, chuẩn hoá IDF trên các bảng trong DB.
  - Chọn tối đa `max_tables` bảng điểm cao nhất; thêm bảng bridge theo đường đi FK ngắn nhất giữa các bảng được chọn (`fk_bridge_hops`).
  - Cột: luôn giữ PK/FK; giữ cột match token; bảng nhỏ (≤ `small_table_columns`) giữ toàn bộ cột; bảng lớn chỉ giữ cột match + key, tối đa `max_columns_per_table`.
  - Không match token nào → fallback toàn bộ schema (`fallback_full: true`).
- Context trên `spider_test`: bảng 4.89 → **3.03 (−38.0%)**; cột 20.91 → **12.31 (−41.1%)**; input tokens mean **235.5** / p95 385 / max 419; fallback full 10 câu (0.47%).
- Chi tiết: `docs/analysis.md`.
- Notebook kiểm tra ranking thủ công: `notebooks/schema_linking_ranking.ipynb` (set `QUESTION_INDEX`, xem ranking bảng/cột, matched tokens, lý do chọn/loại, so với gold oracle, thống kê recall trên `AGGREGATE_LIMIT` câu).
- Chạy:
  ```powershell
  python -m experiments.cli lengths --config exp_b3_schema_linked
  python -m experiments.cli run --config exp_b3_schema_linked
  # local smoke:
  python -m experiments.cli run --config exp_b3_schema_linked --limit 2 --run-tag local_smoke --set model.path=model/qwen2.5-coder-3b-instruct
  ```
  Trên Kaggle T4:
  ```bash
  python -m experiments.cli run --config exp_b3_schema_linked \
    --dataset spider_test --run-tag t4 --device cuda:0 --dtype float16 \
    --output-root /kaggle/working/experiments_outputs \
    --set runtime.batch_size=4 --set model.path=/kaggle/input/text2sql-assets/model/qwen2.5-coder-3b-instruct
  ```
  Output: `experiments/outputs/b3_schema_linked/.../t4/`.

### B4/B5 – Gold value oracle (trần value-cell)

B2 chỉ cho đúng bảng/cột; **B4** cho thêm đúng **giá trị (cell value)** trích từ gold SQL — đo trần khi cả schema lẫn value đều đúng.

- Code: `experiments/schema_linking.py` (`extract_gold_values` + `PromptContextBuilder` nhận thêm `value_cfg`); config thêm key `value_linking`.
- `extract_gold_values` lấy literal (chuỗi/số) trong gold SQL bằng `sqlglot`, bỏ qua `LIMIT`/`OFFSET` (chỉ số dòng, không phải cell value). Prompt được nối thêm block `Relevant values:`.
- Hai biến thể (đều `value_linking.mode: gold`, chỉ cần `sqlglot`):

  | Config | Schema | Value | Đo gì |
  |---|---|---|---|
  | `exp_b4_gold_values` | `gold_oracle` (bảng+cột vàng) | vàng | Trần schema + value |
  | `exp_b5_gold_values_full` | full schema | vàng | Trần value riêng (tách khỏi schema linking) |

- Thang đo: `B0 full (67.16% EX)` → `B2 (trần schema)` → `B4 (trần schema+value)`. Khoảng cách **B2 → B4** cho biết value-cell đáng giá bao nhiêu; **B3 → B2** cho biết schema linking còn cách trần bao xa.
- Chạy 1 lượt cả B2 + B4 + B5 + B3 bằng suite `suite_oracles` (Kaggle notebook `kaggle/run_oracles.ipynb`):

  ```powershell
  python -m experiments.cli run-suite --config suite_oracles --dataset spider_test --run-tag t4 `
    --device cuda:0 --dtype float16 --set runtime.batch_size=4 `
    --set model.path=/kaggle/input/text2sql-assets/model/qwen2.5-coder-3b-instruct
  ```

## 6. Chạy trên Kaggle T4 x2

Notebook [`kaggle/run_all.ipynb`](../kaggle/run_all.ipynb) và helper [`kaggle/run_baselines.py`](../kaggle/run_baselines.py) chạy B0 + B1 trên `spider_test` với GPU T4 x2 (song song `cuda:0`/`cuda:1`; 1 GPU thì tuần tự), dùng `float16` + batch size cấu hình trong CONFIG cell, tự chạy smoke 5 câu trước rồi full và zip output. Cần chuẩn bị 2 Kaggle dataset `text2sql-assets` (Spider data + 206 SQLite + model Qwen2.5-Coder-3B-Instruct local) và `text2sql-code` (snapshot repo), cùng `requirements-kaggle.txt` (không cài lại `torch` CUDA của Kaggle). Chi tiết cấu trúc dataset, cài đặt notebook, resume và tải output: xem [`kaggle/README.md`](../kaggle/README.md). Stage dataset local bằng `python scripts/prepare_kaggle_datasets.py`.

## 7. Test nhanh (không cần model)

```powershell
python -m unittest discover -s experiments/tests -v
```

## 8. Tiến độ thí nghiệm

Bảng tiến độ tổng hợp:
- [`docs/experiment_progress.html`](../docs/experiment_progress.html) — dashboard HTML đẹp, mở trực tiếp xem read-only.
- [`docs/experiment_progress.md`](../docs/experiment_progress.md) — bản Markdown (bảng HTML merge ô ngày bằng `rowspan`).

Nguồn dữ liệu: `docs/experiment_progress.json` (các cột `date`, `experiment`, `status`, `model`, `change`, `ex`, `em`, `sql_validity`, `errors`, `output_tokens`, `delta_ex`, `note`).

### Xem + thêm/sửa/xoá trực tiếp trên localhost

```powershell
python scripts/progress_server.py --open
# hoặc: python scripts/progress_server.py --port 8765
```

Mở `http://127.0.0.1:8765`:
- Bấm **Thêm experiment** để thêm run mới (form đầy đủ các cột, tự lưu JSON + render lại MD + HTML).
- Nút **Sửa / Xoá** trên từng dòng để chỉnh sửa hoặc xoá (có hộp xác nhận).
- Có tìm kiếm, lọc theo trạng thái, tải JSON; cột Ngày chạy tự gộp ô (`rowspan`) khi nhiều run cùng ngày.
- Mở file HTML trực tiếp (không qua server) vẫn xem được bảng nhưng ở chế độ tĩnh (không sửa).

Render lại thủ công sau khi sửa JSON:

```powershell
python scripts/render_experiment_progress.py
```
