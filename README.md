# 🏸 PT Sports — Website Thương Mại Điện Tử & Dịch Vụ Cầu Lông Tích Hợp AI

**PT Sports** là hệ thống website bán đồ thể thao cầu lông chuyên nghiệp (Vợt, Giày, Áo, Quần, Váy, Balo, Phụ kiện) kết hợp dịch vụ căng vợt điện tử và các tính năng **AI / NLP thông minh** hỗ trợ người dùng từ lúc tìm kiếm, chọn vợt đến mua hàng và hậu mãi.

---

## 🛠️ Công Nghệ Sử Dụng

- **Backend:** Python, Flask, Flask-SQLAlchemy, Authlib (OAuth2), Werkzeug Security
- **Frontend:** HTML5, CSS3, Bootstrap 5, Font Awesome 6, JavaScript (ES6+), Chart.js, Vis.js (`vis-network`)
- **Cơ sở dữ liệu:** Microsoft SQL Server (`PTShop` qua `pyodbc` / ODBC Driver 17), hỗ trợ SQLite (`dacs.db`) dự phòng với cơ chế tự động seed dữ liệu (`database/seed_data.json`)
- **Khoa học dữ liệu & Học máy (ML):** Pandas, Scikit-learn (`KMeans`, `StandardScaler`)
- **Trí tuệ nhân tạo (AI / NLP):** Google Gemini API (`gemini-2.5-flash`, `gemini-embedding-001`) kết hợp thuật toán Rule-based & Lexicon dự phòng
- **Thanh toán & Xác thực:** VNPay Sandbox (HMAC SHA512), Thanh toán khi nhận hàng (COD), Đăng nhập Google & Facebook OAuth2

---

## 📂 Cấu Trúc Dự Án

```text
dacs/
├── backend/
│   ├── app.py                  # Toàn bộ Models, Routes, API và AI/NLP Engines
│   ├── behavior_tracker.py     # Ghi nhận hành vi người chơi (view, search, filter, cart, purchase)
│   ├── recommendation.py       # Hệ thống đề xuất sản phẩm cá nhân hóa trên Trang chủ
│   ├── clustering.py           # Thuật toán K-Means phân cụm khách hàng đa tiêu chí
│   ├── knowledge_graph.py      # Dựng Knowledge Graph (Bản đồ tri thức vợt cầu lông)
│   ├── requirements.txt        # Danh sách thư viện Python cần thiết
│   └── .env                    # Biến môi trường (API Key, DB, VNPay, OAuth)
├── frontend/
│   ├── static/
│   │   ├── css/style.css       # Giao diện & hiệu ứng Mega Menu, Header, Shop
│   │   ├── js/main.js          # Xử lý giỏ hàng, tìm kiếm gợi ý, wishlist
│   │   └── img/                # Hình ảnh sản phẩm, banner, logo
│   └── templates/
│       ├── base.html           # Layout chung, Header, Mega Menu & AI Co-pilot
│       ├── index.html          # Trang chủ (Hero Split, Nhóm hàng, SP nổi bật, 3 khu vực AI Đề xuất)
│       ├── product.html        # Trang cửa hàng, Bộ lọc thông số & So sánh vợt
│       ├── detail.html         # Chi tiết sản phẩm, NLP Review & Cross-sell
│       ├── knowledge_graph.html # Bản đồ Tri thức Vợt Tương tác (Vis.js)
│       ├── ai_advisor.html     # AI Tư vấn chọn vợt theo hồ sơ người chơi
│       ├── combos.html         # Danh sách Combo sản phẩm tiết kiệm
│       ├── stringing.html      # Đặt lịch căng vợt điện tử
│       ├── stringing_history.html # Theo dõi tiến độ & lịch sử căng vợt
│       ├── checkout.html       # Thanh toán & áp dụng Voucher
│       ├── my_account.html     # Quản lý tài khoản, đơn hàng & đổi trả
│       ├── warranty.html       # Tra cứu & yêu cầu bảo hành
│       ├── wishlist.html       # Danh sách sản phẩm yêu thích
│       ├── sale.html           # Trang Flash Sale
│       ├── lucky_wheel.html    # Vòng quay may mắn nhận Voucher
│       ├── admin/              # Giao diện quản trị (Dashboard, Kho, Đơn, Căng vợt, Combo, K-Means...)
│       └── auth/               # Đăng nhập, Đăng ký, Quên/Đổi mật khẩu
├── database/                   # Script khởi tạo & cập nhật dữ liệu mẫu
├── PTShop.sql                  # Schema cơ sở dữ liệu SQL Server
└── README.md                   # Tài liệu tổng quan dự án
```

