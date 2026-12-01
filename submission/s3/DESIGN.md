# DESIGN · S3 – Hệ thống phân loại kiện hàng bằng camera

## 1. Ứng dụng và tải

**Ai dùng.** Một trung tâm phân loại kiện hàng có 20 trạm, mỗi trạm 10 băng chuyền. Bên gửi request là máy, không phải người: mỗi băng có một camera chụp từng kiện đi qua. Kết quả phân loại điều khiển cần gạt, đẩy kiện vào đúng làn. Người vận hành kho chỉ xem dashboard và xử lý các kiện bị đẩy vào làn kiểm tra thủ công.

**Mỗi request đi qua:**
1. Camera chụp ảnh kiện → gửi lên cụm.
2. `ingest-preprocess`: giải mã ảnh, resize, normalize → đẩy vào hàng đợi.
3. Hàng đợi Redis.
4. `classifier` (GPU): suy luận theo batch nhỏ → ra nhãn và độ tin cậy.
5. `router`: tra nhãn → làn đích, gửi lệnh tới bộ điều khiển cần gạt của đúng băng.
6. Cần gạt đẩy kiện.

**Tải và SLO**

| Đại lượng | Giá trị | Từ đâu |
|---|---|---|
| λ peak | 1 000 rps | 20 trạm × 10 băng × 5 kiện/s |
| peak / trung bình | 2.5 → λ trung bình = 400 rps | giả định theo ca, cao điểm là ca tối |
| SLO | 500 ms từ lúc chụp tới lúc cần gạt nhận lệnh | camera đặt cách cần gạt 0.5 m, băng chạy 1 m/s |

**Vì sao tin các giả định này**

- **SLO không phải con số tự chọn mà là giới hạn vật lý**: sau 0.5 s kiện đã đi qua cần gạt. Request trễ thì kết quả vô dụng, kiện bị phân sai hoặc phải vào làn thủ công. Vì vậy SLO nên hiểu là "gần như mọi request" (theo dõi p99, không chỉ p95), và request quá hạn bị bỏ chứ không xử lý muộn.
- **5 kiện/s ở 1 m/s nghĩa là các kiện cách nhau 20 cm**, gần mật độ tối đa của băng. Đây là trần vật lý, nên λ = 1 000 rps là peak chứ không phải trung bình.
- **Tỉ lệ peak/avg 2.5 là giả định yếu nhất.** Cần kiểm lại bằng log sản lượng theo giờ của kho. Nếu tỉ lệ thực tế thấp hơn, chi phí trên mỗi request (mục 8) sẽ giảm.

## 2. Nút thắt

| Tầng | Loại | Bằng chứng |
|---|---|---|
| `ingest-preprocess` | **CPU-bound** (giải mã JPEG, resize, normalize) | S1 baseline: chờ dữ liệu 5.7 ms/bước (~25%) khi tiền xử lý chạy trên CPU. S2 W1: Python CPU-bound, `S(4) = 2.45`, `s ≈ 0.21` |
| `classifier` | **GPU-bound** | S1: T4 + AMP + channels_last đạt **26 145 ảnh/s** (batch 256) |
| `router` | **IO-bound** (đọc Redis, gửi lệnh qua mạng tới cần gạt) | S2: policy scale theo CPU cho p95 chờ **190 s**, policy theo queue **0 s** |

Từ số liệu S1/S2 rút ra:

