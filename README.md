# FX News: bảng tin NAS và vàng

Trang có hai tab: NAS (`#nas`) và vàng (`#vang`).

Trang web tự cập nhật mỗi giờ, miễn phí, không dùng AI:

- `update.py` lấy số liệu từ Forex Factory (lịch tin tuần này, dự báo), FRED (số thực tế, lợi suất, dầu, Nasdaq 100, S&P 500, lãi suất Fed, chỉ số USD dự phòng), Yahoo Finance (giá vàng GC=F và DXY; dự phòng Stooq) và Google News, chấm điểm bằng luật cố định, ghi vào `docs/data.json`.
- `.github/workflows/update.yml` chạy `update.py` mỗi giờ trên GitHub Actions.
- `docs/index.html` là trang web, GitHub Pages phục vụ thư mục `docs`.
- `schedule.json` là lịch chính thức các tháng tới (CPI, NFP, Fed, bán lẻ…). Khi có lịch năm mới thì thêm dòng vào đây.

## Cài đặt (một lần, khoảng 10 phút)

1. Tạo tài khoản GitHub (miễn phí) nếu chưa có.
2. Tạo repository mới, đặt tên ví dụ `fx-news`, chọn **Public** (GitHub Pages miễn phí cần public).
3. Bấm **Add file → Upload files**, kéo toàn bộ nội dung thư mục này vào (cả thư mục `.github`, `docs`), bấm **Commit**.
   - Nếu trình duyệt không cho kéo thư mục `.github`: tạo file mới tên `.github/workflows/update.yml` rồi dán nội dung file đó vào.
4. **Settings → Pages**: Source chọn *Deploy from a branch*, Branch chọn `main` và thư mục `/docs`, bấm Save. Sau 1–2 phút trang có địa chỉ dạng `https://<tên>.github.io/fx-news/`.
5. **Settings → Actions → General → Workflow permissions**: chọn *Read and write permissions*, Save.
6. Tab **Actions** → chọn *Cap nhat bang tin NAS* → **Run workflow** để chạy lần đầu. Từ đó nó tự chạy mỗi giờ.

## Lưu ý

- Số thực tế lấy từ FRED, thường có sau giờ công bố vài giờ. Dự báo chỉ có cho tuần hiện tại (giới hạn của feed miễn phí). ISM không có số thực tế miễn phí.
- Vàng: tin tăng trưởng (GDP, ISM) đổi dấu so với NAS; bối cảnh thay cổ phiếu AI bằng đồng USD và chấm giá dầu đổi chiều theo Fed (Fed tăng lãi trong 6 tháng: dầu tăng là xấu cho vàng; Fed cắt lãi: dầu tăng là tốt cho vàng; Fed đứng yên: không chấm).
- Nếu một nguồn lỗi, trang giữ số cũ và ghi lỗi vào trường `log` trong `docs/data.json`.
- Fed giọng điệu và kết quả kinh doanh không có số nên không được chấm tự động.
- Tin tức chấm theo từ khóa trong tiêu đề tiếng Anh, chỉ để tham khảo.
- Dữ liệu Nasdaq 100 trên FRED thuộc bản quyền Nasdaq: chỉ dùng cá nhân.
- Cách chấm chưa được backtest. Dùng làm thiên hướng, vào lệnh vẫn theo luật kỹ thuật.
- GitHub có thể trễ lịch chạy vài phút đến vài chục phút lúc đông, và tạm dừng lịch nếu repo không có hoạt động 60 ngày (vào tab Actions bấm bật lại).
