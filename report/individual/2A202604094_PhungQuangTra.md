# Báo cáo cá nhân · Lab 17

## 1. Thông tin học viên

- Họ và tên: Phùng Quang Trà
- MSSV: 2A202604094
- Lớp: L3B
- Email: traquangphung@gmail.com
- Link repo bài nộp: https://github.com/phungtr/K5-L3L4-Track2-DAY17-PhungQuangTra-2A202604094-GPU-Platform
- Ngày học Day17 theo lịch lớp: 01/12/2026
- Môi trường S1: Google Colab, Tesla T4 (sm_75), driver 580.82.07, CUDA 13.0, PyTorch 2.14.1+cu130, 2 vCPU
- Môi trường S2: laptop Windows 11, AMD Ryzen 7 8745H (8 core thật / 16 luồng), Python 3.12.10
- Nguồn S1: số đo GPU thật của mình trên Colab, không dùng fixture.

## 2. Tóm tắt cách làm

Bài gồm ba phần. Phần nào cũng có bằng chứng là file JSON hoặc markdown trong repo, nên báo cáo này chủ yếu dẫn link tới các file đó.

- **S1 (GPU):** đo baseline và profile trên Colab T4, rồi thử sáu cấu hình tối ưu: số worker của DataLoader, pin memory, tiền xử lý trên GPU, tăng batch, AMP và channels_last. Mỗi cấu hình có một file `bench_<tag>.json`. Mình export cấu hình channels_last làm kết quả S1. Phần phân tích nằm trong STACK.md và OPTIMISE.md.
- **S2 (cụm worker):** chạy trên laptop. Mình viết dự đoán vào `predictions.yaml` và commit (`6616e2d`) trước khi chạy matrix (`a63d756`), để lịch sử commit chứng minh dự đoán có trước số đo. Sau đó đo spawn, ma trận executor, scaling theo số process và shard, rồi mô phỏng hai chính sách autoscale: theo CPU và theo hàng đợi. FINDINGS.md đặt dự đoán cạnh kết quả đo.
- **S3 (thiết kế):** bài toán phân loại kiện hàng bằng camera ở trung tâm phân loại: 20 trạm × 10 băng, tải đỉnh 1 000 rps, SLO 500 ms. Mình trả lời 8 câu trong DESIGN.md, ghi các thông số vào `design.yaml` và viết 3 manifest: ingest-preprocess, classifier và classifier-scaler.

## 3. Kết quả và bằng chứng

### S1 — GPU

- [STACK.md](../../submission/s1/STACK.md) · [OPTIMISE.md](../../submission/s1/OPTIMISE.md) · [s1.json](../../results/s1.json) · [env.json](../../results/env.json)
- Baseline: [bench_baseline.json](../../results/s1/bench_baseline.json), profile: [profile_baseline_summary.json](../../results/s1/profile_baseline_summary.json)
- Tag tối ưu: workers8, workers2_pin, gpu_preproc, batch, amp, channels_last (`results/s1/bench_<tag>.json`)
- Tag được export: **channels_last**

### S2 — Cụm worker

- [predictions.yaml](../../submission/s2/predictions.yaml) · [FINDINGS.md](../../submission/s2/FINDINGS.md) · [s2.json](../../results/s2.json)
- Dự đoán commit `6616e2d`, **trước** matrix commit `a63d756`.
- Bằng chứng:
  - spawn: [demo_spawn.py](../../lab/s2/demo_spawn.py) (commit `a0ac61e`; `python run.py s2 spawn` → ✓ demo_spawn ran cleanly; grader: "demo_spawn runs under spawn 3/3"). `run_processes` trong [executors.py](../../lab/s2/executors.py) cũng chạy dưới spawn: 3 ô processes trong matrix đều có số đo.
  - matrix: [matrix.json](../../results/s2/matrix.json)
  - scaling: [scale_w1_processes.json](../../results/s2/scale_w1_processes.json)
  - shard: [shard.json](../../results/s2/shard.json)
  - policy: [autoscale_cpu_sim.json](../../results/s2/autoscale_cpu_sim.json) · [autoscale_queue_sim.json](../../results/s2/autoscale_queue_sim.json)

