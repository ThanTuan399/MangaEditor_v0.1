# Google Dịch ảnh → Editor (MVP)

Công cụ độc lập trong **OCR Workspace**, ngay cạnh nút thêm thư mục dự án.
Dùng bản dịch hình ảnh trên website Google làm ảnh nền; không gọi dịch văn
bản lần nữa và không thay thế luồng dịch thủ công cũ.

## Sử dụng

1. Bấm **Google Dịch ảnh → Editor** và chọn một ảnh truyện gốc.
2. Bấm **Mở Google Dịch hình ảnh**. Chọn ảnh gốc trong website, chọn Tiếng
   Việt, tải ảnh dịch xuống. Có nút sao chép đường dẫn ảnh gốc để chọn nhanh.
   Google chỉ nhận ảnh khi người dùng chủ động tải ảnh lên website.
3. Quay lại app, bấm **Chọn ảnh đã dịch**, chọn file vừa tải về (không phải
   ảnh chụp cả màn hình trình duyệt).
4. Bấm **Nhận dạng chữ Việt (Tesseract)** nếu đã có Tesseract; hoặc kéo khung
   quanh chữ trên ảnh và nhập câu bằng tay.
5. Kiểm tra tọa độ và nội dung OCR. Tích chọn những ô muốn chỉnh sửa; có thể
   chọn tất cả sau khi kiểm tra. Xóa ô nhận dạng sai hoặc thêm ô bằng kéo chuột.
   Các ô không tích chọn không bị dựng lại, vẫn giữ nét chữ Google.
6. Bấm **Tạo dự án và mở Editor**, chọn thư mục mẹ lưu dự án. Công cụ tạo
   thư mục GoogleEdit_<tên ảnh> mới, đăng ký trong OCR Workspace, mở Editor.
7. Sửa câu, font, cỡ chữ và khung thoại bằng Editor như bình thường.
   Save lưu dữ liệu chỉnh sửa; Export Image xuất ảnh thành phẩm.

## OCR cục bộ (tùy chọn)

- Windows: tài liệu Tesseract: https://github.com/tesseract-ocr/tessdoc/blob/main/Installation.md
- Bộ cài Windows: https://github.com/UB-Mannheim/tesseract/wiki
- Cài gói ngôn ngữ Vietnamese (vie) và English (eng), hoặc chép
  vie.traineddata và eng.traineddata vào thư mục tessdata theo tài liệu.
- App tìm tesseract.exe trong PATH và thư mục Program Files/Tesseract-OCR.
  Nếu cài ở vị trí riêng, đặt biến MANGAEDITOR_TESSERACT thành đường dẫn
  đầy đủ tới tesseract.exe trước khi khởi động app.
- Kiểm tra trong PowerShell:
  
      & "C:\Program Files\Tesseract-OCR\tesseract.exe" --list-langs

  Kết quả phải có vie và eng. Không cần cài thêm Python package hoặc đổi .venv.
  OCR chạy trong QProcess, tối đa 120 giây; có thể hủy và khoanh ô thủ công.

## Dữ liệu

- Trang PNG của dự án chính là ảnh đã dịch của Google.
- manga_translator_work/google_reference/ lưu bản gốc và file Google ban đầu.
  Thư mục này không nằm trong danh sách trang truyện.
- manga_translator_work/json/ chứa regions (tọa độ, câu, font, màu, khung)
  và mask chỉ của các ô đã chọn.
- manga_translator_work/inpainted/ chứa nền được làm sạch cục bộ trước khi
  dàn chữ. Pixel ngoài mask được giữ nguyên trong ảnh nền đó.
- Không ghi đè ảnh gốc, file tải về hay dự án đã tồn tại. Nếu lỗi ghi file,
  dự án tạm được dọn dẹp.

## Giới hạn

Website Google không có API công khai được xác nhận để lấy ảnh dịch có các
lớp chữ editable. Bản đầu dùng thao tác upload/download do người dùng thực
hiện, không dùng endpoint nội bộ, không tự đăng nhập hoặc gửi ảnh lên mạng.
Font Google không được cung cấp trong ảnh raster: app ước lượng cỡ chữ/màu,
dùng Arial để dựng lại vùng đã chọn. Vùng không chọn vẫn giữ pixel Google.
Tesseract có thể nhận sai dấu, ghép dòng sai hoặc bỏ sót chữ; cần xem trước.
Inpainting OpenCV phù hợp với bong bóng nền trắng, nhưng các vùng trên hình vẽ
phức tạp có thể cần sửa mask/nền bằng Editor. Bản này xử lý một cặp ảnh mỗi
lần; nhập theo chương và tự động hóa qua API chính thức chưa triển khai.
