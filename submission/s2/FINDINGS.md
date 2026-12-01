# FINDINGS · S2


Máy đo: laptop Windows 11, AMD Ryzen 7 8745H (8 core thật / 16 luồng), Python 3.12.10.
Dự đoán commit `6616e2d` trước khi đo; matrix commit `a63d756`.

## 1. Dự đoán so với đo (n_workers = 8)

Nguồn: `submission/s2/predictions.yaml`, `results/s2/matrix.json`. Speed-up = thời gian tuần tự / thời gian của cách chạy.
Tiêu chí: **Đúng** nếu speed-up đo được lệch không quá 20% so với dự đoán.

| Workload | Cách chạy | Dự đoán | Đo được | Thời gian (s) | Đúng/Sai |
|---|---|---:|---:|---:|---|
| W1 route cost (Python thuần) | sequential | — | 1.00 | 2.57 | — |
| | threads | 1.0 | 1.07 | 2.41 | Đúng (+7%) |
| | processes | 8.0 | 2.76 | 0.93 | **Sai (−65%)** |
| | async | 1.0 | 1.09 | 2.37 | Đúng (+9%) |
| W2 checksum (sha256, C) | sequential | — | 1.00 | 1.65 | — |
| | threads | 6.0 | 5.13 | 0.32 | Đúng (−15%) |
| | processes | 8.0 | 2.52 | 0.65 | **Sai (−69%)** |
| | async | 1.0 | 1.00 | 1.65 | Đúng (0%) |
| W3 remote call (IO 60 ms) | sequential | — | 1.00 | 6.62 | — |
| | threads | 8.0 | 7.82 | 0.85 | Đúng (−2%) |
| | processes | 8.0 | 5.31 | 1.25 | **Sai (−34%)** |
| | async | 8.0 | 7.12 | 0.93 | Đúng (−11%) |

Đúng 6/9 ô. Cả 3 ô sai đều là **processes**: mình đoán 8× (bằng số core thật), nhưng đo chỉ được 2.5–5.3×.

### Giải thích các ô đoán sai

**Lỗi chung khi dự đoán:** mình coi 8 process như 8 core chạy song song "miễn phí", không tính chi phí để có và dùng các process đó. Thời gian lý tưởng (tuần tự / 8) so với thời gian đo:

| Workload | Lý tưởng (s) | Đo (s) | Phần dư (s) |
|---|---:|---:|---:|
| W1 | 2.57 / 8 = 0.32 | 0.93 | 0.61 |
| W2 | 1.65 / 8 = 0.21 | 0.65 | 0.44 |
| W3 | 6.62 / 8 = 0.83 | 1.25 | 0.42 |

Phần dư khá giống nhau ở cả 3 workload (~0.4 s), dù W1 tính toán thuần, W2 gọi code C còn W3 chỉ chờ IO. Như vậy phần dư phần lớn không đến từ bản thân công việc, mà là chi phí cố định của mô hình process:

- **Khởi động process trên Windows (spawn): đây là phần chính.** Windows không có `fork`. Mỗi process con phải bật một trình thông dịch Python mới và import lại module (`lab.s2.workloads` cùng các module nó import), tốn hàng trăm ms trước khi làm được việc gì. Thread và async không mất chi phí này.
- **IPC: phần nhỏ.** Mỗi task chỉ là một tuple `(seed,)`, kết quả là một số nguyên hoặc một chuỗi ngắn, và mỗi lượt chỉ có 16 task. Pickle và gửi qua pipe vì vậy gần như không đáng kể so với spawn.

Từng ô cụ thể:

