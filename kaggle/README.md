# Chạy baseline Text-to-SQL trên Kaggle GPU T4 x2

Hướng dẫn chạy 2 baseline **B0 (direct)** và **B1 (CoT)** trên `spider_test` (2,147 câu) bằng notebook [`run_all.ipynb`](run_all.ipynb). Notebook tự cài dependencies, setup code + data + model, chạy smoke 5 câu trước, rồi chạy full và zip output để tải về.

- Mặc định trên Kaggle: 2 GPU T4 16GB → B0 chạy `cuda:0`, B1 chạy `cuda:1` **song song**; nếu chỉ có 1 GPU thì chạy tuần tự trên `cuda:0`.
- Model `Qwen/Qwen2.5-Coder-3B-Instruct` (~6.2GB) được load local bằng `float16` (fp16), batch mặc định 4 cho mỗi baseline.
- Không cần cài lại `torch`: notebook giữ bản CUDA có sẵn của Kaggle, chỉ cài thêm `requirements-kaggle.txt` (`transformers`, `accelerate`, `pyyaml`, `jinja2`).

## 1. Chuẩn bị 2 Kaggle Dataset

Có thể upload thủ công qua web Kaggle (Datasets → New Dataset → Upload folder), hoặc dùng helper local (chỉ stage, không tự upload nếu không có `--upload`):

```bash
# Stage cả 2 dataset vào dist/kaggle_datasets/ (hardlink nếu cùng ổ đĩa, fallback copy)
python scripts/prepare_kaggle_datasets.py

# Hoặc chỉ stage assets / data-only (không kèm model, ~520MB, upload nhanh hơn)
python scripts/prepare_kaggle_datasets.py --assets --data-only
python scripts/prepare_kaggle_datasets.py --assets
python scripts/prepare_kaggle_datasets.py --code --force
```

Sau khi stage:

- `dist/kaggle_datasets/text2sql-assets/` (có `MANIFEST.sha256`, `dataset-metadata.json` nếu biết username Kaggle)
- `dist/kaggle_datasets/text2sql-code/`

Upload bằng web UI, hoặc bằng Kaggle CLI nếu đã có `~/.kaggle/kaggle.json` (hoặc `KAGGLE_USERNAME` + `KAGGLE_KEY`):

```bash
kaggle datasets create -p dist/kaggle_datasets/text2sql-assets
kaggle datasets create -p dist/kaggle_datasets/text2sql-code
# Các lần cập nhật sau:
kaggle datasets version -p dist/kaggle_datasets/text2sql-assets -m "Update assets"
kaggle datasets version -p dist/kaggle_datasets/text2sql-code -m "Update code"
```

Hoặc dùng `python scripts/prepare_kaggle_datasets.py --username <ten> --upload` (nếu thiếu `kaggle` CLI / credentials script sẽ báo lỗi và in hướng dẫn upload thủ công).

### Cấu trúc thư mục bắt buộc

**Dataset `text2sql-assets`** (sau khi mount tại `/kaggle/input/text2sql-assets`):

```text
text2sql-assets/
├── data/                                             # 10 file Spider 1.0
│   ├── dev.json
│   ├── dev_gold.sql
│   ├── test.json
│   ├── test_tables.json
│   ├── train_spider.json
│   ├── train_others.json
│   ├── train_gold.sql
│   ├── test_gold.sql
│   ├── tables.json
│   └── README.txt
├── database/
│   └── spider/
│       └── <db_id>/
│           └── <db_id>.sqlite                        # đủ 206 database, file không rỗng
└── model/
    └── qwen2.5-coder-3b-instruct/                    # model local load trực tiếp (absolute dir)
        ├── config.json
        ├── generation_config.json
        ├── model.safetensors.index.json
        ├── *.safetensors                             # các shard weights
        └── tokenizer.json, tokenizer_config.json, vocab.json, merges.txt, ...
```

- Tổng dữ liệu Spider ~469MB (zip gốc 205.8MB); model ~6.2GB.
- Nếu stage `--data-only` (không có `model/`), đặt `MODEL_SOURCE` trong CONFIG cell thành HF repo id (vd `"Qwen/Qwen2.5-Coder-3B-Instruct"`) và bật Internet để tải model lần đầu.
- `MANIFEST.sha256` và `dataset-metadata.json` (nếu có) nằm ở root dataset, không ảnh hưởng runtime.

**Dataset `text2sql-code`** (sau khi mount tại `/kaggle/input/text2sql-code`): snapshot repo, là root chứa:

```text
text2sql-code/
├── experiments/          # cli.py, config.py, runner.py, configs/, tests/, README.md, ...
├── scripts/              # download_spider.py, prepare_kaggle_datasets.py, analyze_spider.py
├── kaggle/               # run_baselines.py, run_all.ipynb, README.md
├── docs/ (optional)
├── requirements.txt
├── requirements-kaggle.txt
├── README.md
└── .gitignore
```

