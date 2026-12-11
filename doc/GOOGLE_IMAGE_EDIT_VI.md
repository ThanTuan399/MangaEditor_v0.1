# Google Dịch ảnh → Editor

## Chế độ tự động (thử nghiệm)

Trong OCR Workspace, bấm **Google Dịch tự động**:

1. Chọn một hoặc nhiều ảnh PNG/JPG/WebP, hoặc chọn thư mục chương.
2. Chọn thư mục mẹ để lưu dự án và **ngôn ngữ nguồn** (mặc định Tiếng Anh). Nếu chữ trong ảnh là tiếng Nhật/Trung/Hàn, chọn ngôn ngữ tương ứng; chỉ dùng Tự phát hiện khi cần.
3. Xác nhận có quyền sử dụng ảnh và đồng ý gửi ảnh đến Google.
4. Bấm **Dịch tự động và mở Editor**. Google Chrome đã cài trên máy mở một cửa sổ riêng; không cần
   đăng nhập, kéo thả, upload/download hoặc nhấn nút trên Google bằng tay.
5. App chuẩn hóa ảnh upload thành PNG, chờ Google hết trạng thái Translating và nút Download translation ổn định trong 3 giây; dừng nếu Google báo không nhận diện được chữ. Kiểm tra ảnh tải về không gần như trùng ảnh nguồn rồi OCR tiếng Việt cục bộ.
6. Mỗi ảnh được tạo thành trang PNG + JSON vùng chữ của Editor. Tất cả trang
   nằm chung một thư mục GoogleAuto_<tên chương>. Khi hoàn tất app mở Editor.
7. Sửa câu, font, khung, sau đó Save/Export Image hoặc Lưu cả chương.

**Chỉ chạy nếu dịch vụ cho phép và bạn có quyền tải ảnh lên.** Không dùng API
nội bộ, cookie tài khoản, proxy xoay vòng, CAPTCHA bypass hay nhiều trình duyệt
song song. Nếu gặp CAPTCHA, giới hạn truy cập, trang xác minh hoặc giao diện
không còn đúng, dừng lượt chạy. Nút Dừng yêu cầu ngừng ở điểm an toàn; trang
đã hoàn thành được giữ lại, không tự thay ảnh lỗi bằng ảnh nguồn.

### Cài một lần

Từ thư mục dự án trong PowerShell:

    uv pip install --python ".venv\Scripts\python.exe" playwright

Cài Google Chrome Stable nếu máy chưa có: https://www.google.com/chrome/.
App sử dụng `channel="chrome"` của Playwright, không tự chuyển sang Chromium/Edge.
Không cần tải Chromium của Playwright cho chế độ này. Không dùng profile, cookie
hay tài khoản Chrome cá nhân; phiên tự động được tách riêng.

Nếu đã cài Tesseract từ bản trước và có hai ngôn ngữ vie, eng, không cần
cài lại. Nếu chưa có, xem phần OCR cục bộ bên dưới. Kiểm tra bằng:

    & "C:\Program Files\Tesseract-OCR\tesseract.exe" --list-langs

Không cần cài lại torch/numpy. Playwright là phụ thuộc tùy chọn chỉ được import
khi sử dụng Google Auto, không nạp lúc mở app. Lệnh uv sync chính xác theo lock
có thể loại bỏ package tùy chọn, khi đó chạy lại lệnh cài Playwright trên.

### Bảo toàn dữ liệu và giới hạn

- Trang nguồn của dự án là chính ảnh Google tải xuống. Bản gốc và bản tải
  về lưu riêng dưới manga_translator_work/google_reference/<tên trang>/.
- Tự tạo regions và mask cho vùng OCR có điểm tin cậy từ 65 trở lên; không
  dựng lại các vùng còn lại. Ngưỡng này là heuristic, không bảo đảm chính xác.
- Ảnh gần như trùng nguồn hoặc trang không có vùng OCR sử dụng được sẽ bị từ chối; không tạo trang Editor rỗng. Các trang hoàn thành trước đó vẫn giữ lại. Nếu không có vùng đạt 65, thử vùng từ 40 điểm và đánh dấu cần rà soát. Chi tiết nằm trong manga_translator_work/google_auto_manifest.json.
- Không nhận được font thật/lớp chữ từ Google; vùng dựng lại dùng Arial và
  cỡ/màu ước lượng. Vùng không dựng lại giữ nguyên pixel Google trên nền.
- Công cụ web thử nghiệm phụ thuộc giao diện Google, không phải API chính
  thức; không có cam kết hoạt động nếu trang web thay đổi. Kiểm thử offline
  giả lập browser, chưa xác nhận upload/download thực trên máy người dùng.
- Chế độ **Nhập ảnh Google thủ công** bên cạnh vẫn giữ nguyên để dùng khi web
  automation không khả dụng.

---

## Chế độ nhập thủ công (dự phòng)

1. Bấm **Nhập ảnh Google thủ công** và chọn một ảnh truyện gốc.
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
lớp chữ editable. Chế độ thủ công dùng thao tác upload/download do người dùng thực hiện; chế độ tự động dùng giao diện web công khai. Không dùng endpoint nội bộ hay tự đăng nhập.
Font Google không được cung cấp trong ảnh raster: app ước lượng cỡ chữ/màu,
dùng Arial để dựng lại vùng đã chọn. Vùng không chọn vẫn giữ pixel Google.
Tesseract có thể nhận sai dấu, ghép dòng sai hoặc bỏ sót chữ; cần xem trước.
Inpainting OpenCV phù hợp với bong bóng nền trắng, nhưng các vùng trên hình vẽ
phức tạp có thể cần sửa mask/nền bằng Editor. Chế độ thủ công xử lý một cặp ảnh mỗi lần; chế độ tự động hỗ trợ cả chương. API chính thức trả ảnh dàn chữ chưa được tích hợp.

## Lỗi Google báo Can't detect text

Video thử trên truyện tiếng Anh cho thấy Google tự phát hiện ngôn ngữ thất bại nhưng vẫn hiện nút tải bản dịch. Chọn nguồn Tiếng Anh và thử một ảnh trước. Nếu Google vẫn báo lỗi thì bản dịch chưa được xác nhận; app không lưu ảnh gốc giả làm kết quả. Các dự án GoogleAuto cũ có regions rỗng cần dịch lại từ ảnh gốc, không sửa bằng cách cập nhật app đơn thuần.

### Nếu đã chọn đúng ngôn ngữ nhưng Google vẫn báo lỗi

App chờ lỗi nhận diện tồn tại liên tục 5 giây, sau đó thử một lần với JPEG chất lượng 95 nếu PNG thất bại. Không thử lại khi gặp CAPTCHA, xác minh hoặc giới hạn truy cập. Nếu cả hai thất bại, app tạo thư mục `GoogleAuto_error_*` tại nơi lưu đã chọn, chứa file ảnh JPEG thực tế đã gửi, `diagnostic.json` và ảnh chụp `google_page.png` nếu chụp được. Đây là dữ liệu cục bộ; không gửi log ra ngoài. Không nhập thư mục chẩn đoán làm dự án Editor. Dùng chính file JPEG trong đó để thử trên Google Dịch ở trình duyệt thông thường, cùng ngôn ngữ nguồn và đích, nhằm phân biệt lỗi ảnh với lỗi phiên trình duyệt. Không có đảm bảo rằng đổi định dạng sẽ khắc phục lỗi phía Google.