---

## ✨ Tổng Hợp Toàn Bộ Chức Năng Của Hệ Thống

### A. Nhóm Chức Năng Cơ Bản

1. **Đăng ký / Đăng nhập & Bảo mật tài khoản** (`/register`, `/login`, `/forgot-password`, `/reset-password/<token>`)
   - Mã hóa mật khẩu an toàn bằng Werkzeug Hash.
   - Hỗ trợ đăng nhập nhanh qua **Google** và **Facebook** OAuth2.
   - Quên mật khẩu và đặt lại mật khẩu qua token có thời hạn.
2. **Quản lý sản phẩm (Admin)** (`/admin`, `/admin/product/add`, `/admin/product/edit/<id>`, `/admin/product/delete/<id>`)
   - Thêm, sửa, xóa sản phẩm; hỗ trợ tải ảnh chính & nhiều ảnh phụ theo thư mục.
   - Tự động hiển thị khu vực **Thông số kỹ thuật vợt cầu lông** (Trọng lượng `3U/4U/5U`, Điểm cân bằng, Độ cứng đũa, Mức căng tối đa LBS) khi chọn danh mục Vợt.
   - Quản lý tồn kho chi tiết theo từng Size (`ProductSizes`).
3. **Quản lý danh mục** (`/admin/categories`) — Thêm, sửa, xóa các danh mục sản phẩm.
4. **Quản lý thương hiệu** (`/admin/brands`) — Quản lý các hãng thể thao (*Yonex, Victor, Lining, Mizuno, Kumpoo...*).
5. **Tìm kiếm sản phẩm & Mega Menu** (`/product`, `/api/products/all`)
   - Thanh tìm kiếm gợi ý nhanh theo thời gian thực.
   - Mega Menu 5 cột khi rê chuột vào mục **Sản Phẩm** để lọc nhanh theo hãng, giới tính, lối đánh và phụ kiện.
6. **Xem chi tiết sản phẩm** (`/detail/<product_id>`)
   - Hiển thị thư viện ảnh, giá gốc/giá khuyến mãi, đồng hồ đếm ngược Flash Sale, chọn Size/Màu sắc và tình trạng tồn kho.
7. **Giỏ hàng thông minh** (`/cart/api`, `/cart/api/add`, `/cart/api/update`, `/cart/api/delete`)
   - Hỗ trợ cả **Khách vãng lai** (lưu Session) và **Người dùng đăng nhập** (lưu DB `Carts` & `CartItems`), tự động kiểm tra chặn đặt vượt quá tồn kho.
8. **Đặt hàng** (`/checkout`)
   - Cho phép chọn từng sản phẩm trong giỏ để thanh toán, nhập địa chỉ nhận hàng, chọn hình thức vận chuyển và áp dụng **Voucher giảm giá / Freeship**.
9. **Thanh toán** (`/checkout`, `/vnpay_return`)
   - Hỗ trợ **COD** (Thanh toán khi nhận hàng) và **VNPay Sandbox** (cổng thanh toán trực tuyến có xác thực chữ ký HMAC SHA512).
10. **Theo dõi đơn hàng** (`/my-account`, `/admin/orders`)
    - Khách hàng theo dõi trạng thái đơn (*Chờ xử lý $\rightarrow$ Đang giao $\rightarrow$ Hoàn thành / Đã hủy*), hỗ trợ hủy đơn khi chưa giao.
    - Admin duyệt và cập nhật tiến độ đơn hàng.
11. **Đánh giá sản phẩm** (`/detail/<product_id>/review`, `/admin/product/reviews/<id>`)
    - Kiểm soát chặt chẽ: **chỉ khách hàng đã mua và nhận hàng thành công (`Hoàn thành`)** mới được gửi đánh giá số sao (1–5⭐) và bình luận.