- **GPU dư rất nhiều công suất.** `design.yaml` lấy X = 6 500 ảnh/s mỗi T4: chỉ ~25% số đo S1 ở batch 256, vì phục vụ online phải dùng batch nhỏ cho kịp latency. Mức tải mục tiêu là ρ = 0.6, nên mỗi T4 được giao tối đa X·ρ = 3 900 rps. Ở peak 1 000 rps, một T4 chỉ dùng **~15% công suất** (1 000 / 6 500), tức ~26% mức tải mục tiêu. GPU không phải nút thắt về công suất; số GPU được quyết định bởi độ sẵn sàng (mục 3).
- **Tầng CPU không nên dồn nhiều process vào một pod.** S2 cho `s ≈ 0.21`: 4 process chỉ được 2.45× (hiệu suất 61%), 8 process 3.26× (41%), trần lý thuyết 1/s ≈ 4.8×. Mỗi pod nên dùng khoảng 4 worker, cần thêm công suất thì thêm pod.
- **Vì sao dùng process mà không dùng thread cho `ingest-preprocess`?** Giải mã JPEG bằng Pillow là code C và có thể nhả GIL giống `hashlib` ở W2, nên thread có thể chạy được. Nhưng resize, normalize và phần ghép batch vẫn có đoạn Python giữ GIL (giống W1). Chọn process là cách an toàn; nếu đo thấy phần C chiếm gần hết thời gian thì có thể chuyển sang thread để bỏ chi phí spawn.
- **Tầng IO không được scale theo CPU.** Trong S2, worker bận 100% chỉ tốn 15% CPU, nên `cpu/target ≤ 0.25` và HPA không bao giờ scale lên (FINDINGS mục 3).

## 3. Sizing

Công thức:

```
replicas = ⌈ λ · share / (X · ρ) ⌉      # X: throughput 1 replica, ρ: mức tải mục tiêu
L        = λ · W                          # Little: số request đang nằm trong hệ thống
headroom = λ · T_cold                     # số request dồn lại trong lúc chờ pod mới
```

**Tầng GPU (`classifier`)**

```
X = 6 500 rps/T4, ρ = 0.6  →  X·ρ = 3 900
replicas = ⌈ 1 000 × 1.0 / 3 900 ⌉ = ⌈ 0.26 ⌉ = 1
headroom = 1 000 rps × 60 s = 60 000 request
```

- Một T4 đủ tải peak. Nhưng một GPU pod mới mất ~60 s (xếp lịch, kéo image, load model), trong khi SLO chỉ 0.5 s. Nếu GPU duy nhất chết, 60 000 request trong 60 s đó **đều** trễ. Cần gạt không nhận được lệnh trong 500 ms nên đẩy cả 60 000 kiện vào làn thủ công (mục 7): không phân sai, nhưng làn thủ công bị quá tải.
- Vì không thể scale kịp, công suất dự phòng phải luôn chạy sẵn: **N+1 = 2 T4**, không bao giờ scale về 0.
- Ngay cả ở peak, mỗi GPU chỉ cần gánh 1 000 rps, nên một GPU chết thì GPU còn lại vẫn chịu được toàn bộ tải.

**Little's law dùng để làm gì**

- Toàn hệ thống: `L ≤ λ · SLO = 1 000 × 0.5 = 500` request. Nếu tổng số request đang xử lý vượt 500 ở peak thì chắc chắn đang vi phạm SLO. Đây là ngưỡng cảnh báo cứng.
- Theo `design.yaml`, tổng `in_flight` của 3 tầng ở peak là 8 + 20 + 15 = **43**, chưa tới 10% ngưỡng 500. Hệ thống còn rất nhiều khoảng trống trước khi vi phạm SLO.
- Ngưỡng scale theo hàng đợi: nếu dành 100 ms cho thời gian chờ trong queue, mỗi replica GPU xử lý hết `X × 0.1 = 6 500 × 0.1 = 650` message trong khoảng đó. Vượt `650 × replicas` thì scale (`pendingEntriesCount: "650"` trong `classifier-scaler.yaml`).

**Tầng CPU và IO**

Cùng công thức, với:
- `X_ingest = 2.45 × X_1process` (pod 4 worker, theo S2)
- `X_router` lấy từ `design.yaml`
- `T_cold` của pod CPU ngắn hơn GPU nhiều (không phải load model lên GPU), nên các tầng này scale phản ứng được; vẫn giữ `minReplicas ≥ 2` để chịu được một pod chết.

## 4. Kiến trúc