Không đưa vào `text2sql-code`: `.git`, `.venv`, `venv`, `data`, `database`, `model`, `dist`, `experiments/outputs`, `artifacts`, `__pycache__`, `*.pyc`, `.pytest_cache`, `.env`, file notebook output lớn.

### Không dùng Kaggle Dataset?

CONFIG cell cũng hỗ trợ:

- `CODE_SOURCE` không tồn tại → notebook tự `git clone --depth 1 https://github.com/NgokNgo/text2sql.git` vào `WORK_DIR` (cần Internet).
- `DATA_SOURCE` là URL Google Drive / URL zip trực tiếp → notebook gọi `scripts/download_spider.py` để tải, kiểm tra size/sha256 và giải nén đúng 10 file data + 206 SQLite. Có thể chuẩn bị trước local bằng:

```bash
python scripts/download_spider.py --root .
python scripts/download_spider.py --root . --url https://drive.google.com/file/d/<FILE_ID>/view
python scripts/download_spider.py --root . --archive dist/spider_data.zip --force
```

## 2. Tạo notebook và chạy trên Kaggle

1. Vào Kaggle → **Create → New Notebook** → **File → Import Notebook** → chọn `kaggle/run_all.ipynb` (hoặc upload file).
2. Panel **Settings** bên phải:
   - **Accelerator**: `GPU T4 x2`
   - **Internet**: `On` (cần cho `pip install`; cần thêm nếu dùng HF model fallback)
   - **Persistence**: `Files only`
3. **Add Input → Datasets**: gắn `text2sql-assets` và `text2sql-code` vừa tạo. Kaggle mount tại `/kaggle/input/text2sql-assets` và `/kaggle/input/text2sql-code` (tên dataset khác thì sửa trong CONFIG cell).
4. Mở **Cell CONFIG** (cell code thứ 2) và kiểm tra/sửa:

```python
REPO_URL = "https://github.com/NgokNgo/text2sql.git"
CODE_SOURCE = "/kaggle/input/text2sql-code"
DATA_SOURCE = "/kaggle/input/text2sql-assets"
MODEL_SOURCE = "/kaggle/input/text2sql-assets/model/qwen2.5-coder-3b-instruct"
WORK_DIR = "/kaggle/working/text2sql"
OUTPUT_ROOT = "/kaggle/working/experiments_outputs"
RUN_TAG = "t4"
SMOKE_TAG = "t4_smoke"
SMOKE_LIMIT = 5
BATCH_B0 = 4
BATCH_B1 = 4
ZIP_PATH = "/kaggle/working/text2sql_t4_outputs.zip"
```

5. Chạy **Run All** (hoặc **Save & Run All (Commit)** để chạy nền, tắt máy vẫn được). Các cell lần lượt:
   - **CONFIG**: toàn bộ đường dẫn/tham số ở một chỗ.
   - **Setup**: copy code vào `/kaggle/working/text2sql`, symlink (hoặc copy dự phòng) `data/` + `database/spider/` từ assets, kiểm tra 206 DB, resolve model local (kiểm tra `config.json` + `*.safetensors`) hoặc HF repo id.
   - **Deps + GPU check**: `pip install -q -r requirements-kaggle.txt`, in version `torch`/`transformers`/`accelerate` và danh sách GPU; báo lỗi rõ nếu CUDA không có.
   - **Smoke (5 câu)**: chạy cả B0 + B1 với `--limit 5`, `--force`, zip `/kaggle/working/text2sql_smoke_outputs.zip`; nếu lỗi sẽ dừng notebook ngay trước khi chạy full.
   - **Full**: chạy B0 + B1 trên 2,147 câu `spider_test`, zip `/kaggle/working/text2sql_t4_outputs.zip`.
   - **Kết quả**: in danh sách file output, kích thước zip và hướng dẫn tải.

## 3. Output, tải kết quả và resume

Output mỗi run nằm dưới `OUTPUT_ROOT`:

```text
/kaggle/working/experiments_outputs/
├── b0_direct/qwen2.5-coder-3b/spider_test/t4/
│   ├── predictions.jsonl
│   ├── summary.json
│   ├── run.log
│   ├── run_meta.json
│   └── resolved_config.yaml
├── b1_cot/qwen2.5-coder-3b/spider_test/t4/
│   └── ... (cùng cấu trúc)
└── b0_direct/.../t4_smoke/, b1_cot/.../t4_smoke/   # từ smoke run
```

