# Benchmark inference local – Qwen2.5-Coder-3B-Instruct

- **Ngày chạy:** 2026-12-24/25
- **Máy:** ASUS Zenbook 14 UX3405CA
  - CPU: Intel Core Ultra 7 255H (16 nhân)
  - RAM: 32GB LPDDR5X
  - GPU: Intel Arc 140T (16GB shared), không có NVIDIA/CUDA
  - NPU: Intel AI Boost (không dùng trong benchmark này)
- **Môi trường:** Python 3.13, `.venv`, `torch 2.16.0+cpu`, `transformers`, chạy **CPU thuần**, `dtype=bfloat16`, greedy (`do_sample=false`), `batch_size=1`.
- **Model:** `Qwen/Qwen2.5-Coder-3B-Instruct` (base, không adapter), tải về `model/qwen2.5-coder-3b-instruct` (~6.2GB).
- **Dataset:** 30 câu sample từ `spider_test` (`experiments/configs/datasets/spider_test_sample30.yaml`, shuffle seed 42, 30 câu thuộc 20 DB khác nhau). Không dùng dev vì chỉ đánh giá zero-shot trên test.
- **Prompt:** tiếng Anh ngắn gọn, full schema DB + câu hỏi (`experiments/configs/prompts/{direct_sql,cot_sql}.yaml`).
- **Cấu hình length:** B0 `max_new_tokens=192`, B1 `max_new_tokens=512` (sau khi đo 30 sample; B1 thực tế max 345 token).
- **Output:** `experiments/outputs/{b0_direct,b1_cot}/qwen2.5-coder-3b/spider_test_sample30/sample30/` (gồm `predictions.jsonl`, `summary.json`, `run.log`, `resolved_config.yaml`, `run_meta.json`).

## Kết quả 30 sample

| Chỉ số | B0 direct | B1 reasoning (CoT) |
|---|---:|---:|
| Số câu | 30 | 30 |
| Lỗi | 0 | 0 |
| `parse_ok` | 30/30 (100%) | 30/30 (100%) |
| Bị cắt (`finish_reason=length`) | 0 (0%) | 0 (0%) |
| Wall time cả run (gồm load model) | 422.06s (7m02s) | 1272.89s (21m13s) |
| Tổng thời gian generate | 413.7s | 1268.1s |
| Latency / câu: mean | 13.79s | 42.27s |
| Latency / câu: median | 14.24s | 43.10s |
| Latency / câu: p90 | 21.38s | 65.55s |
| Latency / câu: p95 | 27.78s | 67.52s |
| Latency / câu: max | 32.89s | 69.17s |
| Prompt tokens: mean / p95 / max | 341.6 / 756.3 / 913 | 364.6 / 778.9 / 936 |
| Output tokens: mean / p95 / max | 37.4 / 76.5 / 145 | 194.1 / 322.3 / 345 |
| Throughput output (gồm prefill) | ~2.71 tok/s | ~4.59 tok/s |
| Peak RSS | 6.33 GB | 6.32 GB |

- Load model từ local mất ~3–7s; toàn bộ wall time chủ yếu là sinh token.
- `bfloat16` tốt hơn `float32` trên CPU này: thử 1 sample B0 cùng câu, fp32 mất 28.9s và peak RSS 13.81GB, trong khi bf16 mất 24.6s và peak RSS 6.21GB → giữ mặc định bf16.
- `max_new_tokens` sau benchmark: B0 192 (đủ cho max output 145), B1 512 (đủ cho max output 345).

## Ước lượng thời gian chạy full `spider_test` (2,147 câu)

Tính theo latency trung bình đo được trên 30 sample (chưa tính load model, overhead không đáng kể):

| Experiment | Latency TB | Ước lượng full test (2,147 câu) |
|---|---:|---:|
| B0 direct | 13.79s | ~29,600s ≈ **8.2 giờ** |
| B1 reasoning | 42.27s | ~90,750s ≈ **25.2 giờ** (~1.05 ngày) |
| Cả hai tuần tự | | ~**33.4 giờ** (~1.4 ngày) |

- Nếu chạy liên tục trên laptop cần lưu ý throttle nhiệt/nguồn điện; thời gian thực tế có thể dài hơn.
- Đây là ước lượng theo CPU; chưa tính khả năng tăng tốc nếu dùng iGPU Arc 140T qua OpenVINO/llama.cpp (chưa tích hợp trong framework hiện tại).

## Kết luận khả thi

- **Chạy local trên máy hiện tại: khả thi về RAM và chức năng** (peak ~6.3GB / 32GB, 0 lỗi, parse 100% trên 30 sample), phù hợp để smoke test, căn chỉnh prompt/length, kiểm tra 20–100 sample.
- **Không thuận tiện cho full test lặp lại nhiều lần**: B0 ~8 giờ, B1 ~25 giờ cho một lượt 2,147 câu ⇒ nên đưa lên server GPU NVIDIA (16GB+ VRAM) cho các run full/AFK. Code đã hỗ trợ đổi `device`, `dtype`, `model.path`, `dataset` bằng config/CLI và `run-suite` để chạy nền một lệnh.
- File output đã lưu đủ để chạy lại metric offline (`predictions.jsonl` có `id`, `db_id`, `question`, `gold_sql`, `raw_output`, `pred_sql`, `parse_ok`, token counts, latency).
- Benchmark này **chưa tính accuracy** (EM/EX); chỉ đo parse rate, thời gian, bộ nhớ và độ ổn định.