---

### B. Nhóm Chức Năng Trung Bình (Nâng Cao Nghiệp Vụ)

1. **Phân quyền người dùng** (`@admin_required`, `/admin/users`)
   - Phân tách rõ quyền `user` và `admin`; chặn truy cập trái phép vào toàn bộ khu vực quản trị. Admin có thể nâng/hạ quyền tài khoản.
2. **Quản lý tồn kho** (`/admin/inventory`, `/admin/inventory/export`)
   - Theo dõi tồn kho từng sản phẩm và từng Size, cảnh báo sắp hết/hết hàng, cập nhật nhanh và **xuất báo cáo tồn kho ra file CSV/Excel**.
3. **Lọc theo thương hiệu, giá & giới tính** (`/product`)
   - Bộ lọc đa tiêu chí: Thương hiệu, Khoảng giá (Min–Max), Giới tính (`Nam` / `Nữ` / `Cả 2`), Size, Sản phẩm đang Sale, Sắp xếp giá tăng/giảm/mới nhất.
4. **Lọc thông số vợt chuyên sâu** (`/product`)
   - Lọc riêng theo **Trọng lượng** (`3U`, `4U`, `5U`), **Điểm cân bằng** (`Nặng đầu`, `Cân bằng`, `Nhẹ đầu`), **Độ cứng thân vợt** (`Dẻo`, `Trung bình`, `Cứng`) và **Mức căng tối thiểu** (`>= 26, 28, 30 LBS`).
5. **So sánh vợt đối đầu** (`/product`)
   - Chọn tối đa **3 cây vợt** vào thanh so sánh nổi (Floating Compare Bar) và mở bảng đối chiếu trực quan về giá, hãng, trọng lượng, điểm cân bằng, độ cứng và sức căng tối đa.
6. **Quản lý Voucher** (`/admin/vouchers`, `/lucky-wheel`)
   - Tạo mã giảm giá theo phần trăm (`%`), số tiền cố định hoặc `Freeship`, giới hạn lượt sử dụng và thời hạn.
7. **Combo sản phẩm tiết kiệm** (`/combos`, `/api/combo/add-to-cart/<id>`, `/admin/combos`)
   - Admin tạo gói sản phẩm kết hợp giá ưu đãi (tự động tính tổng giá lẻ và gợi ý giá Combo).
   - Khách hàng xem số tiền tiết kiệm và bấm **"Thêm Trọn Bộ Vào Giỏ"** chỉ với 1 click.
8. **Wishlist (Danh sách yêu thích)** (`/wishlist`, `/api/wishlist/toggle`)
   - Lưu và quản lý các sản phẩm yêu thích gắn với tài khoản người dùng.
9. **Quản lý đổi trả hàng** (`/return-request/create`, `/admin/returns`)
   - Khách gửi yêu cầu đổi hàng / trả hàng hoàn tiền kèm lý do và hình ảnh minh chứng; Admin duyệt và cập nhật trạng thái xử lý.
10. **Quản lý bảo hành điện tử** (`/warranty`, `/warranty/claim`, `/admin/warranties`)
    - Tự động sinh **Thẻ bảo hành** khi đơn hàng hoàn thành; khách tra cứu thẻ theo số seri/SĐT và gửi yêu cầu bảo hành online.
11. **Đặt lịch căng vợt điện tử** (`/stringing`, `/admin/stringing`)
    - Khách chọn tên vợt, loại cước (kèm bảng giá), kiểu đan (`2 nút` / `4 nút`), thanh kéo mức căng (`20–32 LBS` tự quy đổi sang kg), ngày giờ hẹn và ghi chú.
12. **Theo dõi lịch sử căng vợt** (`/stringing/history`)
    - Tra cứu tiến độ thực hiện (*Chờ xác nhận $\rightarrow$ Đã tiếp nhận $\rightarrow$ Đang căng $\rightarrow$ Hoàn thành*), xem ghi chú của kỹ thuật viên và bấm **"Đặt Lại Thông Số Này"** cho lần sau.