- File zip full: `/kaggle/working/text2sql_t4_outputs.zip` (chỉ gồm artifact `predictions.jsonl`, `summary.json`, `run.log`, `run_meta.json`, `resolved_config.yaml`); smoke zip: `/kaggle/working/text2sql_smoke_outputs.zip`.
- Tải về: panel phải Kaggle → **Output / Files** → `/kaggle/working/` → tải file zip (hoặc **Save Version → Download output**).
- **Resume**: nếu notebook bị timeout/restart giữa chừng, chạy lại cell **Full** (không có `--force`): runner đọc `predictions.jsonl` cũ và chỉ chạy tiếp các câu còn thiếu. Nếu đổi config/model/dataset trên cùng `run_tag`, runner sẽ báo cần `RUN_TAG` mới hoặc thêm `--force` (hoặc chạy tay `python kaggle/run_baselines.py ... --force`).
- Smoke luôn dùng `--force` và tag riêng `t4_smoke` nên không ảnh hưởng full run.

## 4. Chạy tay (không cần notebook)

```bash
cd /kaggle/working/text2sql
python -m pip install -q -r requirements-kaggle.txt

# Smoke 5 câu
python kaggle/run_baselines.py \
  --work-dir /kaggle/working/text2sql \
  --output-root /kaggle/working/experiments_outputs \
  --run-tag t4_smoke \
  --model-source /kaggle/input/text2sql-assets/model/qwen2.5-coder-3b-instruct \
  --limit 5 --batch-b0 4 --batch-b1 4 --force \
  --zip-path /kaggle/working/text2sql_smoke_outputs.zip

# Full
python kaggle/run_baselines.py \
  --work-dir /kaggle/working/text2sql \
  --output-root /kaggle/working/experiments_outputs \
  --run-tag t4 \
  --model-source /kaggle/input/text2sql-assets/model/qwen2.5-coder-3b-instruct \
  --batch-b0 4 --batch-b1 4 \
  --zip-path /kaggle/working/text2sql_t4_outputs.zip
```

Helper tự phat hiện số GPU (torch, fallback `nvidia-smi`), stream log con với prefix `[B0]`/`[B1]`, in summary (`completed`, `errors`, `parse_ok%`, `truncated%`, latency mean, output tokens mean), rồi zip output. Nếu gặp OOM, giảm `BATCH_B0`/`BATCH_B1` (vd 2 hoặc 1) trong CONFIG cell.

### Chạy thí nghiệm tiếp theo: B2 oracle và B3 schema linking

Sau khi setup Kaggle giống notebook cũ:

```bash
cd /kaggle/working/text2sql

# B2 – gold oracle ceiling (chỉ bảng/cột từ gold SQL, dùng để đo trần)
python -m experiments.cli run --config exp_b2_gold_oracle \
  --dataset spider_test --run-tag t4 \
  --device cuda:0 --dtype float16 \
  --output-root /kaggle/working/experiments_outputs \
  --set runtime.batch_size=4 \
  --set model.path=/kaggle/input/text2sql-assets/model/qwen2.5-coder-3b-instruct

# B3 – lexical schema linking / RAG-lite
python -m experiments.cli run --config exp_b3_schema_linked \
  --dataset spider_test --run-tag t4 \
  --device cuda:0 --dtype float16 \
  --output-root /kaggle/working/experiments_outputs \
  --set runtime.batch_size=4 \
  --set model.path=/kaggle/input/text2sql-assets/model/qwen2.5-coder-3b-instruct
```

Output:
- `/kaggle/working/experiments_outputs/b2_gold_oracle/qwen2.5-coder-3b/spider_test/t4/`
- `/kaggle/working/experiments_outputs/b3_schema_linked/qwen2.5-coder-3b/spider_test/t4/`

Sau khi chạy tải `predictions.jsonl` về chấm bằng `evaluation/evaluate_spider.py` (auto-discovery nhận các thư mục tag `t4`).

### Chạy 1 lượt các oracle + linking: notebook `run_oracles.ipynb`

Notebook [`run_oracles.ipynb`](run_oracles.ipynb) chạy **suite `suite_oracles`** (B2 gold schema + B4 gold schema+value + B5 gold value full + B3 lexical linking) trong 1 lần trên `spider_test`, qua `python -m experiments.cli run-suite`. Cách setup Kaggle giống hệt `run_all.ipynb` (gắn `text2sql-assets` + `text2sql-code`, Accelerator T4 x2, Internet On), chỉ khác CONFIG cell có thêm `SUITE = "suite_oracles"`.

Các experiment oracle mới (B4/B5) dùng `value_linking.mode: gold` — cần `sqlglot` (đã có trong `requirements-kaggle.txt`) để trích literal value từ gold SQL (`experiments/schema_linking.py: extract_gold_values`).
