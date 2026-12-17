# Tìm nhà đất theo ngân sách

Công cụ web chạy trên máy, dùng Python và DuckDB để tìm tin rao đất, nhà và chung cư theo ngân sách trên cả nước. Giá hiển thị là **giá rao**, không phải giá chốt; kết quả giúp chọn nơi khảo sát, không phải khuyến nghị mua hay dự báo lợi nhuận.

## Cài và chạy

```sh
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python -m nhafinder app
```

Mở <http://127.0.0.1:8501>. Máy chủ chỉ lắng nghe trên máy này. Lệnh cũ `python -m nhafinder app` vẫn dùng được trong môi trường Python đã cài thư viện. Có thể đặt biến `NHAFINDER_DB` để dùng một tệp DuckDB khác; mặc định là `data/nhafinder.duckdb`.

## Tìm và xem

Nhập ngân sách và biên độ (mặc định ±20%), chọn loại hình, tỉnh/thành và khoảng cách từ «chỗ tôi». Bản đồ, bảng khu vực, bảng tin và chi tiết nằm trên cùng một trang. Chọn một điểm, một khu hoặc một tin; bấm bản đồ ở chỗ trống để đặt vị trí, dùng **Bỏ chọn** hoặc **Bỏ chỗ tôi** để quay lại. Các bảng có thể dùng bằng bàn phím.

Nền bản đồ đường xá dùng ô chuẩn OpenStreetMap và ghi nguồn trên bản đồ. Nền này không có ảnh vệ tinh; chế độ Sáng/Tối thay đổi màu lớp nền và được giữ khi tải lại. Trình duyệt gửi vùng bản đồ đang xem và địa chỉ IP tới máy chủ ô OpenStreetMap; tin rao không được gửi trong yêu cầu đó. Nếu ảnh nền không tải, danh sách và điểm tin vẫn dùng được. Ứng dụng chỉ tải ô trong vùng đang xem và dùng bộ nhớ đệm mặc định của trình duyệt.

Trang hiển thị giá rao, số tin, thời điểm cập nhật và cảnh báo khi khoảng giá chưa được quét đầy đủ. Giá rao không chứng minh giao dịch, khả năng tăng giá hay thanh khoản. Thông tin giấy tờ là thông tin người đăng khai, cần kiểm tra độc lập.

## Vì sao xem khu này?

Chọn một khu hoặc một tin để mở hồ sơ của nhóm xã/phường × loại hình × nhóm diện tích đó, ở mốc 2 hoặc 5 năm tính từ hôm nay. Không có điểm số và không có % lợi nhuận dự báo. Mỗi vế hoặc có số liệu kèm cỡ mẫu, hoặc ghi **Chưa đủ dữ liệu** kèm lý do:

- **Tăng giá**: trung vị giá rao/m² của hai kỳ 90 ngày, so với các xã/phường khác cùng tỉnh, cùng loại và nhóm diện tích. Cần từ 20 tin phân biệt mỗi kỳ ở cả khu và nhóm đối chứng. Chỉ gọi là «Có cơ sở để khảo sát» khi giá rao tăng hơn đối chứng từ 3 điểm % **và** có điểm tiếp cận hạ tầng có nguồn chính thức trong mốc đã chọn.
- **Bán lại**: tỷ lệ tin giảm giá rao và tỷ lệ tin không còn thấy. Cần từ 3 đợt quét đầy đủ cùng loại và khoảng giá, trải từ 8 tuần, và 20 tin theo dõi. Tin không còn thấy không phải là giao dịch.
- **Hạ tầng**: hiện chỉ có hồ sơ Metro số 2 TP.HCM (`data/infra_official.json`), tính ga gần nhất trong 1 km đường chim bay, kèm kịch bản trễ 2 năm. Khi trạng thái hay mốc của dự án đổi, sửa tệp này cùng nguồn và ngày kiểm.

Lịch sử chỉ bắt đầu từ các lượt **Cập nhật tin rao** chạy bằng bản này, mỗi lượt lưu một đợt quét. Để có kết luận bán lại cần cập nhật cùng một khoảng giá ít nhất 3 lần trong hơn 8 tuần; để có xu hướng giá cần đợt quét ở cả hai kỳ 90 ngày. Đợt quét gần nhất cũ hơn 45 ngày thì trang từ chối kết luận. Mã xã/phường lấy từ `data/wards_nso.csv` (Cục Thống kê, chụp ngày 17/12/2026).

## Cập nhật theo yêu cầu

Không có lịch cập nhật tự động. Nút trên trang hoặc các lệnh sau chỉ chạy khi được gọi:

```sh
.venv/bin/python -m nhafinder update --budget 1000000000
.venv/bin/python -m nhafinder update-geo
```

Chỉ một lượt web hoặc CLI được ghi dữ liệu tại một thời điểm. Lượt cập nhật chạy trên bản sao và chỉ công bố sau khi thành công; lỗi giữ dữ liệu đã công bố. Cập nhật tin đọc Chợ Tốt/Nhà Tốt, có thể mất nhiều phút; cập nhật địa lý tải OpenStreetMap và WorldPop. Tin không còn thấy không được tự coi là đã bán. Một khoảng giá có thể không được đọc hết khi nguồn giới hạn kết quả; trang cảnh báo thay vì coi là đủ.

Chỉ lưu các trường cần thiết của tin, không lưu tên, số điện thoại, mã tài khoản hay mô tả người đăng. Nguồn tin chỉ dùng Chợ Tốt/Nhà Tốt, không lấy Batdongsan. Dữ liệu và kết quả chỉ dùng trên máy; cần kiểm tra quyền sử dụng nguồn trước khi phân phối lại.

## Kiểm thử và đường quay lại

```sh
uv pip install --python .venv/bin/python -r requirements-dev.txt
.venv/bin/python -m playwright install chromium
.venv/bin/python -m pytest
```

Nếu đã có Chrome tương thích, có thể đặt `NHAFINDER_TEST_BROWSER` thành đường dẫn chương trình để kiểm thử trình duyệt mà không tải Chromium riêng.

Để khôi phục dịch vụ cũ, dùng bản cài và dữ liệu đã sao lưu trước khi chuyển, không chạy hai đầu ghi cùng lúc. Việc chuyển dịch vụ hiện có chỉ thực hiện sau khi thay đổi được gộp và kiểm tra.