13. **Dashboard & Báo cáo thống kê** (`/admin`, `/admin/ranking`)
    - Thống kê doanh thu thực tế, tổng đơn hàng, số lượng khách hàng và bảng xếp hạng Top sản phẩm bán chạy nhất.

---

### C. Nhóm Chức Năng Nâng Cao (AI & NLP)

1. **AI Tư Vấn Chọn Vợt & Player Profiling** (`/ai-advisor`, `/api/ai-advisor`)
   - Trắc nghiệm 4 bước xác định hồ sơ người chơi: *Trình độ, Lực cổ tay, Phong cách đánh (Tấn công / Toàn diện / Phản tạt), Ngân sách*.
   - Thuật toán **Hybrid AI (Rule-based Scoring + Gemini 2.5 Flash)** đề xuất bộ thông số lý tưởng và Top 3 cây vợt phù hợp nhất kèm **% độ khớp** và giải thích chuyên môn chi tiết.
2. **Semantic Search (Tìm kiếm theo ngữ nghĩa bằng Vector Embedding)** (`/product?q=...`)
   - Sử dụng **`models/gemini-embedding-001`** kết hợp **Cosine Similarity** và nhận diện thuộc tính (Danh mục, Màu sắc, Tiểu mục) để hiểu câu truy vấn tự nhiên của khách hàng (VD: *"áo màu trắng"*, *"vợt nhẹ đầu phản tạt nhanh cho người mới"*, *"giày êm chân chống lật"*) và gắn badge **`✨ Khớp X%`**.
3. **NLP Phân tích Review & Aspect-based Sentiment Analysis** (`/detail/<id>`)
   - Tự động đọc toàn bộ bình luận của khách hàng trên từng sản phẩm, phân tích cảm xúc theo **4 khía cạnh (Aspects)**: *Chất lượng & Độ bền*, *Cảm giác sử dụng / Form dáng*, *Giá cả & Đáng tiền*, *Dịch vụ & Giao hàng* kèm tóm tắt **Ưu điểm nổi bật / Điểm cần lưu ý**.
4. **Gợi ý Giày & Phụ Kiện phù hợp (Cross-sell Recommendation)** (`/detail/<id>`, `/api/cross-sell/<id>`)
   - Tự động gợi ý các sản phẩm phối bộ tương thích (VD: xem Vợt $\rightarrow$ gợi ý Giày đồng bộ hãng & Quấn cán/Vớ kèm lý do chuyên môn; xem Áo $\rightarrow$ gợi ý Quần/Váy & Giày).
5. **RAG + AI Co-pilot PT Sport (Chatbot tự thao tác Web)** (`/api/chat`)
   - Đọc dữ liệu thật từ SQL Server (sản phẩm, giá, tồn kho, lượt bán, đánh giá, thông số vợt, combo) để tư vấn chính xác.
   - Hỗ trợ **tự động thực thi thao tác trên giao diện** cho người dùng mới: tự chuyển trang, tự điền bộ lọc sản phẩm, tự thêm sản phẩm vào giỏ hàng, tự bật bảng So sánh 2–3 cây vợt và tự chọn sẵn mức ký khi Đặt lịch căng vợt; giữ nguyên lịch sử hội thoại xuyên trang.
6. **Phân tích hành vi người chơi (`Behavior Tracking`)** ([behavior_tracker.py](backend/behavior_tracker.py))
   - Tự động ghi nhận 5 nhóm hành vi vào bảng `UserBehaviors` theo `UserID` hoặc `SessionKey`: xem chi tiết (`view`), tìm kiếm (`search`), lọc thông số (`filter`), thêm giỏ hàng (`add_to_cart`) và mua hàng (`purchase`).
   - Tự động đồng bộ dữ liệu hành vi lịch sử từ các đơn hàng hiện có khi khởi tạo hệ thống.
7. **Hệ thống Đề xuất Cá nhân hóa trên Trang chủ (`Recommendation Engine`)** (`/`, [recommendation.py](backend/recommendation.py))
   - Hoạt động **độc lập với K-Means**, tính điểm gợi ý theo trọng số hành vi có suy giảm theo thời gian, kết hợp độ khớp danh mục, thương hiệu, tầm giá và thông số vợt.
   - Hiển thị 3 khu vực cá nhân hóa trực tiếp trên Trang chủ: **Dành riêng cho bạn**, **Sản phẩm phù hợp sở thích** và **Tương tự sản phẩm đã xem**.