### S3 — Thiết kế scale

- [DESIGN.md](../../submission/s3/DESIGN.md) · [design.yaml](../../submission/s3/design.yaml)
- Manifest: [classifier.yaml](../../submission/s3/manifests/classifier.yaml) · [classifier-scaler.yaml](../../submission/s3/manifests/classifier-scaler.yaml) · [ingest-preprocess.yaml](../../submission/s3/manifests/ingest-preprocess.yaml)
- Ứng dụng: phân loại kiện hàng bằng camera ở trung tâm phân loại (20 trạm × 10 băng, λ peak 1 000 rps, SLO 500 ms).
- Tám câu hỏi được trả lời ở DESIGN.md mục 1–8 (ứng dụng và tải, nút thắt, sizing, kiến trúc, GPU, manifest, khi nó hỏng, chi phí).
- Bonus: không làm.

### Mốc commit

| Commit | Nội dung |
|---|---|
| `b119181` | CP1 |
| `58dade4` | S1 các lượt đo GPU |
| `a0ac61e` | Code S2 |
| `060b318` | STACK + OPTIMISE |
| `6616e2d` | Dự đoán S2, commit trước matrix |
| `a63d756` | Matrix, scale, export |
| `8d224dd` | design.yaml + manifest |
| `21aaff5` | FINDINGS |
| `ae5bd36` | DESIGN |

## 4. Quyết định kỹ thuật

- **Đo trên GPU thật thay vì dùng fixture.** Mình chạy S1 trên T4 của Colab để số liệu phản ánh đúng phần cứng mình đang dùng. Môi trường được ghi trong `env.json`.
- **Thử số worker theo số vCPU.** Colab chỉ có 2 vCPU, nên mình đo cả workers8 lẫn workers2_pin (2 worker + pin memory) để xem khi số worker vượt số vCPU thì thêm worker có còn giúp gì không. Lý do thử gpu_preproc cũng vậy: chuyển tiền xử lý sang GPU để giảm tải cho 2 vCPU.
- **Export channels_last.** Đây là cấu hình cuối cùng: nó gộp các bước trước, trừ worker (code cuối đặt `NUM_WORKERS = 0`), và thêm channels_last. So với baseline, throughput infer tăng từ 1 883 lên 26 145 img/s (×13,9), còn train tăng từ 765 lên 3 964 img/s (×5,2). Số liệu từng bước có trong OPTIMISE.md.
- **Commit dự đoán trước khi đo.** Dự đoán S2 nằm ở commit `6616e2d`, trước commit matrix `a63d756`. Lịch sử git cho thấy dự đoán không được chỉnh lại theo kết quả.
- **So sánh autoscale theo CPU với theo hàng đợi.** Mình viết thêm `policy_queue` vì với tải inference, mức dùng CPU không phản ánh trực tiếp lượng request đang chờ, còn độ dài hàng đợi thì có. Kết quả mô phỏng cho thấy policy theo CPU không scale lần nào (0 lần đổi quy mô), nên task dồn lại: p95 thời gian chờ là 190 s, tổng thời gian trễ của các task là 208 047 task-giây, cost 41 885,4. Policy theo hàng đợi đổi quy mô 8 lần và không có task nào trễ (p95 = 0). Đổi lại, nó tốn 530 worker-giây, gần gấp đôi 276 của policy CPU, nhưng cost chỉ còn 530.
- **S3: tách tiền xử lý khỏi bước phân loại.** `ingest-preprocess` chạy riêng khỏi `classifier`, và `classifier` có bộ scale riêng (`classifier-scaler`). Nhờ vậy phần chạy CPU và phần chạy GPU scale độc lập với nhau. Số replica của mỗi tầng tính bằng ⌈λ / (X·ρ)⌉: ingest 3, classifier 1 + 1 dự phòng, router 3. Định luật Little (L = λ·W) cho số request đang xử lý trong hệ thống là L = 8 + 20 + 15 = 43. Từ đó W = L / λ = 43 / 1000 s = 43 ms, còn rất xa SLO 500 ms (ở mức SLO, L sẽ là 1000 × 0,5 = 500). KEDA scale classifier khi hàng đợi vượt 650 (6 500 rps × 0,1 s).
- **S3: chọn T4 tập trung trên cloud thay vì Jetson ở biên.** Mình chọn T4 vì vận hành và scale dễ hơn. Một T4 xử lý được khoảng 6 500 rps, nên ở peak GPU chỉ dùng khoảng 15%. Mình vẫn để thêm một replica dự phòng, vì một lần khởi động nguội mất khoảng 60 s, và trong lúc đó sẽ có 1 000 × 60 = 60 000 request dồn vào. Hai T4 tốn khoảng $16,8/ngày, tương đương khoảng $0,00019 cho 1 000 request (DESIGN mục 5 và 8).

