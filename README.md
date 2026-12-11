# Screenshot AI

Ứng dụng chụp vùng màn hình trên Windows tích hợp **Image to Text (OCR)** và **Hỏi đáp hình ảnh với Gemini AI**.

## Tính năng chính

1. **Phím tắt toàn cục (`Ctrl + Shift + Q`)** — hoạt động ở mọi nơi trên Windows khi app chạy ở khay hệ thống (System Tray).
2. **Đóng băng màn hình & chọn vùng (Selection Area)** — kéo để chọn vùng, kéo 8 điểm neo để chỉnh kích thước, hoặc kéo bên trong để di chuyển vùng chọn.
3. **Image to Text (OCR) + Copy Text**:
   - Hỗ trợ **Tesseract Offline (Tiếng Việt + Tiếng Anh)** qua `tesserocr` + bộ dữ liệu `tessdata_best` (`vie.traineddata`, `eng.traineddata`), nhận diện chính xác dấu tiếng Việt ngay cả khi chưa nhập API Key (tự động xử lý nền tối Dark Mode và phóng đại chữ nhỏ).
   - Hỗ trợ **Gemini Vision OCR** với độ chính xác cao cho chữ viết tay, bảng biểu, code, công thức.
   - Nút **Copy Text** 1 chạm sao chép trực tiếp vào Clipboard.
4. **AI Hỏi đáp hình ảnh với 2 nút riêng biệt**:
   - **`🌐 Google AI`**: Mở ngay **Google AI Mode (`google.com/search?udm=50`)** trên Google Chrome và **tự động dán ảnh** vào ô chat.
   - **`✨ Hỏi Gemini`**: Gõ câu hỏi (hoặc chọn gợi ý nhanh) rồi nhấn Enter / **`Gửi Gemini ↵`** để **hỏi trực tiếp Gemini API ngay trong ứng dụng**, xem câu trả lời Markdown và hỏi tiếp nối (multi-turn).

## Cài đặt & Chạy ứng dụng

### Cách 1: Chạy nhanh bằng `run.bat`
Nhấp đúp `run.bat` (hoặc chạy trong terminal):
```bat
run.bat
```

### Cách 2: Chạy bằng terminal
```powershell
.\.venv\Scripts\python.exe main.py
```

Tùy chọn dòng lệnh:
- `--capture`: mở ngay chế độ chụp màn hình khi khởi động.
- `--settings`: mở ngay hộp thoại Cài đặt.

## Cấu hình Gemini API Key & Khởi động cùng Windows

- Chuột phải biểu tượng **Screenshot AI** ở khay hệ thống (System Tray) → **⚙️ Cài đặt** → nhập `Gemini API Key` (lấy tại Google AI Studio), chọn phím tắt hoặc model (`gemini-3.5-flash-lite`, `gemini-3.5-flash`, ...), và bật/tắt **Tự động mở cùng Windows**.
- Hoặc đặt biến môi trường `GEMINI_API_KEY`.
- Cấu hình được lưu tại `~/.screenshot_ai/config.json`.

## Đóng gói bản Portable gửi sang máy tính khác

Chạy script đóng gói (không cần máy đích cài Python):

```bat
build_portable.bat
```

Kết quả sẽ tạo ra thư mục `dist\ScreenshotAI\` và file nén `dist\ScreenshotAI-Portable.zip`. Chỉ cần gửi file ZIP đó sang máy Windows khác, giải nén và mở `ScreenshotAI.exe`.

## Tự động cập nhật qua GitHub Releases

1. Tăng số phiên bản `APP_VERSION` trong `app/version.py` (ví dụ `"1.0.1"`) và đặt `DEFAULT_GITHUB_REPO = "ten-tai-khoan/ten-repo"` (hoặc nhập trong **Cài đặt → GitHub Repo cập nhật** trên máy người dùng).
2. Chạy `build_portable.bat` để tạo `dist\ScreenshotAI-Portable.zip`.
3. Tạo một Release mới trên GitHub với tag `v1.0.1` và đính kèm file `ScreenshotAI-Portable.zip`.
4. Trên máy khác, app sẽ tự kiểm tra khi mở (hoặc bấm chuột phải icon khay hệ thống → **🔄 Kiểm tra cập nhật**), tải file ZIP và tự ghi đè + khởi động lại sang bản mới.

## Chạy kiểm thử

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
