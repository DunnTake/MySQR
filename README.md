# MySQR

Ứng dụng tạo mã QR bằng Python và Tkinter, dùng thư viện chuẩn.



![Alt text](Assets/example.png)

## Chạy

Cần Python 3.8+ có Tkinter (Linux: `sudo apt install python3-tk`).

```
python app.py
```

## Cách dùng

- **Create:** nhập nội dung, xem trước mã QR, đặt tên rồi bấm `save`. Ảnh được lưu vào `Output/<tên>.png`.
- **Saved:** chọn một mã trong danh sách để xem lại.
- **Enlarge:** mở mã QR toàn màn hình (`Esc` hoặc bấm chuột để đóng).

![Alt text](Assets/showcase.png)

## Giới hạn

- Chỉ hỗ trợ ký tự ASCII, tối đa 1273 ký tự.
- Mức sửa lỗi H, chế độ byte, phiên bản 1 đến 40.

## Cấu trúc

```
app.py          Giao diện
Backend/
  encode.py     Nội dung -> chuỗi bit (kèm mã sửa lỗi)
  drawqr.py     Chuỗi bit -> ảnh PNG
  values.py     Các bảng tra cứu
Output/         Ảnh đã lưu
```

## Đóng gói

```
pyinstaller --onefile --windowed --paths Backend --name MySQR app.py
```