```mermaid
flowchart LR
  subgraph Trạm["20 trạm × 10 băng"]
    CAM[Camera] 
    DIV[Bộ điều khiển cần gạt]
  end
  subgraph Cụm["Cụm Kubernetes"]
    ING["ingest-preprocess<br/>Deployment · CPU<br/>scale: CPU / rps"]
    Q[("Redis<br/>StatefulSet")]
    CLS["classifier<br/>Deployment · 1 T4/pod<br/>min 2 · scale: độ dài queue"]
    RT["router<br/>Deployment · IO<br/>scale: độ dài queue / in-flight"]
    JOB["train / eval<br/>Job (qua Kueue)"]
  end
  CAM -->|ảnh| ING --> Q --> CLS -->|nhãn + độ tin cậy| RT -->|lệnh gạt| DIV
  JOB -. model mới .-> CLS
```

| Tầng | Loại tài nguyên | Tín hiệu scale | Vì sao |
|---|---|---|---|
| `ingest-preprocess` | Deployment + HPA | CPU (hoặc rps vào) | Tầng này CPU-bound, nên CPU phản ánh đúng tải |
| Redis | StatefulSet (hoặc Redis managed) | không autoscale | Giữ trạng thái hàng đợi |
| `classifier` | Deployment, `nvidia.com/gpu: 1` (có thể chuyển sang KServe InferenceService nếu cần canary/rollout model) | độ dài queue Redis (KEDA), `minReplicaCount: 2` | Pod GPU chủ yếu chờ GPU nên CPU của nó thấp; scale theo CPU sẽ không bao giờ kích hoạt |
| `router` | Deployment | độ dài queue / số request đang xử lý | IO-bound: như FINDINGS mục 3, CPU tối đa chỉ đạt 0.25 target, nên HPA theo CPU đứng yên trong khi hàng đợi dồn lên |
| train/eval | Job | — | Chạy theo đợt, có điểm kết thúc |

**Không dùng serverless (scale-to-zero) cho đường xử lý chính:** cold start 60 s lớn gấp 120 lần SLO 0.5 s.

## 5. GPU

- **Loại và số lượng:** 2 × T4, dùng riêng (dedicated). Lý do là N+1 (mục 3), không phải công suất.
- **MIG:** T4 không hỗ trợ (MIG chỉ có trên A100/H100/A30…).
- **Có nên time-slicing để dùng chung không?** Ở peak, một T4 chỉ dùng ~15% công suất (1 000 / 6 500); chia đều cho 2 T4 thì mỗi cái chưa tới 8%. Nghe có vẻ lãng phí, nhưng mình vẫn chọn **không chia sẻ GPU phục vụ**:
  - Time-slicing không cách ly bộ nhớ hay độ trễ. Một job của team khác chiếm GPU vài trăm ms là đủ làm cả loạt request vượt 0.5 s, tức kiện bị phân sai, chứ không chỉ chậm.
  - Nếu job kia làm hết 16 GB VRAM thì pod classifier OOM, mất luôn N+1.
  - MPS cách ly tốt hơn time-slicing (giới hạn bộ nhớ, chạy đồng thời) và T4 có hỗ trợ, nhưng một lỗi ở client này vẫn có thể ảnh hưởng client khác.
  - ~85% công suất "thừa" là cái giá của một deadline cứng.
- **Kueue:** ClusterQueue `sorting` có `nominalQuota: nvidia.com/gpu: 2` và `lendingLimit: 0`, nên team khác không mượn được 2 GPU này. Team khác có ClusterQueue riêng trong cùng cohort. Job train/eval của chính mình chạy qua một LocalQueue riêng, dùng GPU của cohort, không dùng 2 GPU phục vụ.
- Nếu bắt buộc phải chia sẻ: chỉ cho job batch/offline dùng chung qua MPS với giới hạn bộ nhớ, kèm cảnh báo p99 latency để cắt job đó ra ngay khi SLO bị ảnh hưởng.

## 6. Manifest

Trong `submission/s3/manifests/`. GPU khai báo dạng số nguyên (`nvidia.com/gpu: 1`); `readinessProbe` chỉ đạt sau khi model đã load và chạy xong một lượt suy luận warm-up.

