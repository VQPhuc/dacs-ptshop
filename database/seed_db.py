import sys
import os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'backend')))
from app import app, db, User, Product, Category, Voucher
from werkzeug.security import generate_password_hash

with app.app_context():
    print("Bat dau tao bang va them du lieu...")
    
    # 1. Đảm bảo tất cả các bảng được tạo
    db.create_all()

    # 2. Thêm Admin và User mặc định
    if not User.query.filter_by(Email='admin@admin.com').first():
        admin = User(
            Name='Administrator',
            Email='admin@admin.com',
            Password=generate_password_hash('123'),
            Role='admin'
        )
        db.session.add(admin)
        print("Da them Admin (admin@admin.com / 123)")

    if not User.query.filter_by(Email='user@example.com').first():
        user = User(
            Name='Khách hàng',
            Email='user@example.com',
            Password=generate_password_hash('123'),
            Role='user'
        )
        db.session.add(user)
        print("Da them User (user@example.com / 123)")

    # 3. Thêm danh mục sản phẩm
    categories = ['Vợt cầu lông', 'Giày cầu lông', 'Quần áo', 'Phụ kiện']
    for cat_name in categories:
        if not Category.query.filter_by(Name=cat_name).first():
            db.session.add(Category(Name=cat_name))
            print(f"Da them danh muc: {cat_name}")

    # 4. Thêm sản phẩm mẫu
    sample_products = [
        {
            'ID_String': 'VOT01', 'Name': 'Vợt Cầu Lông Yonex Astrox 99', 'Image': 'https://shopvnb.com/uploads/gallery/vot-cau-long-yonex-astrox-99-pro-trang-tiger-chinh-hang.jpg',
            'Desc': 'Vợt cầu lông cao cấp dành cho người chơi tấn công.', 'Price': '3.500.000 VNĐ', 'PriceRaw': 3500000,
            'Category': 'Vợt cầu lông', 'Sizes': '', 'Gender': 'Cả 2', 'IsSale': False, 'DiscountPercent': 0
        },
        {
            'ID_String': 'GIAY01', 'Name': 'Giày Cầu Lông Yonex 65Z3', 'Image': 'https://shopvnb.com/uploads/gallery/giay-cau-long-yonex-65z3-men-trang-do-ma-jp.jpg',
            'Desc': 'Giày cầu lông siêu êm, chống lật cổ chân.', 'Price': '2.800.000 VNĐ', 'PriceRaw': 2800000,
            'Category': 'Giày cầu lông', 'Sizes': '39,40,41,42', 'Gender': 'Nam', 'IsSale': True, 'DiscountPercent': 10
        },
        {
            'ID_String': 'PK01', 'Name': 'Quấn cán Yonex', 'Image': 'https://shopvnb.com/uploads/gallery/quan-can-yonex-ac102-ex-chinh-hang-1.jpg',
            'Desc': 'Quấn cán thấm hút mồ hôi cực tốt.', 'Price': '35.000 VNĐ', 'PriceRaw': 35000,
            'Category': 'Phụ kiện', 'Sizes': '', 'Gender': 'Cả 2', 'IsSale': False, 'DiscountPercent': 0
        },
        {
            'ID_String': 'AO01', 'Name': 'Áo Cầu Lông Yonex Trắng', 'Image': 'https://shopvnb.com/uploads/gallery/ao-cau-long-yonex-trang-xam-logo-den-chinh-hang.jpg',
            'Desc': 'Áo thun thể thao thoáng mát.', 'Price': '250.000 VNĐ', 'PriceRaw': 250000,
            'Category': 'Quần áo', 'Sizes': 'S,M,L,XL', 'Gender': 'Cả 2', 'IsSale': False, 'DiscountPercent': 0
        }
    ]

    for p in sample_products:
        if not Product.query.filter_by(ID_String=p['ID_String']).first():
            prod = Product(
                ID_String=p['ID_String'], Name=p['Name'], Image=p['Image'], Desc=p['Desc'],
                Price=p['Price'], PriceRaw=p['PriceRaw'], Category=p['Category'],
                Sizes=p['Sizes'], Gender=p['Gender'], IsSale=p['IsSale'], DiscountPercent=p['DiscountPercent']
            )
            db.session.add(prod)
            print(f"Da them san pham: {p['ID_String']}")

    # 5. Thêm Voucher mẫu
    vouchers = [
        {'Code': 'FREESHIP', 'Desc': 'Miễn phí vận chuyển', 'Type': 'freeship', 'Amount': 0},
        {'Code': 'GIAM50K', 'Desc': 'Giảm 50.000 VNĐ cho đơn hàng', 'Type': 'amount', 'Amount': 50000}
    ]
    for v in vouchers:
        if not Voucher.query.filter_by(Code=v['Code']).first():
            db.session.add(Voucher(Code=v['Code'], Description=v['Desc'], DiscountType=v['Type'], DiscountAmount=v['Amount'], IsActive=True))
            print(f"Da them ma giam gia: {v['Code']}")

    # Lưu lại toàn bộ thay đổi
    db.session.commit()
    print("Hoan tat! Tat ca du lieu da duoc nap vao Database PTShop.")
