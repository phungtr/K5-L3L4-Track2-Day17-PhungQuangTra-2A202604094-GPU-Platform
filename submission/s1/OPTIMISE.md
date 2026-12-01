# OPTIMISE.md

Môi trường: Colab, Tesla T4, `cpu_count: 2` (theo `env.json`).
Mỗi tag được so với **tag liền trước**. Số liệu lấy từ các file `bench_*.json`.

| tag | đổi gì | train img/s | infer img/s | p95 ms | cold s |
|---|---|---:|---:|---:|---:|
| baseline | — | 765 | 1 883 | 3.7 | 0.19 |
| workers8 | NUM_WORKERS 0→8 | 798 | 1 508 | 9.5 | 0.44 |
| workers2_pin | 2 worker + pin_memory | 964 | 1 939 | 10.1 | 0.26 |
| gpu_preproc | tiền xử lý lên GPU | 1 250 | 4 097 | 4.1 | 0.17 |
| batch | batch train 16→64, infer 16→256 | 2 368 | 9 008 | 26.9 | 0.19 |
| amp | fp16 autocast | 3 525 | 21 195 | 10.7 | 0.21 |
| channels_last | layout NHWC | 3 964 | 26 145 | 8.2 | 0.21 |

Tổng cộng baseline → channels_last: train ×5.2 (765 → 3 964), infer ×13.9 (1 883 → 26 145), p95 3.7 → 8.2 ms, cold start 0.19 → 0.21 s.

---

## baseline

**Nút thắt thấy được:** profile cho thấy mỗi bước gồm 5.7 ms chờ dữ liệu và 16.7 ms tính toán, tổng khoảng 22.4 ms. Chờ dữ liệu chiếm khoảng **25%**, tính toán khoảng **75%**.

**Đổi gì:** chưa đổi gì, đây là mốc so sánh.

**Số:** train 765 img/s, infer 1 883 img/s, p95 3.7 ms, cold start 0.19 s.

**Vì sao làm theo thứ tự này:** tính toán chiếm phần lớn, nhưng 25% chờ dữ liệu không nhỏ. Với `NUM_WORKERS = 0`, việc nạp và tiền xử lý chạy tuần tự trong process chính, nên GPU phải đứng chờ. Mình xử lý phần dữ liệu trước (workers, rồi đưa tiền xử lý lên GPU) vì đổi nhanh và rẻ, sau đó mới tăng tốc phần tính toán (batch, amp, channels_last).

## workers8

**Nút thắt thấy được:** 5.7 ms/bước chờ dữ liệu ở baseline, do nạp dữ liệu chạy đồng bộ trong process chính.

**Đổi gì:** `NUM_WORKERS` 0 → 8.

**Số (so với baseline):**
- train 765 → 798 img/s (+4%)
- infer 1 883 → 1 508 img/s (−20%)
- p95 3.7 → 9.5 ms
- cold start 0.19 → 0.44 s

**Vì sao:** worker của DataLoader là **process**, không phải luồng. Colab chỉ có `cpu_count: 2` (`env.json`), nên 8 process tranh nhau 2 core với process chính. Mỗi lần tạo iterator phải khởi động 8 process (cold start tăng hơn gấp đôi), và mỗi batch phải chuyển từ worker sang process chính qua shared memory (p95 tăng). Train chỉ nhích nhẹ, còn infer chậm hẳn vì chi phí khởi động và chuyển dữ liệu lớn hơn phần tiết kiệm được. Thêm worker không giúp gì khi số core không đủ.

## workers2_pin

**Nút thắt thấy được:** workers8 quá tải 2 core CPU, chi phí khởi động worker cao.

**Đổi gì:** giảm xuống 2 worker (bằng số core) và bật `pin_memory=True` để copy host → GPU nhanh hơn.

**Số (so với workers8):**
- train 798 → 964 img/s (+21%)
- infer 1 508 → 1 939 img/s (+29%)
- p95 9.5 → 10.1 ms
- cold start 0.44 → 0.26 s

**So với baseline** thì kết quả không tốt: train +26% (765 → 964), nhưng infer chỉ +3% (1 883 → 1 939), p95 tệ đi nhiều (3.7 → 10.1 ms), cold start tăng (0.19 → 0.26 s).