- **startupProbe:** load model lên GPU mất hàng chục giây. Nếu không có startupProbe, livenessProbe sẽ thấy pod "chết" trong lúc load và restart liên tục. startupProbe cho pod một khoảng thời gian dài để khởi động, sau đó mới bắt đầu kiểm tra liveness.
- **Pod anti-affinity:** 2 replica classifier phải nằm trên 2 node khác nhau. Nếu cả hai cùng một node, một node chết là mất cả N lẫn +1, N+1 chỉ còn trên giấy.
- **cooldownPeriod (KEDA):** scale lên tốn 60 s cold start. Nếu scale xuống ngay khi queue vừa ngắn lại, đợt tải tiếp theo sẽ phải chờ cold start lần nữa (dao động lên xuống liên tục). Cooldown dài giữ pod lại sau cao điểm.

## 7. Khi nó hỏng

| Tình huống | Metric phát hiện | Phản ứng |
|---|---|---|
| **Camera bị lóa** (nắng chiếu, đèn hỏng, ống kính bẩn): ảnh cháy sáng, model đoán sai nhưng hệ thống vẫn "chạy bình thường" | Theo từng camera: tỉ lệ request có độ tin cậy dưới ngưỡng; tỉ lệ pixel bão hòa trong ảnh. Cảnh báo khi một camera lệch hẳn so với các camera khác | Kiện có độ tin cậy thấp → đẩy vào làn kiểm tra thủ công thay vì đoán. Báo trạm kiểm tra camera. **Không scale**: đây không phải vấn đề công suất |
| **Mất mạng giữa trạm và cụm** | Số request/s của trạm về 0 trong khi cảm biến băng báo đang chạy; heartbeat của bộ điều khiển cần gạt; tỉ lệ lệnh gạt không được xác nhận | Bộ điều khiển ở trạm tự đẩy kiện vào làn thủ công nếu không nhận được lệnh trong 500 ms. Khi có mạng lại, **bỏ toàn bộ request cũ hơn 500 ms** (TTL trên message) thay vì xử lý lại: kiện đó đã đi qua cần gạt |
| **Cao điểm ca tối** (λ lên 1 000 rps, gấp 2.5 lần trung bình) | Độ dài queue Redis, tuổi của message cũ nhất, p99 latency đầu-cuối, `L` so với ngưỡng 500 | Scale trước theo lịch (KEDA cron scaler) vài phút trước ca tối, vì GPU mất 60 s cold start. Scale theo queue cho phần tải ngoài dự kiến. Nếu queue vẫn vượt ngưỡng: bỏ message quá hạn để các request còn kịp được xử lý |

## 8. Chi phí

**Giá T4:** GCP Compute Engine, khu vực Mỹ: $0.35/giờ on-demand, $0.22/giờ cam kết 1 năm, $0.16/giờ cam kết 3 năm (chỉ tính GPU, chưa tính VM chủ). Nguồn: <https://cloud.google.com/products/compute/gpus-pricing>.

| | GPU-giờ/ngày | $/ngày (on-demand) |
|---|---:|---:|
| Thấp nhất: 2 T4 × 24 h | 48 | 16.80 |
| Peak: 3 T4 × 24 h (trần) | 72 | 25.20 |

**$ cho mỗi 1 000 request**

| Cách tính | 48 GPU-h | 72 GPU-h |
|---|---:|---:|
| Giả sử 1 000 rps suốt 24 h (86 400 nghìn request/ngày) | **$0.00019** | $0.00029 |
| Theo tải trung bình 400 rps (34 560 nghìn request/ngày) | $0.00049 | $0.00073 |

Con số $0.00019 trong `design.yaml` tính như thể kho chạy ở peak cả ngày. Với tỉ lệ peak/avg 2.5, chi phí thực tế cao hơn khoảng 2.5 lần (~$0.0005). Cả hai con số đều chưa tính VM chủ và tầng CPU.

**Phương án rẻ hơn: suy luận ở edge, mỗi trạm một Jetson Orin Nano Super**

