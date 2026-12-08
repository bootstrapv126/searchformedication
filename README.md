# Tra cứu thuốc chuyên sâu

Web app viết bằng Python để bác sĩ và dược sĩ tra cứu nhanh các tờ **hướng dẫn sử dụng (HDSD) thuốc**
dạng PDF lưu trên [thư mục Google Drive](https://drive.google.com/drive/folders/1UmIBF9tyBQx0Aajwu-2SrWI8H0_rEEyH)
(gồm *HDSD THUỐC TÂY Y* và *HƯỚNG DẪN SỬ DỤNG THUỐC ĐÔNG Y*).

## Tính năng

| | |
|---|---|
| **Tìm toàn văn tức thì** | SQLite FTS5 + xếp hạng BM25; kết quả hiện ngay khi đang gõ (vài ms trên hàng nghìn tờ HDSD). |
| **Gõ không dấu** | `ha huyet ap` = `hạ huyết áp`; vẫn tô sáng đúng chữ có dấu trong văn bản gốc. |
| **Tách mục HDSD tự động** | Thành phần, Chỉ định, Liều dùng, Chống chỉ định, Thận trọng, Thai kỳ, Tương tác, ADR, Quá liều, Dược lực/động học… (cả mẫu đông y: Công dụng, Kiêng kỵ). Lọc kết quả theo mục. |
| **Hiểu câu hỏi** | `amoxicilin chống chỉ định`, `paracetamol liều trẻ em`, `doxazosin tương tác sildenafil` → tự nhận diện mục cần tìm. |
| **Sửa lỗi & biến thể tên thuốc** | `amoxicillin` ↔ `amoxicilin`, `cephalexin` ↔ `cefalexin`, gõ sai `amoxcilin` → tự sửa. Từ đồng nghĩa (`cao huyết áp` = `tăng huyết áp`, `paracetamol` = `acetaminophen`…). |
| **Kiểm tra tương tác** | Chọn 2–10 thuốc (hoặc gõ hoạt chất bất kỳ: warfarin, rượu…) → quét mục Tương tác/Chống chỉ định/Thận trọng của từng tờ, trích câu liên quan, gợi ý mức độ, cảnh báo **trùng hoạt chất**. |
| **Trang chi tiết thuốc** | Mục lục, tô sáng từ khoá, tìm trong trang, mở PDF gốc, link về Google Drive, **thuốc cùng hoạt chất / cùng mã ATC**. |
| **Tính liều theo bệnh nhân** | Nhập tuổi, giới, cân nặng, chiều cao, creatinin (hoặc ClCr/eGFR), chức năng gan (Child-Pugh), có thai/cho con bú → xem mục bên dưới. |
| **Hỏi AI trên nguồn uy tín** | Đặt câu hỏi tự do → Claude tìm web **chỉ trong các tên miền y khoa uy tín** (FDA/DailyMed, PubMed/NIH, EMA, NICE/BNF, WHO, Cochrane, Bộ Y tế, Cục Quản lý Dược…), đối chiếu với tờ HDSD nội bộ và hồ sơ bệnh nhân, trả lời tiếng Việt có **trích dẫn [n]** tới nguồn. |
| **Lịch sử AI để truy xuất** | Mọi câu trả lời được lưu (câu hỏi, nội dung, nguồn, trích đoạn, thuốc liên quan, hồ sơ BN). Tìm lại không dấu, đánh dấu ★, ghi chú, xuất CSV/JSON; tự gợi ý câu trả lời cũ khi gõ câu hỏi tương tự, khi tìm kiếm và trên trang thuốc. |
| **So sánh** | Đặt 2–4 tờ HDSD cạnh nhau theo từng mục. |
| **OCR** | Tờ HDSD dạng ảnh scan được OCR tiếng Việt (Tesseract) khi lập chỉ mục. |
| **Bảo mật** | Tuỳ chọn yêu cầu đăng nhập (`APP_USERNAME`/`APP_PASSWORD`). |

## Cài đặt & chạy

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                     # sửa cấu hình nếu cần

python -m app.cli sync     # 1. tải PDF từ Google Drive về data/pdfs/
python -m app.cli index    # 2. trích chữ, tách mục, lập chỉ mục -> data/thuoc.db
python -m app.cli serve    # 3. mở http://localhost:8000
```

`python -m app.cli update` = `sync` + `index` (chỉ xử lý file mới/thay đổi — có thể đặt lịch chạy hằng đêm bằng cron/Task Scheduler).

### Lấy PDF từ Google Drive — 3 cách

1. **Có API key (khuyến nghị)**: tạo API key tại Google Cloud Console → bật *Google Drive API* →
   đặt `GOOGLE_API_KEY=...` trong `.env`. Ổn định, liệt kê đệ quy mọi thư mục con, chỉ tải lại file thay đổi.
2. **Không cần key**: để trống `GOOGLE_API_KEY`, `sync` sẽ đọc trang thư mục công khai của Drive.
   Yêu cầu thư mục được chia sẻ *“Bất kỳ ai có đường liên kết”*; có thể ngừng hoạt động nếu Google đổi giao diện.
3. **Thủ công**: tải thư mục về từ Drive (chuột phải → Tải xuống), giải nén vào `data/pdfs/`
   giữ nguyên thư mục con (tên thư mục con cấp 1 trở thành “nhóm”), rồi chạy `python -m app.cli index`.

### OCR cho PDF scan (tuỳ chọn)

```bash
sudo apt install tesseract-ocr tesseract-ocr-vie     # macOS: brew install tesseract tesseract-lang
pip install pytesseract pillow
python -m app.cli index --force
```
Trang `/api/stats` cho biết còn bao nhiêu file không trích được chữ (`no_text`).

### Docker

```bash
docker build -t tra-cuu-thuoc .
docker run -v $PWD/data:/data -e GOOGLE_API_KEY=... tra-cuu-thuoc python -m app.cli update
docker run -d -p 8000:8000 -v $PWD/data:/data tra-cuu-thuoc
```

## Tính liều theo bệnh nhân (`/tinh-lieu` và thẻ "Liều cho bệnh nhân" trên mỗi trang thuốc)

Hồ sơ bệnh nhân lưu trong trình duyệt (localStorage, không gửi lên máy chủ để lưu trữ) và dùng chung cho mọi trang.

**1. Chỉ số tính bằng công thức chuẩn**

| Chỉ số | Công thức |
|---|---|
| Độ thanh thải creatinin | Cockcroft-Gault (người lớn; tự dùng cân nặng hiệu chỉnh AdjBW khi cân nặng > 120% IBW) |
| eGFR | CKD-EPI 2021 (không hệ số chủng tộc); trẻ < 18 tuổi: Schwartz cạnh giường (cần chiều cao) |
| Mức suy thận | ≥ 90 bình thường · 60–89 nhẹ · 30–59 trung bình · 15–29 nặng · < 15 giai đoạn cuối |
| BSA / IBW | Mosteller / Devine |
| Child-Pugh | Chọn trực tiếp A/B/C hoặc tính từ bilirubin, albumin, INR, cổ trướng, bệnh não gan |

Creatinin nhập theo µmol/L hoặc mg/dL; nếu nhập ClCr/eGFR trực tiếp thì giá trị đó được ưu tiên.

**2. Đối chiếu với tờ HDSD**

- Tách mục *Liều dùng* thành từng câu, nhận diện **điều kiện áp dụng**: tuổi ("trẻ 6–12 tuổi", "dưới 3 tháng tuổi",
  "người cao tuổi"), cân nặng ("dưới 40 kg"), ClCr ("10–30 ml/phút", "< 10"), mức độ suy thận/suy gan, Child-Pugh,
  có thai, cho con bú. Điều kiện ở dòng tiêu đề (VD "Trẻ em:", "Bệnh nhân suy thận") được áp cho các dòng con.
- Mỗi hướng dẫn được gắn nhãn **Áp dụng / Hướng dẫn chung / Cần thêm dữ liệu / Không áp dụng**, kèm huy hiệu ✓ ✗ ? cho từng điều kiện.
- Liều **mg/kg** hoặc **mg/m²** được nhân với cân nặng/BSA, chia theo "chia N lần", "x N lần/ngày", "mỗi/cách X giờ",
  và **chặn bởi liều tối đa** ghi trong cùng đoạn ("tối đa 1,5 g/ngày", "tối đa 60 mg/kg/ngày").
- Quét *Chống chỉ định*, *Thận trọng*, *Thai kỳ* để cảnh báo theo tình trạng bệnh nhân (đỏ = chống chỉ định).
- Báo khi bệnh nhân suy thận/suy gan/trẻ em mà tờ HDSD **không có** hướng dẫn tương ứng.

**Giới hạn:** hệ thống chỉ tính những gì tờ HDSD viết ra và hiểu được qua mẫu câu; tờ OCR kém chất lượng hoặc diễn đạt
lạ có thể bị bỏ sót. Mọi kết quả hiển thị kèm nguyên văn để người dùng thẩm định — không thay thế đánh giá lâm sàng.

## Hỏi AI (`/hoi-ai`) và lịch sử (`/lich-su-ai`)

**Cấu hình xác thực** (trên máy chạy web):

```bash
pip install -r requirements.txt
ant auth login   # hoặc đặt ANTHROPIC_API_KEY trong .env
```

Các biến tuỳ chọn: `AI_MODEL` (mặc định `claude-opus-5-5`), `AI_EFFORT` (`high`), `AI_MAX_SEARCHES` (6),
`AI_MAX_FETCHES` (4), `AI_ALLOWED_DOMAINS` (ghi đè danh sách nguồn, phân tách bằng dấu phẩy), `AI_DB_PATH`
(mặc định `data/ai_history.db`, tách riêng khỏi chỉ mục HDSD nên lập chỉ mục lại không mất lịch sử).

**Cách hoạt động**

1. Lấy ngữ cảnh nội bộ: tờ HDSD của thuốc bạn chọn, hoặc thuốc được nhắc tên trong câu hỏi (chịu lỗi chính tả,
   tên tiếng Anh) — ưu tiên mục Chỉ định, Liều dùng, Chống chỉ định, Thận trọng, Tương tác, Thai kỳ.
2. Gửi kèm (nếu bật) chỉ số bệnh nhân đã tính: tuổi, cân nặng, ClCr/eGFR, Child-Pugh, thai kỳ… — **không có
   thông tin định danh**.
3. Claude dùng công cụ `web_search` + `web_fetch` chạy phía Anthropic, bị giới hạn bằng `allowed_domains`
   (xem danh sách trong `app/ai_lookup.py` → `TRUSTED_DOMAINS`, có thể xem ngay trên trang Hỏi AI).
   Nếu API từ chối một tên miền, ứng dụng tự bỏ tên miền đó và thử lại.
4. Câu trả lời được phát trực tiếp (streaming) cùng các bước tìm kiếm; khi xong, các trích dẫn được ghép thành
   số [n] dẫn tới nguồn kèm đoạn trích nguyên văn, rồi lưu vào lịch sử.
5. Bật sẵn *server-side fallback*: nếu model chính từ chối vì chính sách, máy chủ Anthropic tự thử model dự phòng.

**Chi phí**: mỗi câu hỏi tính token của model + phí tìm web (khoảng 10 USD/1.000 lượt tìm). Số lượt tìm/đọc
mỗi câu hỏi bị giới hạn bởi `AI_MAX_SEARCHES`/`AI_MAX_FETCHES`; số token và số lượt tìm được ghi lại trong từng
bản ghi lịch sử.

## API

| Endpoint | Mô tả |
|---|---|
| `GET /api/search?q=&section=&category=&limit=&offset=&smart=1` | Tìm kiếm; trả về thuốc, đoạn trích tô sáng, mục tự nhận diện, từ đã sửa |
| `GET /api/suggest?q=` | Gợi ý tên thuốc/hoạt chất (chịu lỗi gõ) |
| `GET /api/drugs/{id}` | Toàn bộ các mục của một tờ HDSD |
| `POST /api/interactions` `{"items": ["id:12", "warfarin"]}` | Kiểm tra tương tác |
| `POST /api/dose` `{"patient": {"age": 6, "sex": "M", "weight": 18, "scr": 40, "hepatic": "none"}, "drug_ids": [12]}` | Chỉ số bệnh nhân + liều/cảnh báo cá thể hoá |
| `POST /api/ai/ask` `{"question": "...", "drug_ids": [12], "patient": {...}, "use_local": true}` | Hỏi AI; trả về luồng SSE (`status`, `search`, `results`, `fetch`, `text`, `done` kèm bản ghi đã lưu, `error`) |
| `GET /api/ai/history?q=&drug=&starred=&limit=&offset=` | Danh sách / tìm toàn văn lịch sử AI |
| `GET/PATCH/DELETE /api/ai/history/{id}` | Xem, đánh dấu (`starred`) / ghi chú (`note`), xoá một bản ghi |
| `GET /api/ai/export?format=csv\|json` | Xuất toàn bộ lịch sử |
| `GET /api/stats` | Thống kê chỉ mục |

Mã mục (`section`): `thanh_phan, chi_dinh, lieu_dung, chong_chi_dinh, than_trong, thai_ky, lai_xe, tuong_tac, tac_dung_phu, qua_lieu, duoc_luc, duoc_dong, bao_quan`.

## Cấu trúc mã

```
app/
  textnorm.py     chuẩn hoá tiếng Việt (bỏ dấu giữ nguyên độ dài), nối dòng, biến thể chính tả
  pdf_extract.py  đọc PDF (PyMuPDF), xử lý bố cục 2 cột, OCR
  sections.py     nhận diện tiêu đề mục HDSD, trích hoạt chất / ATC / nhóm dược lý / NSX
  drive_sync.py   đồng bộ Google Drive (API key hoặc thư mục công khai)
  indexer.py      lập chỉ mục tăng dần, đa tiến trình
  search.py       tìm kiếm, gợi ý, thuốc liên quan, so sánh, kiểm tra tương tác
  dosing.py       chỉ số bệnh nhân (ClCr, eGFR, BSA, Child-Pugh) + đối chiếu & tính liều từ tờ HDSD
  ai_lookup.py    hỏi Claude + web search/fetch giới hạn nguồn uy tín, ghép trích dẫn
  ai_history.py   lưu & tìm lại lịch sử hỏi AI (SQLite FTS5 riêng)
  main.py         FastAPI + giao diện (templates/, static/)
  cli.py          dòng lệnh
tests/            58 test (phần AI dùng client giả lập, không gọi API thật), dùng PDF giả lập (pytest)
```

Chạy test: `pip install -r requirements-dev.txt && pytest`

## Lưu ý chuyên môn

Thông tin được trích tự động từ tờ HDSD của nhà sản xuất, chỉ mang tính tham khảo cho nhân viên y tế,
không thay thế đánh giá lâm sàng. Kết quả kiểm tra tương tác dựa trên việc tìm đề cập trong văn bản —
“không tìm thấy” **không** đồng nghĩa với an toàn (tờ HDSD thường ghi tương tác theo *nhóm* thuốc).
Luôn đối chiếu bản PDF gốc.

Câu trả lời của AI có thể sai hoặc chưa cập nhật dù đã giới hạn nguồn: luôn bấm vào nguồn [n] để kiểm chứng
trước khi áp dụng, nhất là liều dùng và chỉnh liều. Bản ghi cũ trong lịch sử có thể đã lỗi thời — dùng
“Hỏi lại (cập nhật)” khi cần.