**Vì sao, và vì sao code cuối không giữ thay đổi này:** 2 worker hợp với số core nên đỡ hơn 8 worker, nhưng vẫn mất chi phí khởi động process và chuyển batch qua process. Lợi ích chủ yếu rơi vào train, còn infer gần như không đổi mà latency đuôi và cold start lại tệ hơn. Sau khi chuyển tiền xử lý lên GPU (tag kế tiếp), phần việc CPU trong DataLoader còn rất ít, worker không còn gì để chồng lấp. Vì vậy code cuối quay về `NUM_WORKERS = 0`.

## gpu_preproc

**Nút thắt thấy được:** tiền xử lý ảnh vẫn chạy trên CPU 2 core, trong khi GPU còn rảnh.

**Đổi gì:** chuyển tiền xử lý (resize/normalize…) lên GPU.

**Số (so với workers2_pin):**
- train 964 → 1 250 img/s (+30%)
- infer 1 939 → 4 097 img/s (×2.1)
- p95 10.1 → 4.1 ms
- cold start 0.26 → 0.17 s
- agreement **0.9935**: thấp nhất trong các tag

**Vì sao:** GPU xử lý cả batch song song, CPU chỉ còn đọc dữ liệu thô nên phần chờ dữ liệu giảm mạnh. Không còn worker nên p95 và cold start về lại mức baseline. Agreement giảm có thể vì phép nội suy/resize trên GPU (torch) cho kết quả số hơi khác bản CPU dùng làm tham chiếu. Agreement vẫn trên ngưỡng 98%, nhưng đây là tag làm lệch đầu ra nhiều nhất.

## batch

**Nút thắt thấy được:** sau gpu_preproc, phần lớn thời gian là tính toán. Với batch 16, mỗi kernel quá nhỏ để lấp đầy GPU, nên chi phí launch kernel và overhead Python chiếm tỉ lệ lớn.

**Đổi gì:** batch train 16 → 64, batch infer 16 → 256.

**Số (so với gpu_preproc):**
- train 1 250 → 2 368 img/s (×1.9)
- infer 4 097 → 9 008 img/s (×2.2)
- p95 4.1 → **26.9 ms**
- cold start 0.17 → 0.19 s

**Vì sao:** batch lớn giúp GPU chạy kernel lớn hơn và ít lần gọi hơn, nên throughput tăng gần gấp đôi. Đổi lại, mỗi request infer giờ phải chờ xử lý xong 256 ảnh, nên p95 tăng khoảng 6.5 lần. Đây là đánh đổi throughput lấy latency: dịch vụ cần latency thấp nên dùng batch nhỏ, xử lý offline thì dùng batch lớn.

## amp

**Nút thắt thấy được:** model đang chạy fp32. T4 yếu ở fp32 nhưng có Tensor Core cho fp16, và fp32 chưa dùng tới Tensor Core.

**Đổi gì:** bật `torch.autocast` fp16 (AMP).

**Số (so với batch):**
- train 2 368 → 3 525 img/s (+49%)
- infer 9 008 → 21 195 img/s (×2.35)
- p95 26.9 → 10.7 ms
- agreement 0.997

**Vì sao:** conv/matmul trong fp16 chạy trên Tensor Core nhanh hơn nhiều, và dữ liệu fp16 chỉ bằng nửa fp32 nên giảm băng thông bộ nhớ. Mỗi batch xong nhanh hơn nên p95 cũng giảm theo. Agreement giảm nhẹ (0.997) do sai số làm tròn của fp16, vẫn trên ngưỡng 98%.

## channels_last

**Nút thắt thấy được:** đã dùng fp16 nhưng tensor vẫn ở layout NCHW. Kernel conv Tensor Core của cuDNN ưu tiên NHWC, nên với NCHW phải chèn thêm bước chuyển layout.

**Đổi gì:** chuyển model và input sang `memory_format=torch.channels_last` (NHWC).

**Số (so với amp):**
- train 3 525 → 3 964 img/s (+12%)
- infer 21 195 → 26 145 img/s (+23%)
- p95 10.7 → 8.2 ms
- agreement 0.998

**Vì sao:** với NHWC, cuDNN gọi thẳng kernel Tensor Core, không phải transpose qua lại. Mức tăng nhỏ hơn amp vì Tensor Core đã được dùng từ tag trước; bước này chỉ bỏ đi phần chuyển layout thừa.

---

## Ghi chú

- Tag được export là **channels_last**.
- Code của các tag trung gian không được commit riêng; mỗi file `bench_*.json` có ghi `pipeline_sha` để truy lại phiên bản pipeline đã chạy.