- **W1 · processes (2.76× thay vì 8×).** Đây là trường hợp duy nhất *cần* process (Python thuần bị GIL khóa, nên thread và async chỉ ~1×). Phần tính toán chia đều được, nhưng ~0.6 s chi phí cố định chiếm tới 2/3 thời gian 0.93 s. W1 dư thêm khoảng 0.2 s so với W2/W3, có thể vì xung nhịp CPU laptop giảm khi cả 8 core cùng chạy nặng (W2 ngắn hơn, W3 không dùng CPU). Mục 2 phân tích tiếp bằng Amdahl.
- **W2 · processes (2.52×, còn chậm hơn threads 5.13×).** `hashlib.sha256` là code C và nhả GIL khi băm dữ liệu lớn, nên 8 thread đã băm song song thật mà không mất chi phí khởi động nào. Dữ liệu không đi qua IPC: mỗi task chỉ gửi một số nguyên, còn khối 1 MB (`_BLOCK`, `workloads.py:31`) được tạo ngay trong process con lúc import module rồi băm 160 lần tại chỗ. Process chậm hơn chỉ vì phải trả phí spawn và import lại module (gồm cả việc tạo `_BLOCK`), trong khi không chạy song song tốt hơn thread chút nào. Với W2, process chỉ thêm chi phí.
- **W3 · processes (5.31× thay vì 8×).** Việc là chờ IO 60 ms, nên không cần nhiều core. Thread (7.82×) và async (7.12×) đã gần lý tưởng. Process chỉ thêm ~0.4 s spawn trên nền 0.83 s lý tưởng, nên kết quả kém hơn.

**Rút ra:** process chỉ đáng dùng khi việc tính toán bằng Python thuần đủ lớn để bù chi phí cố định (~0.4 s trên máy này). Với code C nhả GIL hoặc việc chờ IO, nên chọn thread hoặc async.

## 2. Định luật Amdahl cho W1 · processes

Nguồn: `results/s2/scale_w1_processes.json`. `S(n) = T(1) / T(n)`, `s = (n/S(n) − 1) / (n − 1)`.

| n | T(n) s | S(n) | hiệu suất S(n)/n | s |
|---:|---:|---:|---:|---:|
| 1 | 2.73 | 1.00 | 100% | — |
| 2 | 1.63 | 1.68 | 84% | 0.188 |
| 4 | 1.12 | 2.45 | 61% | 0.211 |
| 8 | 0.84 | 3.26 | 41% | 0.207 |

### s nói gì về phần không song song được

**s ≈ 0.21: khoảng 21% thời gian chạy với 1 process (≈ 0.21 × 2.73 ≈ 0.57 s) không được chia nhỏ khi thêm process.** Giá trị s gần như không đổi từ n = 2 đến n = 8 (0.19 → 0.21 → 0.21). Nghĩa là mô hình Amdahl với một phần nối tiếp cố định khớp tốt với số đo.

Bản thân W1 chia được hoàn toàn (mỗi route tính độc lập), nên phần 21% này **không nằm trong thuật toán**. Đó là phần chạy tuần tự quanh nó:

- chủ yếu là spawn process và import lại module (mục 1),
- một phần nhỏ là việc process chính chia task và gom kết quả về. Phần này nhẹ vì mỗi task chỉ là một số nguyên và chỉ có 16 task.

Có thể thấy điều này ngay ở n = 1: chạy với 1 process mất 2.73 s, chậm hơn chạy tuần tự (2.57 s). 0.16 s chênh lệch đó là chi phí thuần của việc dùng pool.

**Vì sao 8 process chỉ được 3.26×.** Thay s = 0.207 vào Amdahl:

```
S(8) = 1 / (s + (1 − s)/8) = 1 / (0.207 + 0.099) ≈ 3.27
```

Kết quả khớp với số đo 3.26. Khi n = 8, phần song song chỉ còn ~0.099 phần thời gian, còn phần nối tiếp vẫn giữ nguyên 0.207. Phần nối tiếp giờ lớn gấp đôi phần song song, nên thêm process cũng không giúp nhiều:

- n = 16: theo Amdahl, S ≈ 1 / (0.207 + 0.050) ≈ 3.9
- n → ∞: S tối đa = 1/s ≈ **4.8**

Thực tế với n = 16 sẽ thấp hơn 3.9. Máy chỉ có 8 core thật; 16 luồng là SMT, tức hai luồng dùng chung một core. Từ process thứ 9 trở đi, các process phải chia nhau core, mà W1 là Python thuần nặng CPU nên chạy chung core không tăng tốc được bao nhiêu. Amdahl giả định mỗi process có một bộ xử lý riêng nên không tính giới hạn này.

Muốn tăng tốc tiếp thì phải giảm s, không phải thêm process. Cách chính là **tạo pool một lần rồi dùng lại** cho nhiều lượt, để chi phí spawn chỉ trả một lần chứ không phải mỗi lượt. Tăng `chunksize` gần như không có tác dụng ở đây, vì pickle một số nguyên cho 16 task vốn đã rẻ.