## 5. Khó khăn và cách xử lý

- **Multiprocessing trên Windows.** Windows không có `fork`, nên process con được tạo bằng `spawn`. Code phải có guard `if __name__ == "__main__":`, và hàm chạy trong worker phải pickle được. Vì vậy mình phải sửa `demo_spawn.py` và `executors.py` thì phần đo S2 mới chạy được.
- **CPU yếu trên Colab.** Với 2 vCPU, nút thắt dễ nằm ở khâu nạp và tiền xử lý dữ liệu chứ không ở GPU. Mình dựa vào profile baseline để xác định chỗ chậm trước khi chọn cách tối ưu, thay vì thử bừa.
- **Dự đoán S2 tự mâu thuẫn.** Bản dự đoán đầu có vài chỗ không khớp nhau. Claude chỉ ra các chỗ đó, mình tự chọn lại số rồi mới commit.
- **Bản nháp STACK và OPTIMISE chưa đạt.** Sau khi review, hai file được viết lại theo góp ý cho rõ hơn và bám sát số đo hơn.

## 6. Tự đánh giá

- **Làm được:** hoàn thành đủ S1–S3. S1 dùng số đo GPU thật. S2 có dự đoán được commit trước khi đo, nên phần so sánh dự đoán với kết quả là thật. S3 có design.yaml và manifest đi kèm phần trả lời 8 câu.
- **Chưa tốt:** mình dựa vào AI khá nhiều, cho cả code S2. Phần bonus mình chưa làm.
- **Bài học:** với W1 (Python thuần, nặng CPU), dùng thread gần như không nhanh hơn chạy tuần tự, vì GIL chỉ cho một thread chạy bytecode Python tại một thời điểm, nên tác vụ loại này phải chạy bằng process. Kết luận này không áp dụng cho mọi tải: với W2 thread đạt 5,13× và với W3 đạt 7,82× (xem FINDINGS). Hiệu quả của thread phụ thuộc vào việc tác vụ có giữ GIL hay không. Còn process cũng không cho speed-up tuyến tính: với W1, 8 process chỉ nhanh hơn chạy tuần tự 2,76× (2,57 s → 0,93 s), kém xa 8×, vì chi phí spawn process trên Windows chiếm phần lớn khi tác vụ nhỏ.

**Sử dụng công cụ AI**

- **Claude Code (trong VS Code):**
  - kiểm tra tiến độ;
  - commit kết quả S1 (code S1 và số đo GPU do mình tự chạy trên Colab);
  - viết code S2: sửa `demo_spawn.py`, `executors.py`, `shard.py`, viết `policy_queue`;
  - chạy các lệnh đo S2 (spawn, shard, autoscale, matrix, scale, export);
  - viết `design.yaml` và 3 manifest theo giả định mình chọn;
  - dựng khung bảng số liệu cho FINDINGS;
  - kiểm tra STACK, OPTIMISE, FINDINGS, DESIGN và chỉ ra lỗi.

