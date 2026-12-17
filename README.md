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

Nền Esri mặc định chưa bật vì chưa xác minh quyền sử dụng phù hợp với Leaflet. Theo [hướng dẫn của Esri](https://www.esri.com/content/dam/arcgisonline/docs/tou_summary.pdf), việc dùng nội dung Esri cần tuân theo điều kiện cấp phép và ghi nguồn. Khi đã xác minh có quyền phù hợp, đặt `NHAFINDER_ESRI_ENABLED=1` trước khi chạy để bật lựa chọn vệ tinh hoặc đường xá sáng/tối. Trang ghi nguồn nền và giữ lựa chọn trong địa chỉ khi tải lại. Nếu ảnh nền không tải, danh sách vẫn dùng được. Khi bật nền, trình duyệt gửi yêu cầu ô bản đồ tới Esri; tin rao không được gửi trong yêu cầu đó.

Trang hiển thị giá rao, số tin, thời điểm cập nhật và cảnh báo khi khoảng giá chưa được quét đầy đủ. Giá rao không chứng minh giao dịch, khả năng tăng giá hay thanh khoản. Chưa đủ bằng chứng thì trang không đưa điểm hoặc kết luận đầu tư. Thông tin giấy tờ là thông tin người đăng khai, cần kiểm tra độc lập.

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

Mã giao diện Streamlit cũ và các thư viện kiểm thử của nó còn trong bộ phát triển để kiểm tra đường quay lại trong giai đoạn chuyển đổi; chúng không nằm trong yêu cầu chạy web mới. Để khôi phục dịch vụ cũ, dùng bản cài và dữ liệu đã sao lưu trước khi chuyển, không chạy hai đầu ghi cùng lúc. Việc chuyển dịch vụ hiện có chỉ thực hiện sau khi thay đổi được gộp và kiểm tra.