## 3. Policy A (CPU, kiểu HPA) và policy B (queue)

Nguồn: `results/s2/autoscale_cpu_sim.json`, `results/s2/autoscale_queue_sim.json` (seed 1522, cold start 0.21 s lấy từ `results/s1.json`).
Cost = worker-giây + 0.2 × task-giây chờ quá SLO 2 s.

| | A · CPU | B · queue |
|---|---:|---:|
| p95 thời gian chờ | 190 s | 0 s |
| tỉ lệ vi phạm SLO | 96.5% | 0% |
| worker-giây | 276 | 530 |
| task-giây trễ quá SLO | 208 047 | 0 |
| cost | 41 885 | 530 |
| số worker tối đa | 1 | 11 |
| số lần đổi quy mô | 0 | 8 |

### So sánh và kết luận

**Policy A không scale lần nào vì nó nhìn sai tín hiệu.** Trong simulator, một worker bận 100% thời gian chỉ dùng 15% CPU (`CPU_PER_BUSY = 0.15`, `sim.py:14`), vì task chủ yếu là chờ. Target CPU của policy A là 60%. Công thức kiểu HPA:

```
desired = ceil(n × cpu / target)
cpu / target ≤ 0.15 / 0.60 = 0.25
→ desired ≤ ceil(0.25 × n) ≤ n
```

Ngay cả khi mọi worker bận hết công suất, số worker HPA tính ra cũng không bao giờ lớn hơn số hiện tại. Với 1 worker thì `desired = ceil(0.25) = 1`, nên A đứng yên ở 1 worker suốt mô phỏng (0 lần đổi quy mô). Trong khi đó hàng đợi cứ dồn lên: task xếp trong queue không làm CPU tăng thêm, nên A hoàn toàn không thấy. Kết quả: p95 thời gian chờ 190 s (SLO 2 s), 96.5% task vi phạm SLO.

**Policy B scale theo đúng nhu cầu.** B nhìn độ dài hàng đợi, tức nhìn thẳng vào thứ SLO đo. B scale 8 lần, lên tối đa 11 worker, và không task nào vi phạm SLO. Cold start 0.21 s nhỏ so với SLO 2 s, nên worker mới kịp nhận việc trước khi task trễ hạn.

**Tính cost:**

```
A: 276 + 0.2 × 208 047 = 276 + 41 609 = 41 885
B: 530 + 0.2 × 0       = 530
```

- A tiết kiệm 530 − 276 = **254 worker-giây** (dùng khoảng một nửa tài nguyên của B).
- Nhưng A bị phạt **41 609** vì trễ SLO, gấp ~164 lần phần tiết kiệm được. Tổng cost của A cao gấp **~79 lần** B.
- Điểm hòa vốn: A chỉ rẻ hơn B nếu số task-giây trễ dưới 254 / 0.2 = **1 270**. A thực tế trễ 208 047, gấp ~164 lần ngưỡng đó.

Policy A "rẻ" chỉ khi nhìn riêng worker-giây. Khi tính cả giá của việc trễ SLO thì nó đắt nhất.

**Kết luận:** với tải mà task chủ yếu là chờ, CPU không phản ánh nhu cầu. Nên autoscale theo hàng đợi (độ dài queue hoặc thời gian chờ), vì đó là tín hiệu gắn trực tiếp với SLO. Policy B tốn gần gấp đôi worker-giây, nhưng đó là giá để giữ SLO, và theo hàm cost này thì rẻ hơn rất nhiều so với để task trễ.

**Giới hạn**

- Đây là mô phỏng với một seed (1522). Kết luận về hướng (B tốt hơn A) rất rõ, nhưng con số cụ thể có thể thay đổi với seed hoặc dạng tải khác.
- Lượt chạy này dùng cold start 0.21 s (lấy từ S1), còn grader dùng 10–40 s. Cold start dài hơn nhiều so với SLO 2 s nên worker mới không kịp nhận việc: B phải scale sớm hơn, trước khi hàng đợi dài, và vẫn sẽ có task trễ. Khi đó con số "0% vi phạm" của B sẽ không còn. A vẫn không scale (giới hạn 0.25 ở trên không phụ thuộc cold start), nên A vẫn kém hơn B, nhưng khoảng cách cost sẽ hẹp lại.
