# Tìm nơi tiềm năng mua đất, nhà, chung cư theo ngân sách

Công cụ chạy trên máy (Python, DuckDB, Streamlit). Nhập ngân sách, công cụ lấy tin rao trong khoảng ±20%
(chỉnh được) trên cả nước và chấm điểm 0–100: 50% thanh khoản tương lai + 50% khả năng cho thuê.
Kết quả là **gợi ý nơi nên đi xem, không phải lời khuyên đầu tư**; giá là giá rao, chưa tính thuế phí và mặc cả.

## Chạy

```
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python -m nhafinder update --budget 1000000000   # đọc tin; in số tin theo tỉnh và loại
.venv/bin/python -m nhafinder update-geo                   # OSM, hạ tầng làm tay, WorldPop (tải ~350 MB lần đầu)
.venv/bin/python -m nhafinder app                          # mở trang Streamlit
.venv/bin/python -m pytest tests
```

## Trang một màn hình

Bản đồ, xếp hạng khu vực, bảng từng tin và ô chi tiết nằm chung một màn hình (không có tab) và đổi theo nhau:
nhấn một chấm trên bản đồ chọn cả xã/phường đó; nhấn một dòng khu vực thu hẹp theo loại và diện tích; nhấn một dòng tin
khoanh chấm và hiện lý do điểm; nhấn chỗ trống trên bản đồ đặt «chỗ tôi» (điền vĩ độ/kinh độ ở thanh bên) và về cả vùng;
nút «Bỏ chọn» cũng về cả vùng. Nút **Đường xá/Vệ tinh** và **Sáng/Tối** đổi nền bản đồ (Sáng/Tối tắt khi xem vệ tinh);
lựa chọn nằm trong địa chỉ trang (`?kieu=duong_xa|ve_tinh&nen=sang|toi`), mặc định Vệ tinh · Sáng.
Nền bản đồ là ảnh ô miễn phí của Esri (cần ghi nguồn, đã ghi dưới bản đồ); ảnh ô CARTO nay đòi khóa API nên không dùng.
Nút Sáng/Tối chỉ đổi bản đồ; nền trang theo cài đặt Streamlit (⋮ → Settings → Theme).

Cập nhật **chỉ chạy khi bạn gọi** (dòng lệnh hoặc nút trong trang); không có tác vụ chạy ngầm.

## Cách chấm

| Trụ | Phần | Điểm | Chỉ số của ô (xã/phường × loại × nhóm diện tích) |
|---|---|---|---|
| Thanh khoản (50) | Tốc độ bán | 20 | số ngày tin còn rao (trung vị; càng ít càng tốt). Thô: lấy từ ngày đăng đầu và các ảnh chụp mỗi lần cập nhật |
| | Hạ giá | 10 | tỷ lệ tin đã hạ giá (càng ít càng tốt) |
| | Hạ tầng mới | 20 | dự án (tệp `data/infra_projects.csv` + đường/ga đang xây trên OSM) xong ≤ 2030 trong 5 km; dự án làm tay nhân 1/(1 + 0,25 × số năm còn lại), OSM đang xây nhân 0,7 |
| Cho thuê (50) | Lợi suất gộp | 30 | trung vị giá thuê/m²/tháng × 12 ÷ trung vị giá bán/m² |
| | Nhu cầu thuê | 20 | dân số 3 km (WorldPop) 40% + KCN/đại học/bệnh viện/ga 3 km 40% + số tin thuê ở phường 20% |

Mỗi chỉ số đổi sang phân vị 0–100 trong cùng loại hình. Một ô cần ít nhất 10 tin bán và 10 tin thuê;
thiếu thì lấy cấp quận/huyện cũ rồi tỉnh, và ghi rõ ở cột "Vì sao" cùng độ tin cậy. Mẫu càng mỏng (cao 1,0 · vừa 0,9 · thấp 0,75 · rất thấp 0,5) thì điểm trụ càng bị kéo về 50.
Đất: phần cho thuê chỉ dùng nhu cầu thuê, ghi "ước lượng". Điểm từng tin = điểm ô + tới 10 (tỷ lệ thuận với mức rẻ hơn trung vị khu; đủ 10 khi rẻ từ 30%) − 15 nếu chắc chắn không có sổ.

## Dữ liệu và giới hạn

- Chợ Tốt/Nhà Tốt: API JSON công khai; mỗi lần đọc cách nhau ≥ 3 giây; khai báo tên công cụ. Chỉ lưu thông tin tin rao
  (không tên, số điện thoại, mã tài khoản người đăng, cũng không lưu phần mô tả). Dữ liệu chỉ dùng trên máy bạn.
- Dự án hạ tầng làm tay (`data/infra_projects.csv`): đã đối chiếu với báo chí (nguồn ghi ở cột `note`); tọa độ là điểm mẫu
  trên tuyến, sai số cỡ vài km. Đoạn đã chạy (vd metro Hà Nội số 3 Nhổn–Cầu Giấy) không còn trong tệp.
- Batdongsan: đã quyết bỏ lúc này; chỉ dùng Chợ Tốt/Nhà Tốt (trang Batdongsan chặn công cụ tự động và điều khoản cấm sao chép).
- Tin thuê không có cơ chế "đã gỡ": khi chấm chỉ dùng tin thuê thấy trong 30 ngày gần nhất.
- Trang chỉ mở trên máy bạn (`--server.address=localhost`).