- Giá: $249 một bộ (dev kit). Nguồn: <https://blogs.nvidia.com/blog/jetson-generative-ai-supercomputer>.
- Công suất: chế độ 25 W. Nguồn: <https://jetsonhacks.com/2024/12/17/jetson-orin-nano-super-developer-kit/>.
- Mỗi trạm chỉ có 50 rps (10 băng × 5 kiện/s).
- **Jetson có chịu được 50 rps không** (ước lượng từ thông số, chưa đo):
  - T4 có 130 INT8 TOPS và băng thông bộ nhớ 320 GB/s (<https://www.nvidia.com/en-gb/data-center/tesla-t4/>).
  - Orin Nano Super có 67 TOPS (<https://www.tomshardware.com/tech-industry/artificial-intelligence/nvidia-launches-new-usd249-ai-development-board-that-does-67-tops>) và băng thông bộ nhớ 102 GB/s (jetsonhacks, link bên dưới). Con số 67 TOPS nhiều khả năng là INT8 sparse; dense có thể chỉ khoảng một nửa.
  - Trên giấy, Jetson yếu hơn T4 khoảng 3–4 lần. Lấy hệ số thận trọng 10 lần và áp vào X = 6 500 của T4 (đã là số cho batch nhỏ), Jetson đạt ~650 ảnh/s, gấp ~13 lần 50 rps. Kể cả yếu hơn 100 lần thì vẫn còn ~65 ảnh/s. Trước khi chốt phương án vẫn phải đo thật trên Jetson.
- 20 trạm + 2 máy dự phòng = 22 × $249 = **$5 478**.
- Điện: 22 × 25 W × 24 h = 13.2 kWh/ngày; giả định $0.10/kWh → **~$1.32/ngày**.

**Điểm hòa vốn:**

```
ngày hòa vốn = vốn đầu tư / (chi phí cloud mỗi ngày − tiền điện mỗi ngày)
```

| So với | Cloud $/ngày | Hòa vốn |
|---|---:|---:|
| On-demand, 48 GPU-h | 16.80 | 5 478 / 15.48 ≈ **354 ngày (~12 tháng)** |
| On-demand, 72 GPU-h | 25.20 | 5 478 / 23.88 ≈ 229 ngày (~7.5 tháng) |
| Cam kết 3 năm, 48 GPU-h | 7.68 | 5 478 / 6.36 ≈ 861 ngày (~2.4 năm) |

Chia vốn cho 3 năm, edge tốn ~$6.3/ngày, tức ~$0.00018 / 1 000 request ở tải trung bình (so với $0.00049 của cloud on-demand).

**Cái giá phải trả của edge:**
- Phải vận hành 22 thiết bị dưới sàn kho: cập nhật model qua OTA, giám sát từng máy, thay máy hỏng.
- Không còn N+1 dùng chung: mỗi trạm chỉ có một máy, máy hỏng thì trạm đó dừng cho tới khi lắp máy dự phòng.
- Có thể phải chuyển model sang TensorRT/INT8 cho vừa Jetson, nên phải đo lại agreement (ngưỡng 98%).
- $249 là giá dev kit; module bản sản xuất cộng vỏ công nghiệp sẽ đắt hơn, kéo điểm hòa vốn ra xa theo tỉ lệ.

**Đổi lại:**
- Bỏ được hẳn tình huống "mất mạng giữa trạm và cụm" (mục 7).
- Bỏ được độ trễ mạng ra khỏi ngân sách 500 ms.
- Chi phí cloud ở trên chưa tính VM chủ, nên điểm hòa vốn thực tế còn sớm hơn.

**Phương án rẻ hơn không cần đổi kiến trúc:** mua cam kết cho 2 GPU luôn chạy. Cam kết 3 năm chỉ đáng khi GPU chạy hơn 0.16 / 0.35 ≈ 46% số giờ. 2 GPU phục vụ chạy 100% số giờ nên chi phí giảm từ $16.80 xuống $7.68/ngày (−54%); cái giá là bị khóa vào T4 và khu vực đó trong 3 năm. GPU thứ ba chỉ chạy vào cao điểm thì nên để on-demand nếu cao điểm ngắn hơn ~11 giờ/ngày.