- **Mình tự làm:**
  - đo S1 trên Colab;
  - viết dự đoán S2 (Claude chỉ ra mâu thuẫn, mình chọn số);
  - bản nháp đầu của STACK và OPTIMISE;
  - chọn ứng dụng S3 và các giả định;
  - phần tự kiểm chứng (chi tiết ngay dưới đây).
  - Viết STACK, OPTIMISE, FINDINGS, DESIGN(8 câu)
  
**Tự kiểm chứng**

- **W1, đo lại bằng thời gian thật** (`time_one`): số đã nộp trong matrix.json là tuần tự 2,57 s, 8 process 0,93 s, speed-up 2,76×. Mình đo lại được tuần tự 2,24 s, 8 process 0,85 s, speed-up 2,63×. Số đo lại lệch vài phần trăm vì máy còn chạy việc khác và xung nhịp CPU thay đổi, nhưng vẫn nằm quanh 2,5–3×. Kết luận "chi phí spawn làm speed-up kém xa 8×" vẫn đúng.
- **Mô phỏng autoscale** (`replay`, tất định): chạy lại cho kết quả khớp tuyệt đối với số đã nộp:
  - cpu: p95 190, 276 worker-giây, 208 047 task-giây trễ, cost 41 885,4, 0 lần đổi quy mô;
  - queue: p95 0, 530 worker-giây, 0 task-giây trễ, cost 530,0, 8 lần đổi quy mô.
- **Shard** (`distdata.run(4)`, tất định): mỗi worker nhận lần lượt 1525, 1447, 1481 và 1547 kiện; không có kiện trùng, không thiếu kiện; imbalance 1,031.
- **Sizing trong DESIGN:** mình tự bấm máy tính lại từ các số trong `design.yaml`:

| Đại lượng | Phép tính | Kết quả |
|---|---|---|
| X ingest | 200 × 2,45 | 490 |
| replicas ingest | ⌈1000 / (490 × 0,7)⌉ | 3 |
| X classifier | 26 145 × 0,25 ≈ 6 536, làm tròn xuống | 6 500 |
| replicas classifier | ⌈1000 / (6500 × 0,6)⌉ | 1 (+1 dự phòng) |
| Headroom GPU | 1000 × 60 (λ × T_cold) | 60 000 request |
| replicas router | ⌈1000 / (800 × 0,6)⌉ | 3 |
| Tổng L / ngưỡng SLO | 8 + 20 + 15 so với 1000 × 0,5 | 43 / 500 |
| W (Little) | L / λ = 43 / 1000 s | 43 ms (SLO 500 ms) |
| Ngưỡng hàng đợi KEDA | 6500 × 0,1 | 650 |
| Mức dùng GPU ở peak | 1000 / 6500 | ~15% |
| $/1k request | 16,8 / 86 400 | $0,00019 |

Sau đó chạy `python run.py s3 check`: checker tự tính lại replica và L cho cả 3 tầng và cho kết quả 22/22.

## 7. Tài liệu tham khảo

- Giá GPU Google Cloud (giá T4 cho DESIGN mục 8): https://cloud.google.com/products/compute/gpus-pricing
- Thông số NVIDIA T4 (130 INT8 TOPS, 320 GB/s): https://www.nvidia.com/en-gb/data-center/tesla-t4/
- Giá Jetson Orin Nano Super ($249): https://blogs.nvidia.com/blog/jetson-generative-ai-supercomputer
- Jetson Orin Nano Super, chế độ 25 W, 102 GB/s: https://jetsonhacks.com/2024/12/17/jetson-orin-nano-super-developer-kit/
- Jetson Orin Nano Super 67 TOPS: https://www.tomshardware.com/tech-industry/artificial-intelligence/nvidia-launches-new-usd249-ai-development-board-that-does-67-tops
