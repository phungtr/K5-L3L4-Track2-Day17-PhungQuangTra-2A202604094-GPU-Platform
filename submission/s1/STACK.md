# STACK.md

## Môi trường

Phần S1 (GPU) của lab chạy trên **Google Colab** (runtime GPU). Trên Colab, driver GPU do máy chủ quyết định: người dùng không nâng hay hạ driver được, chỉ chọn được phiên bản PyTorch/CUDA runtime cài vào.

## Chuỗi phần cứng → framework

| Tầng | Phiên bản |
|---|---|
| GPU | Tesla T4 (Turing, compute capability 7.5 – sm_75) |
| Driver | 580.82.07 (hỗ trợ tối đa CUDA 13.0) |
| CUDA runtime | 13.0 (đóng gói sẵn trong wheel `cu130`) |
| cuDNN | 9.28 (92800) |
| PyTorch | 2.14.1+cu130 |
| Thư viện khác | torchvision |
| Script chạy | `lab/s1/pipeline.py` |

Kiểm tra nhanh:

```python
import torch
torch.__version__, torch.version.cuda, torch.backends.cudnn.version()
torch.cuda.get_device_capability()   # (7, 5)
torch.cuda.get_arch_list()           # danh sách sm_xx có trong wheel
```

`nvidia-smi` cho biết phiên bản driver và "CUDA Version" – đó là phiên bản CUDA **tối đa** driver hỗ trợ, không phải runtime đang dùng.

## Lỗi 1: driver cũ hơn CUDA runtime

**Triệu chứng**

```
CUDA driver version is insufficient for CUDA runtime version
```

hoặc `torch.cuda.is_available()` trả `False` kèm cảnh báo driver quá cũ.

**Ranh giới lỗi:** giữa CUDA runtime (đóng gói trong wheel PyTorch) và driver GPU. Mỗi driver chỉ hỗ trợ tới một phiên bản CUDA tối đa; nếu wheel dùng runtime mới hơn mức đó (ví dụ wheel `cu130` trên driver chỉ hỗ trợ CUDA 12.x) thì runtime không khởi tạo được.

**Cách xử lý**

- Nâng driver lên bản hỗ trợ CUDA 13.0 (dòng 580 trở lên). Cách này **không làm được trên Colab**, vì driver do máy chủ quản lý.
- Hoặc cài wheel PyTorch build cho CUDA cũ hơn, khớp với driver, ví dụ `cu126`:
  ```bash
  pip install torch torchvision --index-url https://download.pytorch.org/whl/cu126
  ```
  Trên Colab đây là cách khả thi.

## Lỗi 2: "no kernel image is available" do lệch kiến trúc GPU

**Triệu chứng**

```
no kernel image is available for execution on the device
```

**Nguyên nhân:** PyTorch (hoặc image/extension) được build chỉ cho kiến trúc mới, ví dụ sm_90 (Hopper), rồi đem chạy trên T4 (sm_75).

- Mã GPU nằm trong **file binary của PyTorch/extension** (fatbin build sẵn), **không nằm trong CUDA driver**. Fatbin chứa SASS (mã máy cho từng sm_xx) và có thể kèm PTX (mã trung gian).
- SASS sm_90 chỉ chạy trên sm_90, không chạy ngược xuống sm_75.
- Driver chỉ JIT được PTX lên kiến trúc **mới hơn hoặc bằng** kiến trúc của PTX đó. PTX `compute_90` không JIT xuống sm_75 được.
- Vì không có SASS sm_75 và cũng không có PTX phù hợp, khi gọi kernel thì runtime không tìm được image nào chạy được → lỗi.

**Ranh giới lỗi:** giữa code GPU đã build (SASS/PTX trong binary của framework) và phần cứng sm_75. Driver và runtime vẫn bình thường.

**Cách xử lý**

- Kiểm tra `torch.cuda.get_arch_list()`: phải có `sm_75` (hoặc PTX `compute_xx` với xx ≤ 75).
- Dùng wheel/image có build cho sm_75, hoặc tự build với `TORCH_CUDA_ARCH_LIST="7.5"` (thêm `+PTX` cho kiến trúc thấp nhất để GPU mới hơn vẫn JIT được).