8. **Phân cụm Khách hàng bằng K-Means (Admin)** (`/admin/clustering`, [clustering.py](backend/clustering.py))
   - Sử dụng `Pandas` + `StandardScaler` + `KMeans` (`Scikit-learn`) phân tích đa tiêu chí: tổng chi tiêu, số đơn hàng thành công, tần suất mua/tháng, giá trị đơn hàng trung bình (AOV), số lượt hành vi và tỷ lệ quan tâm vợt thiên công.
   - Tự động phân tích tâm cụm (centroid) để đặt nhãn nghiệp vụ (*Khách hàng VIP*, *Người chơi thiên công*, *Người chơi phong trào*, *Khách mới / Tiềm năng*) thay vì mặc định chỉ dựa vào số đơn.
   - Giao diện quản trị hiển thị tổng số khách phân tích, biểu đồ phân bố cụm (Chart.js), tỷ lệ `%`, bộ lọc theo từng cụm và bảng chi tiết khách hàng.
9. **Knowledge Graph về Vợt (Bản đồ Tri thức Tương tác)** (`/knowledge-graph`, `/api/knowledge-graph`, [knowledge_graph.py](backend/knowledge_graph.py))
   - Tự động dựng đồ thị tri thức từ dữ liệu sản phẩm với 6 loại nút (*Vợt cầu lông*, *Thương hiệu*, *Lối chơi*, *Điểm cân bằng*, *Độ cứng*, *Trọng lượng*) và các cạnh quan hệ (bao gồm liên kết nét đứt `TƯƠNG ĐỒNG` giữa các mẫu vợt cùng thông số).
   - Giao diện tương tác `vis-network`: hỗ trợ tìm kiếm, lọc theo hãng/lối chơi, bật/tắt lớp thông số, kéo thả/zoom và bảng Chi tiết Nút Tri Thức giúp nhảy nhanh giữa các cây vợt tương đồng.

---

### D. Tính Năng Bổ Sung Khác

- **Flash Sale** (`/sale`): Hiển thị các sản phẩm giảm giá sâu kèm đồng hồ đếm ngược thời gian thực.
- **Vòng quay may mắn** (`/lucky-wheel`): Tích điểm đổi lượt quay hoặc quay miễn phí mỗi ngày để nhận Voucher giảm giá.
- **Liên hệ & Phản hồi** (`/contact`, `/admin/contacts`): Khách gửi góp ý/khiếu nại và nhận phản hồi trực tiếp từ Admin.

---

## 🚀 Hướng Dẫn Cài Đặt & Chạy Dự Án

### 1. Yêu cầu môi trường
- Python 3.10+ (Khuyến nghị Python 3.12+)
- Microsoft SQL Server + ODBC Driver 17 for SQL Server (hoặc sử dụng SQLite mặc định nếu không cấu hình SQL Server)

### 2. Cài đặt thư viện
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend/requirements.txt
```

### 3. Cấu hình biến môi trường (`backend/.env`)
Tạo hoặc cập nhật file `backend/.env` với các khóa cấu hình:
```env
GEMINI_API_KEY=your_gemini_api_key
DB_SERVER=YOUR_SERVER\SQLEXPRESS
DB_NAME=PTShop
SECRET_KEY=your_secret_key
VNPAY_TMN_CODE=your_vnpay_tmn_code
VNPAY_HASH_SECRET=your_vnpay_hash_secret
VNPAY_PAYMENT_URL=https://sandbox.vnpayment.vn/paymentv2/vpcpay.html
```
*(Nếu muốn chạy nhanh bằng SQLite mà không cần SQL Server, thêm `DB_MODE=sqlite` vào `.env`.)*

### 4. Khởi chạy ứng dụng
```powershell
cd backend
..\.venv\Scripts\python.exe app.py
```
Mở trình duyệt và truy cập: **[http://localhost:5000](http://localhost:5000)**
