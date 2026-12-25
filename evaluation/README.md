# Evaluation & postprocessing (Spider 1.0 test)

Các script trong thư mục này chạy **offline** trên file `predictions.jsonl` đã lưu, không cần model/GPU.

## 1. Chấm metric

```bash
# auto-discover experiments/outputs/*/*/spider_test/t4/predictions.jsonl
python evaluation/evaluate_spider.py

# hoặc chỉ định thủ công (NAME=PATH)
python evaluation/evaluate_spider.py \
  --prediction b0_direct=path/to/predictions.jsonl \
  --prediction b1_cot=path/to/predictions.jsonl \
  --out-json evaluation/spider_test_metrics.json \
  --out-md evaluation/spider_test_metrics.md
```

Định nghĩa metric:
- **EM (reference):** normalized SQL string exact match (lowercase, gộp whitespace, bỏ `;` cuối).
- **SQL validity:** SQL dự đoán thực thi được trên SQLite read-only (`mode=ro`, `PRAGMA query_only`, authorizer chỉ cho SELECT/READ/FUNCTION, timeout 10s).
- **Execution Accuracy (EX):** so kết quả thực thi với gold SQL:
  - Nếu gold có `ORDER BY` top-level → phải khớp cả thứ tự dòng.
  - Ngược lại → so multiset các dòng (không phân biệt thứ tự), duplicate được tính.
  - Float làm tròn 6 chữ số; số cột và giá trị phải khớp.
- Chi tiết từng câu được ghi cạnh predictions: `evaluation_details_<experiment>.jsonl`.

Kết quả hiện tại:
- `evaluation/spider_test_metrics.json` / `.md`: B0 direct vs B1 CoT.
  - B0: EM 18.40% | EX 67.16% | validity 92.27%
  - B1: EM 16.02% | EX 61.99% | validity 89.19%

## 2. Postprocessing SQL bằng schema

```bash
python evaluation/postprocess_predictions.py \
  --predictions experiments/outputs/b0_direct/qwen2.5-coder-3b/spider_test/t4/predictions.jsonl \
  --output experiments/outputs/b0_direct/qwen2.5-coder-3b/spider_test/t4_postproc/predictions.jsonl \
  --tables data/test_tables.json \
  --db-root database/spider
```

Postprocessor chạy local, không inference:
- SQL đã thực thi được → giữ nguyên.
- `no such column` → thử sửa qualifier/alias theo schema (chỉ nhận nếu SQL mới thực thi được); thử fuzzy map tên cột khi duy nhất/đủ chắc.
- `no such table` → map theo singular/plural/case/edit-distance nếu duy nhất.
- Không sửa được → giữ nguyên SQL gốc. Report: `postprocess_report.json` cạnh output.

Kết quả postprocessing:

| Experiment | Validity trước | Validity sau | EX trước | EX sau | ΔEX | Repair thành công |
|---|---:|---:|---:|---:|---:|---:|
| B0 direct | 92.27% (1981) | **96.88% (2080)** | 67.16% (1442) | **68.23% (1465)** | +1.07 pp | 99 câu |
| B1 CoT | 89.19% (1915) | **94.92% (2038)** | 61.99% (1331) | **63.44% (1362)** | +1.45 pp | 123 câu |

Không câu nào bị giảm EX sau postprocessing (`only_first = 0` ở cả hai); EM giữ nguyên vì chỉ sửa các SQL lỗi thực thi (không đụng SQL đã chạy được).
Chi tiết metric:
- `evaluation/postprocess_b0_metrics.json` / `.md`
- `evaluation/postprocess_b1_metrics.json` / `.md`
