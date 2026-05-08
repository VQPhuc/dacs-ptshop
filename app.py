from flask import Flask, render_template, request, redirect, url_for, flash, session
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
import os
from urllib.parse import quote_plus
from sqlalchemy import text
from functools import wraps
from datetime import datetime
from authlib.integrations.flask_client import OAuth
import random
import string

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

try:
    import pyodbc
except ImportError:
    pyodbc = None

app = Flask(__name__)
app.secret_key = 'your_secret_key_123'
app.config['TEMPLATES_AUTO_RELOAD'] = True

oauth = OAuth(app)
oauth.register(
    name='google',
    client_id=os.getenv('GOOGLE_CLIENT_ID'),
    client_secret=os.getenv('GOOGLE_CLIENT_SECRET'),
    server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
    client_kwargs={'scope': 'openid email profile'}
)

oauth.register(
    name='facebook',
    client_id=os.getenv('FACEBOOK_CLIENT_ID'),
    client_secret=os.getenv('FACEBOOK_CLIENT_SECRET'),
    api_base_url='https://graph.facebook.com/v19.0/',
    access_token_url='https://graph.facebook.com/v19.0/oauth/access_token',
    authorize_url='https://www.facebook.com/v19.0/dialog/oauth',
    client_kwargs={'scope': 'email public_profile'}
)

# === CẤU HÌNH SQL SERVER ===
# === CẤU HÌNH SQL SERVER ===
database = os.getenv('DB_NAME', 'PTShop')
db_mode = os.getenv('DB_MODE', 'auto').lower()


def pick_sql_server():
    """
    Tìm SQL Server có thể kết nối được
    """
    # 1. Ưu tiên biến môi trường
    preferred = os.getenv('DB_SERVER')
    if preferred:
        return preferred
    
    # 2. Danh sách server để thử (dùng raw string r'' cho backslash)
    candidates = [
        r'(localdb)\MSSQLLocalDB',       # ✅ SQL Server LocalDB
        r'.\SQLEXPRESS',                 # ✅ SQL Express local
        'localhost',
        '.',
        '127.0.0.1',
    ]
    
    seen = set()
    if pyodbc is None:
        return None
        
    for candidate in candidates:
        if not candidate:
            continue
        key = candidate.lower()
        if key in seen:
            continue
        seen.add(key)
        
        try:
            conn = pyodbc.connect(
                (
                    'DRIVER={ODBC Driver 17 for SQL Server};'
                    f'SERVER={candidate};'
                    f'DATABASE={database};'
                    'Trusted_Connection=yes;'
                    'TrustServerCertificate=yes;'
                ),
                timeout=3,
            )
            conn.close()
            print(f"[OK] Connected to: {candidate}")
            return candidate
        except Exception as e:
            print(f"[FAILED] Failed {candidate}: {e}")
            continue
            
    return None


def build_database_uri():
    if db_mode == 'sqlite':
        return 'sqlite:///dacs.db'

    if pyodbc is not None:
        server = pick_sql_server()
        if server:
            connection_string = (
                'DRIVER={ODBC Driver 17 for SQL Server};'
                f'SERVER={server};'
                f'DATABASE={database};'
                'Trusted_Connection=yes;'
                'TrustServerCertificate=yes;'
            )
            return f"mssql+pyodbc:///?odbc_connect={quote_plus(connection_string)}"

    return 'sqlite:///dacs.db'


app.config['SQLALCHEMY_DATABASE_URI'] = build_database_uri()
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)

# === MODEL USER ===
class User(db.Model):
    __tablename__ = 'Users'
    __table_args__ = {'schema': 'dbo'}
    UserID = db.Column(db.Integer, primary_key=True)
    Name = db.Column(db.Unicode(100), nullable=False)
    Email = db.Column(db.String(100), unique=True, nullable=False)
    Password = db.Column(db.String(255), nullable=True)
    Role = db.Column(db.String(20), nullable=False, default='user')
    LastSpinDate = db.Column(db.DateTime, nullable=True)
    GoogleID = db.Column(db.String(255), unique=True, nullable=True)
    FacebookID = db.Column(db.String(255), unique=True, nullable=True)

# === MODEL PRODUCT ===
class Product(db.Model):
    __tablename__ = 'Products'
    __table_args__ = {'schema': 'dbo'}
    ProductID = db.Column(db.Integer, primary_key=True)
    ID_String = db.Column(db.String(50), unique=True, nullable=False)
    Name = db.Column(db.Unicode(255), nullable=False)
    Image = db.Column(db.String(255), nullable=False)
    Desc = db.Column(db.UnicodeText, nullable=True)
    Price = db.Column(db.String(50), nullable=False)
    PriceRaw = db.Column(db.Integer, nullable=False)
    Category = db.Column(db.Unicode(100), nullable=False)
    Sizes = db.Column(db.String(255), nullable=True, default='')
    Gender = db.Column(db.Unicode(20), default='Cả 2')
    IsSale = db.Column(db.Boolean, default=False)
    DiscountPercent = db.Column(db.Integer, default=0, nullable=True)
    SaleEndTime = db.Column(db.DateTime, nullable=True)

    @property
    def id(self):
        return self.ID_String

    @property
    def name(self):
        return self.Name

    @property
    def image(self):
        return self.Image

    @property
    def desc(self):
        return self.Desc

    @property
    def price(self):
        return self.Price

    @property
    def price_raw(self):
        return self.PriceRaw

    @property
    def category(self):
        return self.Category

    @property
    def current_discount(self):
        if self.IsSale:
            if not self.SaleEndTime or datetime.now() <= self.SaleEndTime:
                return self.DiscountPercent or 0
        return 0

    @property
    def current_price(self):
        dp = self.current_discount
        if dp > 0:
            return self.PriceRaw * (100 - dp) // 100
        return self.PriceRaw

    @property
    def is_currently_on_sale(self):
        if not self.IsSale:
            return False
        if self.SaleEndTime and datetime.now() > self.SaleEndTime:
            return False
        return True

    def to_dict(self):
        act_price = self.current_price
        dp = self.current_discount
        cur_sale = self.is_currently_on_sale
            
        return {
            "id": self.ID_String,
            "name": self.Name,
            "image": self.Image,
            "desc": self.Desc,
            "price": f"{act_price:,} VNĐ".replace(',', '.'),
            "price_raw": act_price,
            "original_price": self.Price,
            "discount_percent": dp,
            "category": self.Category,
            "sizes": self.Sizes,
            "gender": self.Gender,
            "is_sale": cur_sale,
            "sale_end": self.SaleEndTime.isoformat() if (self.SaleEndTime and cur_sale) else None,
            "ProductID": self.ProductID
        }

# === MODEL REVIEWS ===
class Review(db.Model):
    __tablename__ = 'Reviews'
    __table_args__ = {'schema': 'dbo'}
    ReviewID = db.Column(db.Integer, primary_key=True)
    ProductID = db.Column(db.Integer, db.ForeignKey('dbo.Products.ProductID'), nullable=False)
    UserID = db.Column(db.Integer, db.ForeignKey('dbo.Users.UserID'), nullable=False)
    Rating = db.Column(db.Integer, nullable=False)
    Comment = db.Column(db.UnicodeText, nullable=True)
    CreatedAt = db.Column(db.DateTime, default=datetime.utcnow)
    User = db.relationship('User')

# === MODEL CART & CART ITEMS ===
class Cart(db.Model):
    __tablename__ = 'Carts'
    __table_args__ = {'schema': 'dbo'}
    CartID = db.Column(db.Integer, primary_key=True)
    UserID = db.Column(db.Integer, db.ForeignKey('dbo.Users.UserID'), nullable=False)

class CartItem(db.Model):
    __tablename__ = 'CartItems'
    __table_args__ = {'schema': 'dbo'}
    CartItemID = db.Column(db.Integer, primary_key=True)
    CartID = db.Column(db.Integer, db.ForeignKey('dbo.Carts.CartID'), nullable=False)
    ProductID = db.Column(db.Integer, db.ForeignKey('dbo.Products.ProductID'), nullable=False)
    Quantity = db.Column(db.Integer, nullable=False, default=1)
    Size = db.Column(db.String(50), nullable=True, default='')
    Product = db.relationship('Product')

# === MODEL CATEGORY ===
class Category(db.Model):
    __tablename__ = 'Categories'
    __table_args__ = {'schema': 'dbo'}
    CategoryID = db.Column(db.Integer, primary_key=True)
    Name = db.Column(db.Unicode(100), unique=True, nullable=False)


# === MODEL ORDERS ===
class Order(db.Model):
    __tablename__ = 'Orders'
    __table_args__ = {'schema': 'dbo'}
    OrderID = db.Column(db.Integer, primary_key=True)
    UserID = db.Column(db.Integer, db.ForeignKey('dbo.Users.UserID'), nullable=False)
    FullName = db.Column(db.Unicode(255), nullable=True)
    Phone = db.Column(db.String(50), nullable=True)
    Address = db.Column(db.UnicodeText, nullable=True)
    ShippingMethod = db.Column(db.Unicode(50), nullable=True)
    ShippingFee = db.Column(db.Integer, default=0)
    VoucherCode = db.Column(db.String(50), nullable=True)
    DiscountAmount = db.Column(db.Integer, default=0)
    TotalAmount = db.Column(db.Integer, nullable=False)
    PaymentMethod = db.Column(db.Unicode(50), nullable=False)
    Status = db.Column(db.Unicode(50), default='Chờ xử lý')
    CreatedAt = db.Column(db.DateTime, default=datetime.utcnow)
    
class OrderItem(db.Model):
    __tablename__ = 'OrderItems'
    __table_args__ = {'schema': 'dbo'}
    OrderItemID = db.Column(db.Integer, primary_key=True)
    OrderID = db.Column(db.Integer, db.ForeignKey('dbo.Orders.OrderID'), nullable=False)
    ProductID = db.Column(db.Integer, db.ForeignKey('dbo.Products.ProductID'), nullable=False)
    Quantity = db.Column(db.Integer, nullable=False)
    PriceRaw = db.Column(db.Integer, nullable=False)
    Size = db.Column(db.String(50), nullable=True, default='')

# === MODEL CONTACTS ===
class Contact(db.Model):
    __tablename__ = 'Contacts'
    __table_args__ = {'schema': 'dbo'}
    ContactID = db.Column(db.Integer, primary_key=True)
    FullName = db.Column(db.Unicode(255), nullable=False)
    Phone = db.Column(db.String(50), nullable=False)
    Email = db.Column(db.String(100), nullable=True)
    Message = db.Column(db.UnicodeText, nullable=False)
    ReplyMessage = db.Column(db.UnicodeText, nullable=True)
    Status = db.Column(db.Unicode(50), default='Chờ phản hồi')
    CreatedAt = db.Column(db.DateTime, default=datetime.utcnow)

# === MODEL VOUCHERS ===
class Voucher(db.Model):
    __tablename__ = 'Vouchers'
    __table_args__ = {'schema': 'dbo'}
    VoucherID = db.Column(db.Integer, primary_key=True)
    Code = db.Column(db.String(50), unique=True, nullable=False)
    Description = db.Column(db.Unicode(255), nullable=True)
    DiscountAmount = db.Column(db.Integer, default=0)
    DiscountType = db.Column(db.String(20), default='amount') # 'amount' or 'freeship'
    IsActive = db.Column(db.Boolean, default=True)
    CreatedAt = db.Column(db.DateTime, default=datetime.utcnow)

class UserVoucher(db.Model):
    __tablename__ = 'UserVouchers'
    __table_args__ = {'schema': 'dbo'}
    UserVoucherID = db.Column(db.Integer, primary_key=True)
    UserID = db.Column(db.Integer, db.ForeignKey('dbo.Users.UserID'), nullable=False)
    VoucherID = db.Column(db.Integer, db.ForeignKey('dbo.Vouchers.VoucherID'), nullable=False)
    IsUsed = db.Column(db.Boolean, default=False)
    CreatedAt = db.Column(db.DateTime, default=datetime.utcnow)


def ensure_schema_updates():
    if db.engine.dialect.name == 'mssql':
        try:
            db.session.execute(text("IF NOT EXISTS(SELECT * FROM sys.columns WHERE Name = N'Role' AND Object_ID = Object_ID(N'dbo.Users')) BEGIN ALTER TABLE dbo.Users ADD Role VARCHAR(20) DEFAULT 'user' NOT NULL; END"))
            db.session.execute(text("IF NOT EXISTS(SELECT * FROM sys.columns WHERE Name = N'Sizes' AND Object_ID = Object_ID(N'dbo.Products')) BEGIN ALTER TABLE dbo.Products ADD Sizes VARCHAR(255) DEFAULT '' NULL; END"))
            db.session.execute(text("IF NOT EXISTS(SELECT * FROM sys.columns WHERE Name = N'Gender' AND Object_ID = Object_ID(N'dbo.Products')) BEGIN ALTER TABLE dbo.Products ADD Gender NVARCHAR(20) DEFAULT N'Cả 2' NULL; END"))
            db.session.execute(text("IF NOT EXISTS(SELECT * FROM sys.columns WHERE Name = N'IsSale' AND Object_ID = Object_ID(N'dbo.Products')) BEGIN ALTER TABLE dbo.Products ADD IsSale BIT DEFAULT 0 NULL; END"))
            db.session.execute(text("IF NOT EXISTS(SELECT * FROM sys.columns WHERE Name = N'FullName' AND Object_ID = Object_ID(N'dbo.Orders')) BEGIN ALTER TABLE dbo.Orders ADD FullName NVARCHAR(255) NULL, Phone VARCHAR(50) NULL, Address NVARCHAR(MAX) NULL, ShippingMethod NVARCHAR(50) NULL, ShippingFee INT DEFAULT 0 NULL, VoucherCode VARCHAR(50) NULL, DiscountAmount INT DEFAULT 0 NULL; END"))
            db.session.execute(text("UPDATE dbo.Products SET Price = REPLACE(Price, N'₫', N'VNĐ') WHERE Price LIKE N'%₫%'"))
            db.session.execute(text("IF NOT EXISTS(SELECT * FROM sys.columns WHERE Name = N'Size' AND Object_ID = Object_ID(N'dbo.CartItems')) BEGIN ALTER TABLE dbo.CartItems ADD Size NVARCHAR(50) DEFAULT '' NULL; END"))
            db.session.execute(text("IF NOT EXISTS(SELECT * FROM sys.columns WHERE Name = N'Size' AND Object_ID = Object_ID(N'dbo.OrderItems')) BEGIN ALTER TABLE dbo.OrderItems ADD Size NVARCHAR(50) DEFAULT '' NULL; END"))
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            
        try:
            db.session.execute(text("IF NOT EXISTS(SELECT * FROM sys.columns WHERE Name = N'DiscountPercent' AND Object_ID = Object_ID(N'dbo.Products')) BEGIN ALTER TABLE dbo.Products ADD DiscountPercent INT DEFAULT 0 NULL; END"))
            db.session.commit()
        except:
            db.session.rollback()
            try:
                db.session.execute(text("ALTER TABLE Products ADD COLUMN DiscountPercent INTEGER DEFAULT 0 NULL;"))
                db.session.commit()
            except:
                db.session.rollback()
                
        try:
            db.session.execute(text("IF NOT EXISTS(SELECT * FROM sys.columns WHERE Name = N'LastSpinDate' AND Object_ID = Object_ID(N'dbo.Users')) BEGIN ALTER TABLE dbo.Users ADD LastSpinDate DATETIME NULL; END"))
            db.session.execute(text("IF NOT EXISTS(SELECT * FROM sys.columns WHERE Name = N'SaleEndTime' AND Object_ID = Object_ID(N'dbo.Products')) BEGIN ALTER TABLE dbo.Products ADD SaleEndTime DATETIME NULL; END"))
            db.session.commit()
        except:
            db.session.rollback()
            
        try:
            db.session.execute(text("IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.Contacts') AND type in (N'U')) BEGIN CREATE TABLE dbo.Contacts (ContactID INT IDENTITY(1,1) PRIMARY KEY, FullName NVARCHAR(255) NOT NULL, Phone VARCHAR(50) NOT NULL, Email VARCHAR(100) NULL, Message NVARCHAR(MAX) NOT NULL, ReplyMessage NVARCHAR(MAX) NULL, Status NVARCHAR(50) DEFAULT 'Chờ phản hồi', CreatedAt DATETIME DEFAULT GETDATE()); END"))
            db.session.commit()
        except:
            db.session.rollback()
            
        try:
            db.session.execute(text("IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.Categories') AND type in (N'U')) BEGIN CREATE TABLE dbo.Categories (CategoryID INT IDENTITY(1,1) PRIMARY KEY, Name NVARCHAR(100) NOT NULL UNIQUE); END"))
            db.session.commit()
        except:
            db.session.rollback()
            
        try:
            db.session.execute(text("IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.Vouchers') AND type in (N'U')) BEGIN CREATE TABLE dbo.Vouchers (VoucherID INT IDENTITY(1,1) PRIMARY KEY, Code VARCHAR(50) NOT NULL UNIQUE, Description NVARCHAR(255) NULL, DiscountAmount INT DEFAULT 0, DiscountType VARCHAR(20) DEFAULT 'amount', IsActive BIT DEFAULT 1, CreatedAt DATETIME DEFAULT GETDATE()); END"))
            db.session.execute(text("IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.UserVouchers') AND type in (N'U')) BEGIN CREATE TABLE dbo.UserVouchers (UserVoucherID INT IDENTITY(1,1) PRIMARY KEY, UserID INT NOT NULL, VoucherID INT NOT NULL, IsUsed BIT DEFAULT 0, CreatedAt DATETIME DEFAULT GETDATE(), FOREIGN KEY (UserID) REFERENCES dbo.Users(UserID), FOREIGN KEY (VoucherID) REFERENCES dbo.Vouchers(VoucherID)); END"))
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            print("Error creating Vouchers:", e)
            
            
    else:
        try:
            db.session.execute(text("ALTER TABLE Users ADD COLUMN Role VARCHAR(20) DEFAULT 'user' NOT NULL;"))
            db.session.commit()
        except:
            db.session.rollback()
        try:
            db.session.execute(text("ALTER TABLE Products ADD COLUMN Sizes VARCHAR(255) DEFAULT '' NULL;"))
            db.session.commit()
        except:
            db.session.rollback()
        try:
            db.session.execute(text("ALTER TABLE Products ADD COLUMN Gender VARCHAR(20) DEFAULT 'Cả 2' NULL;"))
            db.session.execute(text("ALTER TABLE Products ADD COLUMN IsSale BOOLEAN DEFAULT 0 NULL;"))
            db.session.execute(text("UPDATE Products SET Price = REPLACE(Price, '₫', 'VNĐ') WHERE Price LIKE '%₫%';"))
            db.session.commit()
        except:
            db.session.rollback()
        try:
            db.session.execute(text("ALTER TABLE Orders ADD COLUMN FullName VARCHAR(255) NULL;"))
            db.session.execute(text("ALTER TABLE Orders ADD COLUMN Phone VARCHAR(50) NULL;"))
            db.session.execute(text("ALTER TABLE Orders ADD COLUMN Address TEXT NULL;"))
            db.session.execute(text("ALTER TABLE Orders ADD COLUMN ShippingMethod VARCHAR(50) NULL;"))
            db.session.execute(text("ALTER TABLE Orders ADD COLUMN ShippingFee INTEGER DEFAULT 0 NULL;"))
            db.session.execute(text("ALTER TABLE Orders ADD COLUMN VoucherCode VARCHAR(50) NULL;"))
            db.session.execute(text("ALTER TABLE Orders ADD COLUMN DiscountAmount INTEGER DEFAULT 0 NULL;"))
            db.session.commit()
        except:
            db.session.rollback()
            
        try:
            db.session.execute(text("ALTER TABLE CartItems ADD COLUMN Size VARCHAR(50) DEFAULT '' NULL;"))
            db.session.execute(text("ALTER TABLE OrderItems ADD COLUMN Size VARCHAR(50) DEFAULT '' NULL;"))
            db.session.commit()
        except:
            db.session.rollback()
        
        try:
            db.session.execute(text("ALTER TABLE Users ADD COLUMN LastSpinDate DATETIME NULL;"))
            db.session.execute(text("ALTER TABLE Products ADD COLUMN SaleEndTime DATETIME NULL;"))
            db.session.commit()
        except:
            db.session.rollback()
            
        try:
            db.session.execute(text("CREATE TABLE IF NOT EXISTS Contacts (ContactID INTEGER PRIMARY KEY AUTOINCREMENT, FullName VARCHAR(255) NOT NULL, Phone VARCHAR(50) NOT NULL, Email VARCHAR(100), Message TEXT NOT NULL, ReplyMessage TEXT, Status VARCHAR(50) DEFAULT 'Chờ phản hồi', CreatedAt DATETIME DEFAULT CURRENT_TIMESTAMP);"))
            db.session.commit()
        except:
            db.session.rollback()
            
        try:
            db.session.execute(text("CREATE TABLE IF NOT EXISTS Categories (CategoryID INTEGER PRIMARY KEY AUTOINCREMENT, Name VARCHAR(100) NOT NULL UNIQUE);"))
            db.session.commit()
        except:
            db.session.rollback()
            
        try:
            db.session.execute(text("CREATE TABLE IF NOT EXISTS Vouchers (VoucherID INTEGER PRIMARY KEY AUTOINCREMENT, Code VARCHAR(50) NOT NULL UNIQUE, Description VARCHAR(255), DiscountAmount INTEGER DEFAULT 0, DiscountType VARCHAR(20) DEFAULT 'amount', IsActive BOOLEAN DEFAULT 1, CreatedAt DATETIME DEFAULT CURRENT_TIMESTAMP);"))
            db.session.execute(text("CREATE TABLE IF NOT EXISTS UserVouchers (UserVoucherID INTEGER PRIMARY KEY AUTOINCREMENT, UserID INTEGER NOT NULL, VoucherID INTEGER NOT NULL, IsUsed BOOLEAN DEFAULT 0, CreatedAt DATETIME DEFAULT CURRENT_TIMESTAMP, FOREIGN KEY (UserID) REFERENCES Users(UserID), FOREIGN KEY (VoucherID) REFERENCES Vouchers(VoucherID));"))
            db.session.commit()
        except:
            db.session.rollback()

def ensure_users_name_unicode_column():
    if db.engine.dialect.name != 'mssql':
        return

    # Nếu cột Name đang là VARCHAR thì nâng lên NVARCHAR để lưu tiếng Việt đúng.
    db.session.execute(
        text(
            """
            IF EXISTS (
                SELECT 1
                FROM INFORMATION_SCHEMA.COLUMNS
                WHERE TABLE_SCHEMA = 'dbo'
                  AND TABLE_NAME = 'Users'
                  AND COLUMN_NAME = 'Name'
                  AND DATA_TYPE = 'varchar'
            )
            BEGIN
                ALTER TABLE dbo.Users ALTER COLUMN Name NVARCHAR(100) NOT NULL;
            END
            """
        )
    )
    db.session.commit()

def seed_users():
    if User.query.filter_by(Email='admin@admin.com').first() is None:
        hashed_pw = generate_password_hash('admin123')
        admin_user = User(Name='Admin', Email='admin@admin.com', Password=hashed_pw, Role='admin')
        db.session.add(admin_user)
        db.session.commit()

def seed_categories():
    try:
        if Category.query.count() == 0:
            initial_cats = ['Áo', 'Quần', 'Vợt', 'Giày', 'Phụ kiện']
            for c in initial_cats:
                db.session.add(Category(Name=c))
            db.session.commit()
    except Exception as e:
        db.session.rollback()
        print(f"Error seeding categories: {e}")

def seed_products():
    if Product.query.count() == 0:
        initial_products = [
            {"id": "p1", "name": "Áo HYFA FOG", "image": "img1.png", "desc": "Áo cầu lông", "price": "180.000 VNĐ", "price_raw": 180000, "category": "Áo", "gender": "Nam", "is_sale": True},
            {"id": "p2", "name": "Áo HYFA Kimetsu", "image": "img2.jpg", "desc": "Thiết kế anime", "price": "180.000 VNĐ", "price_raw": 180000, "category": "Áo", "gender": "Nữ", "is_sale": False},
            {"id": "p3", "name": "Vợt Astrox 100zz", "image": "img3.webp", "desc": "Vợt cao cấp", "price": "6.800.000 VNĐ", "price_raw": 6800000, "category": "Vợt", "gender": "Cả 2", "is_sale": True},
            {"id": "p4", "name": "Vợt Axforce 100", "image": "img6.jpg", "desc": "Cho người mới", "price": "6.000.000 VNĐ", "price_raw": 6000000, "category": "Vợt", "gender": "Cả 2", "is_sale": False},
            {"id": "p5", "name": "Quần Yonex", "image": "img4.jfif", "desc": "Co giãn 4 chiều", "price": "120.000 VNĐ", "price_raw": 120000, "category": "Quần", "gender": "Nam", "is_sale": False},
            {"id": "p6", "name": "Quần Yonex Đen", "image": "img5.jfif", "desc": "Mẫu mới 2026", "price": "120.000 VNĐ", "price_raw": 120000, "category": "Quần", "gender": "Nam", "is_sale": False},
            {"id": "p7", "name": "Cuộn Quấn Cán", "image": "img3.webp", "desc": "Phụ kiện chống trơn", "price": "50.000 VNĐ", "price_raw": 50000, "category": "Phụ kiện", "gender": "Cả 2", "is_sale": False},
        ]
        for p in initial_products:
            prod = Product(ID_String=p['id'], Name=p['name'], Image=p['image'], Desc=p['desc'], Price=p['price'], PriceRaw=p['price_raw'], Category=p['category'], Gender=p.get('gender', 'Cả 2'), IsSale=p.get('is_sale', False))
            db.session.add(prod)
        db.session.commit()

def seed_vouchers():
    try:
        if Voucher.query.count() == 0:
            initial_vouchers = [
                {"Code": "SHOPPT", "Description": "Giảm 20.000đ cho đơn hàng", "DiscountAmount": 20000, "DiscountType": "amount"},
                {"Code": "FREESHIP", "Description": "Miễn phí vận chuyển", "DiscountAmount": 0, "DiscountType": "freeship"},
                {"Code": "GIAM10K", "Description": "Giảm 10.000đ", "DiscountAmount": 10000, "DiscountType": "amount"},
                {"Code": "GIAM50K", "Description": "Giảm 50.000đ", "DiscountAmount": 50000, "DiscountType": "amount"}
            ]
            for v in initial_vouchers:
                db.session.add(Voucher(**v))
            db.session.commit()
    except Exception as e:
        db.session.rollback()
        print(f"Error seeding vouchers: {e}")

with app.app_context():
    db.create_all()
    ensure_schema_updates()
    ensure_users_name_unicode_column()
    seed_users()
    seed_categories()
    seed_products()
    seed_vouchers()

# === HÀM HỖ TRỢ RENDER ===
def render_with_user(template_name, **kwargs):
    user_name = session.get('user_name')
    user_role = session.get('user_role')
    return render_template(template_name, user_name=user_name, user_role=user_role, **kwargs)

def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if session.get('user_role') != 'admin':
            flash('Bạn không có quyền truy cập trang này', 'danger')
            return redirect(url_for('index'))
        return f(*args, **kwargs)
    return decorated_function

def get_category_weight(category_name):
    order = {"áo": 1, "quần": 2, "giày": 3, "vợt": 4, "vớ": 5, "phụ kiện": 6}
    cat = category_name.lower().strip() if category_name else ''
    return order.get(cat, 99)

def sort_products_by_category(products_dict_list):
    return sorted(products_dict_list, key=lambda p: get_category_weight(p.get('category', '')))

# === ROUTES MỚI ===
@app.route('/')
def index():
    products = sort_products_by_category([p.to_dict() for p in Product.query.limit(3).all()])
    all_products = sort_products_by_category([p.to_dict() for p in Product.query.all()])
    return render_with_user('index.html', products=products, all_products=all_products)

@app.route('/about')
def about():
    return render_with_user('about.html')

@app.route('/contact', methods=['GET', 'POST'])
def contact():
    if request.method == 'POST':
        full_name = request.form.get('full_name', '').strip()
        phone = request.form.get('phone', '').strip()
        email = request.form.get('email', '').strip()
        message = request.form.get('message', '').strip()
        if full_name and phone and message:
            new_contact = Contact(FullName=full_name, Phone=phone, Email=email, Message=message)
            db.session.add(new_contact)
            db.session.commit()
            flash('Cảm ơn bạn đã đóng góp/liên hệ! Thư của bạn đang được xử lý để hỗ trợ.', 'success')
            return redirect(url_for('contact'))
        else:
            flash('Vui lòng điền đủ các mục Tên, SĐT và Lời nhắn bắt buộc (*).', 'danger')
            
    my_contacts = []
    if session.get('user_email'):
        my_contacts = Contact.query.filter_by(Email=session['user_email']).order_by(Contact.CreatedAt.desc()).all()
        
    return render_with_user('contact.html', my_contacts=my_contacts)

@app.route('/sale')
def sale():
    now = datetime.now()
    sale_products = Product.query.filter(
        Product.IsSale == True,
        db.or_(Product.SaleEndTime == None, Product.SaleEndTime > now)
    ).all()
    products = sort_products_by_category([p.to_dict() for p in sale_products])
    all_products = sort_products_by_category([p.to_dict() for p in Product.query.all()])
    return render_with_user('sale.html', products=products, all_products=all_products)

@app.route('/lucky-wheel')
def lucky_wheel():
    return render_with_user('lucky_wheel.html')

@app.route('/api/save_voucher', methods=['POST'])
def save_voucher():
    if not session.get('user_email'):
        return {"success": False, "error": "Unauthorized"}
    user = User.query.filter_by(Email=session['user_email']).first()
    data = request.json
    code = data.get('code')
    if code and user:
        v = Voucher.query.filter_by(Code=code, IsActive=True).first()
        if v:
            uv = UserVoucher.query.filter_by(UserID=user.UserID, VoucherID=v.VoucherID, IsUsed=False).first()
            if not uv:
                db.session.add(UserVoucher(UserID=user.UserID, VoucherID=v.VoucherID))
                db.session.commit()
                return {"success": True}
        # Fallback to session just in case
        vouchers = session.get('vouchers', [])
        if code not in vouchers:
            vouchers.append(code)
            session['vouchers'] = vouchers
        return {"success": True}
    return {"success": False}

import random

@app.route('/api/lucky_spin', methods=['POST'])
def api_lucky_spin():
    if not session.get('user_email'):
        return {"success": False, "error": "Bạn cần đăng nhập để tham gia vòng quay!"}
        
    user = User.query.filter_by(Email=session['user_email']).first()
    if not user:
        return {"success": False, "error": "Tài khoản không hợp lệ"}

    now = datetime.utcnow()
    if user.LastSpinDate and user.LastSpinDate.date() >= now.date():
        return {"success": False, "error": "Hôm nay bạn đã quay rồi! Nhớ quay lại vào ngày mai nhé."}

    user.LastSpinDate = now
    db.session.commit()

    # Segments logic must match JS (0=FREESHIP, 1=GIAM10K, 2=SHOPPT, 3=NONE, 4=GIAM50K, 5=FREESHIP)
    # Give some realistic probabilities (0: 10%, 1: 30%, 2: 20%, 3: 35%, 4: 5%)
    rand_val = random.random()
    if rand_val < 0.35: winner_index = 3       # NONE
    elif rand_val < 0.65: winner_index = 1     # GIAM10K
    elif rand_val < 0.85: winner_index = 2     # SHOPPT
    elif rand_val < 0.95: winner_index = 0     # FREESHIP 
    else: winner_index = 4                     # GIAM50K
    
    # Save voucher automatically if not NONE
    codes = ["FREESHIP", "GIAM10K", "SHOPPT", "NONE", "GIAM50K", "FREESHIP"]
    code = codes[winner_index]
    if code != "NONE":
        v = Voucher.query.filter_by(Code=code, IsActive=True).first()
        if v:
            uv = UserVoucher.query.filter_by(UserID=user.UserID, VoucherID=v.VoucherID, IsUsed=False).first()
            if not uv:
                db.session.add(UserVoucher(UserID=user.UserID, VoucherID=v.VoucherID))
                db.session.commit()
        else:
            vouchers = session.get('vouchers', [])
            if code not in vouchers:
                vouchers.append(code)
                session['vouchers'] = vouchers

    return {"success": True, "prize_index": winner_index}

@app.route('/api/chat', methods=['POST'])
def api_chat():
    data = request.json
    user_message = data.get('message', '').strip()
    if not user_message:
        return {"success": False, "error": "Empty message"}

    # Attempt to use Gemini if API Key is available
    api_key = os.getenv('GEMINI_API_KEY')
    if api_key:
        try:
            import google.generativeai as genai
            genai.configure(api_key=api_key)
            
            # Fetch products from DB
            products = Product.query.all()
            products_context = "Danh sách sản phẩm hiện tại của shop:\n"
            for p in products:
                products_context += f"- ID: {p.ID_String}, Tên: {p.Name}, Danh mục: {p.Category}, Giá: {p.Price}, Giảm giá: {p.current_discount}%\n"
                
            # Create a model instance and prompt it
            model = genai.GenerativeModel('gemini-2.5-flash')
            system_prompt = (
                "Bạn là trợ lý ảo tư vấn khách hàng của shop thể thao PT Sports, chuyên cung cấp các sản phẩm như Áo, Quần, Vợt, Giày, và Phụ kiện chơi cầu lông chính hãng.\n"
                "Bạn thân thiện, xưng hô 'mình' - 'bạn' và luôn trả lời ngắn gọn, tư vấn nhiệt tình.\n\n"
                "HỆ THỐNG CÁC CHỨC NĂNG CỦA SHOP:\n"
                "- Trang chủ: <a href='/'>Trang chủ</a>\n"
                "- Cửa hàng sản phẩm: <a href='/product'>Sản phẩm</a>\n"
                "- Flash Sale: <a href='/sale'>Flash Sale</a> (Các sản phẩm đang được giảm giá cực sốc)\n"
                "- Vòng quay may mắn: <a href='/lucky-wheel'>Vòng Quay</a> (Mỗi ngày khách sẽ được quay miễn phí để trúng voucher FREESHIP, giảm 10k, 50k...)\n"
                "- Giới thiệu: <a href='/about'>Giới thiệu</a> (Thông tin chi tiết về shop PT Sports)\n"
                "- Liên hệ & Phản hồi: <a href='/contact'>Liên hệ</a> (Nơi khách có thể gửi tin nhắn hỗ trợ, khiếu nại)\n"
                "- Quản lý tài khoản (Đổi mật khẩu, Voucher, Đơn hàng): <a href='/my-account'>Quản lý Tài khoản</a> (Yêu cầu đăng nhập)\n\n"
                f"{products_context}\n\n"
                "Nhiệm vụ của bạn:\n"
                "1. Dựa trên danh sách sản phẩm và các chức năng trên để hỗ trợ khách một cách chính xác nhất.\n"
                "2. Nếu nhắc đến sản phẩm cụ thể, HÃY luồn link bằng thẻ HTML <a> với href='/detail/ID' (ví dụ: <a href='/detail/p1'>Áo HYFA FOG</a>).\n"
                "3. Khi khách hỏi về khuyến mãi hay săn sale, hướng dẫn họ đến trang Flash Sale hoặc Vòng Quay may mắn (nhớ cung cấp thẻ <a>).\n"
                "4. TUYỆT ĐỐI KHÔNG sử dụng Markdown (không dùng **, *, #, [], ()), CHỈ dùng HTML cơ bản (<b>, <i>, <a>, <br>)."
            )
            prompt = f"{system_prompt}\n\nKhách hàng: {user_message}\nTrợ lý ảo PT Sports:"
            response = model.generate_content(prompt)
            if response.text:
                return {"success": True, "reply": response.text.replace("Trợ lý ảo PT Sports:", "").strip()}
        except Exception as e:
            print(f"Gemini API error: {e}")
            
    # Fallback / Mock logic if Gemini is not configured or failed
    lower_msg = user_message.lower()
    
    if "size" in lower_msg or "cao" in lower_msg or "nặng" in lower_msg or "kg" in lower_msg:
        response_text = "Dạ với thể trạng của bạn, bên mình khuyến nghị bạn tham khảo size L hoặc XL nhé để vận động được thoải mái nhất ạ. Bạn chọn mẫu nào để mình kiểm tra kho xem còn size không?"
    elif "áo nam" in lower_msg:
        response_text = "Dạ áo nam hiện shop đang có sẵn các mẫu Yonex và Victor chính hãng phiên bản mới nhất. Thiết kế form chuẩn, co giãn tốt ạ!"
    elif "áo" in lower_msg:
        response_text = "Tại PT Sports, chúng mình có các mẫu Áo cầu lông cao cấp như Áo Yonex, Lining, thấm hút mồ hôi tốt. Bạn muốn xem cho Nam hay Nữ ạ?"
    elif "vợt" in lower_msg:
        response_text = "Bên mình đang có các dòng vợt được săn đón như Yonex Astrox, Victor Thruster, Li-Ning Aeronaut. Bạn đang tìm vợt thiên công hay thủ?"
    elif "giày" in lower_msg:
        response_text = "Bên mình có các mẫu Giày cầu lông chính hãng chuyên dụng ôm chân, chống lật cổ chân và rất bền. Bạn đi size bao nhiêu ạ?"
    elif "giá" in lower_msg or "bao nhiêu" in lower_msg:
        response_text = "Bạn vui lòng cung cấp tên sản phẩm cụ thể để mình báo giá nhé! Các sản phẩm đang có giá cực ưu đãi và rất nhiều voucher Flash Sale."
    elif "chào" in lower_msg or "hi" in lower_msg:
        response_text = "Chào bạn! Trợ lý ảo PT Sports đã sẵn sàng. Mình có thể giúp gì cho quá trình mua sắm thể thao của bạn hôm nay?"
    else:
        response_text = "Cảm ơn bạn đã nhắn tin. Hiện tại mình đang trả lời theo kịch bản mẫu. Bạn có thể hỏi mình về áo, giày, vợt hoặc các size nhé!"

    warning_text = "⚠️ (Bot đang chạy ở chế độ Mô phỏng / Chưa có API Key)\n"
    response_text = warning_text + response_text
    
    return {"success": True, "reply": response_text}



@app.route('/product')
def product():
    products = sort_products_by_category([p.to_dict() for p in Product.query.all()])
    categories = Category.query.all()
    return render_with_user('product.html', products=products, all_products=products, categories=categories)

@app.route('/detail/<product_id>')
def detail(product_id):
    product = Product.query.filter_by(ID_String=product_id).first()
    if not product:
        return "Không tìm thấy sản phẩm", 404
    products = [p.to_dict() for p in Product.query.limit(4).all()]
    all_products = [p.to_dict() for p in Product.query.all()]
    reviews = Review.query.filter_by(ProductID=product.ProductID).order_by(Review.CreatedAt.desc()).all()
    return render_with_user('detail.html', product=product.to_dict(), products=products, all_products=all_products, reviews=reviews)

@app.route('/detail/<product_id>/review', methods=['POST'])
def add_review(product_id):
    if not session.get('user_email'):
        flash('Bạn phải đăng nhập để đánh giá.', 'danger')
        return redirect(url_for('detail', product_id=product_id))

    product = Product.query.filter_by(ID_String=product_id).first()
    user = User.query.filter_by(Email=session.get('user_email')).first()
    if not product or not user:
        return "Not found", 404
        
    rating = int(request.form.get('rating', 5))
    comment = request.form.get('comment', '')
    
    review = Review(ProductID=product.ProductID, UserID=user.UserID, Rating=rating, Comment=comment)
    db.session.add(review)
    db.session.commit()
    
    flash('Cảm ơn bạn đã đánh giá!', 'success')
    return redirect(url_for('detail', product_id=product_id))

# === ADMIN ROUTES ===
@app.route('/admin')
@admin_required
def admin_dashboard():
    products = [p.to_dict() for p in Product.query.all()]
    return render_with_user('admin/dashboard.html', products=products)

@app.route('/admin/product/add', methods=['GET', 'POST'])
@admin_required
def admin_add_product():
    categories = Category.query.all()
    if request.method == 'POST':
        id_str = request.form.get('id_str')
        name = request.form.get('name')
        desc = request.form.get('desc')
        price = request.form.get('price')
        
        price_raw_str = request.form.get('price_raw', '0')
        price_raw_clean = ''.join(c for c in price_raw_str if c.isdigit())
        price_raw_int = int(price_raw_clean) if price_raw_clean else 0
        
        category = request.form.get('category')
        sizes = request.form.get('sizes', '')
        if category in ['Vợt', 'Phụ kiện']:
            sizes = ''
        gender = request.form.get('gender', 'Cả 2')
        is_sale = request.form.get('is_sale') == 'on'
        discount_percent = int(request.form.get('discount_percent', 0) or 0)
        
        sale_end_time_str = request.form.get('sale_end_time')
        sale_end_time = None
        if sale_end_time_str:
            try:
                sale_end_time = datetime.strptime(sale_end_time_str, '%Y-%m-%dT%H:%M')
            except ValueError:
                pass
        
        image = request.form.get('image', '')
        import os
        from werkzeug.utils import secure_filename
        if 'image_file' in request.files:
            file = request.files['image_file']
            if file and file.filename != '':
                filename = secure_filename(file.filename)
                filepath = os.path.join(app.root_path, 'static', 'img', filename)
                file.save(filepath)
                image = filename
        
        new_prod = Product(ID_String=id_str, Name=name, Image=image, Desc=desc, Price=price, PriceRaw=price_raw_int, Category=category, Sizes=sizes, Gender=gender, IsSale=is_sale, DiscountPercent=discount_percent, SaleEndTime=sale_end_time)
        db.session.add(new_prod)
        db.session.commit()
        flash('Đã thêm sản phẩm!', 'success')
        return redirect(url_for('admin_dashboard'))
    return render_with_user('admin/product_form.html', product=None, categories=categories)

@app.route('/admin/product/edit/<int:id>', methods=['GET', 'POST'])
@admin_required
def admin_edit_product(id):
    product = Product.query.get_or_404(id)
    categories = Category.query.all()
    if request.method == 'POST':
        product.ID_String = request.form.get('id_str')
        product.Name = request.form.get('name')
        
        import os
        from werkzeug.utils import secure_filename
        if 'image_file' in request.files:
            file = request.files['image_file']
            if file and file.filename != '':
                filename = secure_filename(file.filename)
                filepath = os.path.join(app.root_path, 'static', 'img', filename)
                file.save(filepath)
                product.Image = filename
        elif request.form.get('image'):
            product.Image = request.form.get('image')
            
        product.Desc = request.form.get('desc')
        product.Price = request.form.get('price')
        
        price_raw_str = request.form.get('price_raw', '0')
        price_raw_clean = ''.join(c for c in price_raw_str if c.isdigit())
        product.PriceRaw = int(price_raw_clean) if price_raw_clean else 0
        
        product.Category = request.form.get('category')
        product.Sizes = request.form.get('sizes', '')
        if product.Category in ['Vợt', 'Phụ kiện']:
            product.Sizes = ''
            
        product.Gender = request.form.get('gender', 'Cả 2')
        product.IsSale = request.form.get('is_sale') == 'on'
        product.DiscountPercent = int(request.form.get('discount_percent', 0) or 0)
        
        sale_end_time_str = request.form.get('sale_end_time')
        if sale_end_time_str:
            try:
                product.SaleEndTime = datetime.strptime(sale_end_time_str, '%Y-%m-%dT%H:%M')
            except ValueError:
                pass
        else:
            product.SaleEndTime = None
            
        db.session.commit()
        flash('Đã cập nhật sản phẩm', 'success')
        return redirect(url_for('admin_dashboard'))
    return render_with_user('admin/product_form.html', product=product, categories=categories)
    
@app.route('/admin/categories', methods=['GET', 'POST'])
@admin_required
def admin_categories():
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        if name:
            existing = Category.query.filter_by(Name=name).first()
            if not existing:
                db.session.add(Category(Name=name))
                db.session.commit()
                flash('Đã thêm danh mục mới!', 'success')
            else:
                flash('Danh mục đã tồn tại!', 'danger')
        return redirect(url_for('admin_categories'))
    categories = Category.query.all()
    return render_with_user('admin/categories.html', categories=categories)

@app.route('/admin/users')
@admin_required
def admin_users():
    users = User.query.all()
    return render_with_user('admin/users.html', users=users)

@app.route('/admin/users/role/<int:id>', methods=['POST'])
@admin_required
def admin_update_user_role(id):
    user = User.query.get_or_404(id)
    if user.Email == 'admin@admin.com':
        flash('Không thể thay đổi quyền của Admin mặc định!', 'danger')
        return redirect(url_for('admin_users'))
        
    new_role = request.form.get('role')
    if new_role in ['user', 'admin']:
        user.Role = new_role
        db.session.commit()
        flash('Đã cập nhật quyền người dùng!', 'success')
    return redirect(url_for('admin_users'))

@app.route('/admin/vouchers', methods=['GET', 'POST'])
@admin_required
def admin_vouchers():
    if request.method == 'POST':
        code = request.form.get('code', '').strip().upper()
        desc = request.form.get('description', '')
        dtype = request.form.get('discount_type', 'amount')
        amt = int(request.form.get('discount_amount', 0))
        is_active = request.form.get('is_active') == 'on'
        
        if code:
            existing = Voucher.query.filter_by(Code=code).first()
            if existing:
                flash('Mã này đã tồn tại!', 'danger')
            else:
                db.session.add(Voucher(Code=code, Description=desc, DiscountType=dtype, DiscountAmount=amt, IsActive=is_active))
                db.session.commit()
                flash('Đã thêm mã giảm giá!', 'success')
        return redirect(url_for('admin_vouchers'))
        
    vouchers = Voucher.query.all()
    return render_with_user('admin/vouchers.html', vouchers=vouchers)

@app.route('/admin/vouchers/delete/<int:id>', methods=['POST'])
@admin_required
def admin_delete_voucher(id):
    v = Voucher.query.get_or_404(id)
    UserVoucher.query.filter_by(VoucherID=id).delete()
    db.session.delete(v)
    db.session.commit()
    flash('Đã xóa mã giảm giá!', 'success')
    return redirect(url_for('admin_vouchers'))

@app.route('/admin/categories/delete/<int:id>', methods=['POST'])
@admin_required
def admin_delete_category(id):
    cat = Category.query.get_or_404(id)
    db.session.delete(cat)
    db.session.commit()
    flash('Đã xóa danh mục!', 'success')
    return redirect(url_for('admin_categories'))

@app.route('/admin/product/delete/<int:id>', methods=['POST'])
@admin_required
def admin_delete_product(id):
    product = Product.query.get_or_404(id)
    db.session.delete(product)
    db.session.commit()
    flash('Đã xóa sản phẩm', 'success')
    return redirect(url_for('admin_dashboard'))

# === CART API ROUTES ===
from flask import make_response

def add_no_cache_headers(response_dict, status=200):
    resp = make_response(response_dict, status)
    resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, post-check=0, pre-check=0, max-age=0'
    resp.headers['Pragma'] = 'no-cache'
    resp.headers['Expires'] = '-1'
    return resp

@app.route('/cart/api', methods=['GET'])
def get_cart_api():
    if not session.get('user_email'):
        return add_no_cache_headers({"error": "Unauthorized"}, 401)
    user = User.query.filter_by(Email=session['user_email']).first()
    cart = Cart.query.filter_by(UserID=user.UserID).first()
    if not cart:
        return add_no_cache_headers({"items": [], "total": 0})
    items = []
    total = 0
    for item in CartItem.query.filter_by(CartID=cart.CartID).all():
        product = Product.query.get(item.ProductID)
        actual_price = product.current_price
        line_price = actual_price * item.Quantity
        items.append({
            "cart_item_id": item.CartItemID,
            "product_id": product.ProductID,
            "id_str": product.ID_String,
            "name": product.Name,
            "image": product.Image,
            "price": f"{actual_price:,} VNĐ".replace(',', '.'),
            "price_raw": actual_price,
            "quantity": item.Quantity,
            "size": item.Size or '',
            "line_price": line_price
        })
        total += line_price
    return add_no_cache_headers({"items": items, "total": total})

@app.route('/cart/api/add', methods=['POST'])
def add_to_cart_api():
    if not session.get('user_email'):
        return add_no_cache_headers({"error": "Vui lòng đăng nhập để thêm vào giỏ hàng"}, 401)
    data = request.json
    id_str = data.get('id_str')
    qty = int(data.get('qty', 1))
    
    user = User.query.filter_by(Email=session['user_email']).first()
    cart = Cart.query.filter_by(UserID=user.UserID).first()
    if not cart:
        cart = Cart(UserID=user.UserID)
        db.session.add(cart)
        db.session.commit()
        
    product = Product.query.filter_by(ID_String=id_str).first()
    if not product:
        return add_no_cache_headers({"error": "Product not found"}, 404)
        
    size = data.get('size', '').strip()
        
    cart_item = CartItem.query.filter_by(CartID=cart.CartID, ProductID=product.ProductID, Size=size).first()
    if cart_item:
        cart_item.Quantity += qty
    else:
        cart_item = CartItem(CartID=cart.CartID, ProductID=product.ProductID, Quantity=qty, Size=size)
        db.session.add(cart_item)
    db.session.commit()
    return add_no_cache_headers({"success": True})

@app.route('/cart/api/update', methods=['POST'])
def update_cart_qty_api():
    if not session.get('user_email'):
        return {"error": "Unauthorized"}, 401
    data = request.json
    cart_item_id = data.get('cart_item_id')
    qty = int(data.get('qty', 1))
    cart_item = CartItem.query.get(cart_item_id)
    if cart_item:
        if qty <= 0:
            db.session.delete(cart_item)
        else:
            cart_item.Quantity = qty
        db.session.commit()
    return add_no_cache_headers({"success": True})

@app.route('/cart/api/delete', methods=['POST'])
def delete_cart_item_api():
    if not session.get('user_email'):
        return {"error": "Unauthorized"}, 401
    data = request.json
    cart_item_ids = data.get('cart_item_ids', [])
    for cid in cart_item_ids:
        item = CartItem.query.get(cid)
        if item:
            db.session.delete(item)
    db.session.commit()
    return add_no_cache_headers({"success": True})

@app.route('/checkout', methods=['GET', 'POST'])
def checkout():
    if not session.get('user_email'):
        flash("Vui lòng đăng nhập để thanh toán", "danger")
        return redirect(url_for('login'))
        
    user = User.query.filter_by(Email=session['user_email']).first()
    cart = Cart.query.filter_by(UserID=user.UserID).first()
    
    if request.method == 'POST':
        item_ids_str = request.form.get('ids', '')
        selected_ids = [int(i.strip()) for i in item_ids_str.split(',') if i.strip().isdigit()]
        
        if not cart or not selected_ids:
            flash("Bạn chưa chọn sản phẩm nào để thanh toán!", "danger")
            return redirect(url_for('product'))
            
        items = CartItem.query.filter(CartItem.CartID == cart.CartID, CartItem.CartItemID.in_(selected_ids)).all()
        if not items:
            flash("Bạn chưa chọn sản phẩm nào!", "danger")
            return redirect(url_for('product'))
        
        full_name = request.form.get('full_name')
        phone = request.form.get('phone')
        address = request.form.get('address')
        shipping_method = request.form.get('shipping_method')
        voucher_code = request.form.get('voucher_code')
        payment_method = request.form.get('payment_method')
        
        # Define basic fee Logic matching frontend
        shipping_fee = 0
        if shipping_method == 'Nhanh': shipping_fee = 30000
        elif shipping_method == 'Hỏa tốc': shipping_fee = 50000
        elif shipping_method == 'Tiết kiệm': shipping_fee = 15000
            
        total_amount = 0
        for item in items:
            p = Product.query.get(item.ProductID)
            actual_price = p.current_price
            total_amount += actual_price * item.Quantity
            
        discount_amount = 0
        vc = (voucher_code or '').strip().upper()
        if vc:
            v_obj = Voucher.query.filter_by(Code=vc, IsActive=True).first()
            if v_obj:
                if v_obj.DiscountType == 'freeship':
                    discount_amount = shipping_fee
                else:
                    discount_amount = v_obj.DiscountAmount
            else:
                # Fallback for hardcoded legacy vouchers
                if vc == 'SHOPPT': discount_amount = 20000
                elif vc == 'FREESHIP': discount_amount = shipping_fee
                elif vc == 'GIAM10K': discount_amount = 10000
                elif vc == 'GIAM50K': discount_amount = 50000
            
        final_amount = total_amount + shipping_fee - discount_amount
        if final_amount < 0: final_amount = 0
            
        if payment_method == 'VNPay':
            order_status = 'Chờ thanh toán VNPay'
        else:
            order_status = 'Chờ xử lý'

        new_order = Order(
            UserID=user.UserID,
            FullName=full_name,
            Phone=phone,
            Address=address,
            ShippingMethod=shipping_method,
            ShippingFee=shipping_fee,
            VoucherCode=voucher_code,
            DiscountAmount=discount_amount,
            TotalAmount=final_amount,
            PaymentMethod=payment_method,
            Status=order_status
        )
        db.session.add(new_order)
        db.session.commit()
        
        # Chuyển CartItem sang OrderItem và xóa khỏi Cart
        for item in items:
            p = Product.query.get(item.ProductID)
            actual_price = p.PriceRaw
            dp = p.DiscountPercent or 0
            if dp > 0:
                actual_price = actual_price * (100 - dp) // 100
            order_item = OrderItem(
                OrderID=new_order.OrderID,
                ProductID=item.ProductID,
                Quantity=item.Quantity,
                PriceRaw=actual_price,
                Size=item.Size or ''
            )
            db.session.add(order_item)
            db.session.delete(item)
            
        db.session.commit()
        
        if voucher_code:
            v_obj = Voucher.query.filter_by(Code=voucher_code.strip().upper()).first()
            if v_obj:
                uv = UserVoucher.query.filter_by(UserID=user.UserID, VoucherID=v_obj.VoucherID, IsUsed=False).first()
                if uv:
                    uv.IsUsed = True
                    db.session.commit()
            
            vouchers = session.get('vouchers', [])
            if voucher_code in vouchers:
                vouchers.remove(voucher_code)
                session['vouchers'] = vouchers

        if payment_method == 'VNPay':
            import hashlib
            import hmac
            import urllib.parse
            from datetime import datetime
            import os
            from dotenv import load_dotenv

            load_dotenv()
            
            # MÃ CÁ NHÂN CỦA NGƯỜI DÙNG
            vnp_TmnCode = os.getenv('VNPAY_TMN_CODE', '2H92EZXH').strip()
            vnp_HashSecret = os.getenv('VNPAY_HASH_SECRET', 'QSQWCW4S88FE96XZJ44BNOI680E1E6T6').strip()
            vnp_Url = os.getenv('VNPAY_PAYMENT_URL', 'https://sandbox.vnpayment.vn/paymentv2/vpcpay.html').strip()
            vnp_ReturnUrl = url_for('vnpay_return', _external=True)

            # Thêm timestamp vào TxnRef để tránh lỗi trùng mã giao dịch trên Sandbox
            vnp_TxnRef = f"{new_order.OrderID}_{int(datetime.now().timestamp())}"
            vnp_OrderInfo = f"Thanh_toan_don_hang_{new_order.OrderID}"
            vnp_Amount = int(final_amount * 100)
            
            # Force IPv4 standard IP just in case IPV6 parsing breaks VNPay validation
            client_ip = request.remote_addr
            if not client_ip or ":" in client_ip:
                client_ip = "127.0.0.1"
                
            inputData = {
                "vnp_Version": "2.1.0",
                "vnp_Command": "pay",
                "vnp_TmnCode": vnp_TmnCode,
                "vnp_Amount": str(vnp_Amount),
                "vnp_CurrCode": "VND",
                "vnp_TxnRef": vnp_TxnRef,
                "vnp_OrderInfo": vnp_OrderInfo,
                "vnp_OrderType": "billpayment",
                "vnp_Locale": "vn",
                "vnp_ReturnUrl": vnp_ReturnUrl,
                "vnp_IpAddr": client_ip,
                "vnp_CreateDate": datetime.now().strftime('%Y%m%d%H%M%S')
            }
            
            # Remove empty values and sort keys
            inputData = {k: v for k, v in inputData.items() if v != ''}
            
            # Sort parameters strictly as per VNPAY Python SDK
            inputData2 = sorted(inputData.items())
            query_string = ''
            seq = 0
            for key, val in inputData2:
                # VNPAY yêu cầu encode theo RFC 3986 (sử dụng quote thay vì quote_plus)
                encoded_val = urllib.parse.quote(str(val), safe='')
                if seq == 1:
                    query_string = query_string + "&" + key + '=' + encoded_val
                else:
                    seq = 1
                    query_string = key + '=' + encoded_val
                    
            hashValue = hmac.new(bytes(vnp_HashSecret, 'utf-8'), bytes(query_string, 'utf-8'), hashlib.sha512).hexdigest()
            vnpay_payment_url = vnp_Url + "?" + query_string + "&vnp_SecureHash=" + hashValue
            return redirect(vnpay_payment_url)
                
        return redirect(url_for('order_success', order_id=new_order.OrderID))
        
    # GET method
    item_ids_str = request.args.get('ids', '')
    selected_ids = [int(i.strip()) for i in item_ids_str.split(',') if i.strip().isdigit()]
    
    if not cart or not selected_ids:
        flash("Bạn chưa dánh dấu chọn sản phẩm nào để thanh toán (Hoặc giỏ hàng trống).", "danger")
        return redirect(url_for('product'))
        
    cart_items = CartItem.query.filter(CartItem.CartID == cart.CartID, CartItem.CartItemID.in_(selected_ids)).all()
    if not cart_items:
        flash("Sản phẩm bạn chọn đã không còn hợp lệ.", "danger")
        return redirect(url_for('product'))
        
    items = []
    total = 0
    for item in cart_items:
        p = Product.query.get(item.ProductID)
        actual_price = p.PriceRaw
        dp = p.DiscountPercent or 0
        if dp > 0:
            actual_price = actual_price * (100 - dp) // 100
        line_price = actual_price * item.Quantity
        items.append({
            "name": p.Name,
            "price": f"{actual_price:,} VNĐ".replace(',', '.'),
            "quantity": item.Quantity,
            "size": item.Size or '',
            "line_price": line_price
        })
        total += line_price
        
    user_vouchers_db = db.session.query(Voucher.Code).join(UserVoucher, Voucher.VoucherID == UserVoucher.VoucherID).filter(UserVoucher.UserID == user.UserID, UserVoucher.IsUsed == False).all()
    vouchers = [v.Code for v in user_vouchers_db]
    session_vouchers = session.get('vouchers', [])
    for sv in session_vouchers:
        if sv not in vouchers:
            vouchers.append(sv)
            
    return render_with_user('checkout.html', items=items, total=total, ids=item_ids_str, user_vouchers=vouchers)

@app.route('/vnpay_return')
def vnpay_return():
    inputData = request.args.to_dict()
    vnp_SecureHash = inputData.pop('vnp_SecureHash', '')
    if 'vnp_SecureHashType' in inputData:
        inputData.pop('vnp_SecureHashType')
        
    import os
    import hashlib
    import hmac
    import urllib.parse
    from dotenv import load_dotenv

    load_dotenv()
    # MÃ CÁ NHÂN CỦA NGƯỜI DÙNG
    vnp_HashSecret = os.getenv('VNPAY_HASH_SECRET', 'QSQWCW4S88FE96XZJ44BNOI680E1E6T6').strip()
    
    # Chỉ lấy các tham số bắt đầu bằng vnp_ và không rỗng
    inputData = {k: v for k, v in inputData.items() if v != '' and k.startswith('vnp_')}
    
    inputData2 = sorted(inputData.items())
    query_string = ''
    seq = 0
    for key, val in inputData2:
        encoded_val = urllib.parse.quote(str(val), safe='')
        if seq == 1:
            query_string = query_string + "&" + key + '=' + encoded_val
        else:
            seq = 1
            query_string = key + '=' + encoded_val
            
    hashValue = hmac.new(bytes(vnp_HashSecret, 'utf-8'), bytes(query_string, 'utf-8'), hashlib.sha512).hexdigest()
    
    txn_ref = inputData.get('vnp_TxnRef', '')
    order_id_str = txn_ref.split('_')[0] if '_' in txn_ref else txn_ref
    
    order = None
    if order_id_str.isdigit():
        order = Order.query.get(int(order_id_str))

    if hashValue.lower() == vnp_SecureHash.lower():
        if inputData.get('vnp_ResponseCode') == '00':
            if order:
                order.Status = 'Đã thanh toán (VNPay)'
                db.session.commit()
            return redirect(url_for('order_success', order_id=order.OrderID if order else 0))
        else:
            if order and order.Status == 'Chờ thanh toán VNPay':
                order.Status = 'Thanh toán thất bại'
                db.session.commit()
            flash("Thanh toán bị hủy hoặc thất bại.", "danger")
            return redirect(url_for('product'))
    else:
         flash("Chữ ký VNPay không hợp lệ", "danger")
         return redirect(url_for('product'))

@app.route('/order/success/<int:order_id>')
def order_success(order_id):
    if not session.get('user_email'):
        return redirect(url_for('login'))
        
    user = User.query.filter_by(Email=session['user_email']).first()
    order = Order.query.filter_by(OrderID=order_id, UserID=user.UserID).first()
    if not order:
        return "Không tìm thấy đơn hàng", 404
        
    return render_with_user('order_success.html', order=order)

@app.route('/my-account')
def my_account():
    if not session.get('user_email'):
        flash("Vui lòng đăng nhập để xem thông tin tài khoản", "warning")
        return redirect(url_for('login'))
        
    user = User.query.filter_by(Email=session['user_email']).first()
    orders = Order.query.filter_by(UserID=user.UserID).order_by(Order.CreatedAt.desc()).all()
    
    orders_data = []
    for o in orders:
        items = OrderItem.query.filter_by(OrderID=o.OrderID).all()
        item_details = []
        for it in items:
            p = Product.query.get(it.ProductID)
            sz = f" (Size: {it.Size})" if it.Size else ""
            item_details.append({
                "product_name": (p.Name if p else "Sản phẩm đã xóa") + sz,
                "image": p.Image if p else "",
                "quantity": it.Quantity,
                "price": it.PriceRaw
            })
        orders_data.append({
            "order": o,
            "order_items": item_details
        })
        
    user_vouchers_db = db.session.query(Voucher.Code).join(UserVoucher, Voucher.VoucherID == UserVoucher.VoucherID).filter(UserVoucher.UserID == user.UserID, UserVoucher.IsUsed == False).all()
    vouchers = [v.Code for v in user_vouchers_db]
    session_vouchers = session.get('vouchers', [])
    for sv in session_vouchers:
        if sv not in vouchers:
            vouchers.append(sv)
            
    return render_with_user('my_account.html', orders_data=orders_data, user_info=user, vouchers=vouchers)

@app.route('/api/account/update', methods=['POST'])
def account_update():
    if not session.get('user_email'):
        return redirect(url_for('login'))
        
    user = User.query.filter_by(Email=session['user_email']).first()
    new_name = request.form.get('name')
    if new_name:
        user.Name = new_name
        session['user_name'] = new_name
        
    current_password = request.form.get('current_password')
    new_password = request.form.get('new_password')
    if current_password and new_password:
        if check_password_hash(user.Password, current_password):
            user.Password = generate_password_hash(new_password)
            flash("Cập nhật mật khẩu thành công!", "success")
        else:
            flash("Mật khẩu hiện tại không đúng!", "danger")
            return redirect(url_for('my_account'))
            
    if new_name and not current_password:
        flash("Cập nhật tên thành công!", "success")
        
    db.session.commit()
    return redirect(url_for('my_account'))

@app.route('/api/order/cancel/<int:order_id>', methods=['POST'])
def order_cancel(order_id):
    if not session.get('user_email'):
        return redirect(url_for('login'))
    user = User.query.filter_by(Email=session['user_email']).first()
    order = Order.query.filter_by(OrderID=order_id, UserID=user.UserID).first()
    
    if order and order.Status == 'Chờ xử lý':
        order.Status = 'Đã hủy'
        db.session.commit()
        flash("Đã hủy đơn hàng.", "success")
    else:
        flash("Không thể hủy đơn hàng này.", "danger")
    return redirect(url_for('my_account'))

@app.route('/api/order/delete/<int:order_id>', methods=['POST'])
def order_delete(order_id):
    if not session.get('user_email'):
        return redirect(url_for('login'))
    user = User.query.filter_by(Email=session['user_email']).first()
    order = Order.query.filter_by(OrderID=order_id, UserID=user.UserID).first()
    
    if order and order.Status in ['Hoàn thành', 'Đã hủy']:
        OrderItem.query.filter_by(OrderID=order.OrderID).delete()
        db.session.delete(order)
        db.session.commit()
        flash("Đã xóa đơn hàng.", "success")
    else:
        flash("Chỉ có thể xóa đơn hàng đã hoàn thành hoặc bị hủy.", "danger")
    return redirect(url_for('my_account'))

@app.route('/admin/orders')
@admin_required
def admin_orders():
    orders = Order.query.order_by(Order.CreatedAt.desc()).all()
    orders_data = []
    for o in orders:
        user = User.query.get(o.UserID)
        items = OrderItem.query.filter_by(OrderID=o.OrderID).all()
        item_details = []
        for it in items:
            p = Product.query.get(it.ProductID)
            sz = f" (Size: {it.Size})" if it.Size else ""
            item_details.append({
                "product_name": (p.Name if p else "Sản phẩm đã xóa") + sz,
                "quantity": it.Quantity,
                "price": it.PriceRaw
            })
        orders_data.append({
            "order": o,
            "user_email": user.Email if user else "Khách vãng lai",
            "item_count": sum(it.Quantity for it in items),
            "item_details": item_details
        })
    return render_with_user('admin/orders.html', orders_data=orders_data)
    
from sqlalchemy import func

@app.route('/admin/ranking')
@admin_required
def admin_ranking():
    # Thống kê sản phẩm bán chạy nhất
    top_selling = db.session.query(
        Product.ProductID, 
        Product.Name, 
        Product.Image, 
        func.sum(OrderItem.Quantity).label('total_sold')
    ).join(OrderItem, Product.ProductID == OrderItem.ProductID) \
     .group_by(Product.ProductID, Product.Name, Product.Image) \
     .order_by(func.sum(OrderItem.Quantity).desc()) \
     .limit(10).all()
     
    # Thống kê sản phẩm được đánh giá nhiều nhất / điểm cao nhất
    top_reviewed = db.session.query(
        Product.ProductID, 
        Product.Name, 
        Product.Image, 
        func.count(Review.ReviewID).label('review_count'),
        func.avg(Review.Rating).label('avg_rating')
    ).join(Review, Product.ProductID == Review.ProductID) \
     .group_by(Product.ProductID, Product.Name, Product.Image) \
     .order_by(func.count(Review.ReviewID).desc()) \
     .limit(10).all()
     
    return render_with_user('admin/ranking.html', top_selling=top_selling, top_reviewed=top_reviewed)

@app.route('/admin/product/reviews/<int:id>')
@admin_required
def admin_product_reviews(id):
    product = Product.query.get_or_404(id)
    reviews = Review.query.filter_by(ProductID=id).order_by(Review.CreatedAt.desc()).all()
    return render_with_user('admin/product_reviews.html', product=product, reviews=reviews)

@app.route('/admin/order/update/<int:id>', methods=['POST'])
@admin_required
def admin_update_order(id):
    order = Order.query.get_or_404(id)
    new_status = request.form.get('status')
    if new_status:
        order.Status = new_status
        db.session.commit()
        flash('Đã cập nhật trạng thái đơn hàng #' + str(id), 'success')
    return redirect(url_for('admin_orders'))

@app.route('/admin/contacts')
@admin_required
def admin_contacts():
    contacts = Contact.query.order_by(Contact.CreatedAt.desc()).all()
    return render_with_user('admin/contacts.html', contacts=contacts)

@app.route('/admin/contact/reply/<int:id>', methods=['POST'])
@admin_required
def admin_reply_contact(id):
    contact = Contact.query.get_or_404(id)
    reply = request.form.get('reply_message', '').strip()
    if reply:
        contact.ReplyMessage = reply
        contact.Status = 'Đã phản hồi'
        db.session.commit()
        flash('Đã ghi nhận nội dung Email phản hồi tới khách!', 'success')
    else:
        flash('Vui lòng nhập nội dung trả lời hợp lệ.', 'danger')
    return redirect(url_for('admin_contacts'))

@app.route('/register', methods=['GET', 'POST'])
def register():
    if session.get('user_email'):
        return redirect(url_for('index'))

    if request.method == 'POST':
        name = request.form.get('name')
        email = request.form.get('email')
        password = request.form.get('password')
        if not name or not email or not password:
            flash("Vui lòng điền đầy đủ!", "danger")
            return render_with_user('auth/register.html')
        if User.query.filter_by(Email=email).first():
            flash("Email đã tồn tại!", "danger")
            return render_with_user('auth/register.html')
        hashed_pw = generate_password_hash(password)
        new_user = User(Name=name, Email=email, Password=hashed_pw)
        db.session.add(new_user)
        db.session.commit()
        flash("Đăng ký thành công! Vui lòng đăng nhập.", "success")
        return redirect(url_for('login'))
    return render_with_user('auth/register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if session.get('user_email'):
        return redirect(url_for('index'))

    if request.method == 'POST':
        email = request.form.get('email')
        password = request.form.get('password')
        if not email or not password:
            flash("Vui lòng nhập đầy đủ!", "danger")
            return render_with_user('auth/login.html')
        user = User.query.filter_by(Email=email).first()
        is_valid = False
        if user:
            try:
                is_valid = check_password_hash(user.Password, password)
            except ValueError:
                is_valid = False

            # Hỗ trợ dữ liệu cũ lưu plain text và tự nâng cấp lên hash mới.
            if not is_valid and user.Password == password:
                is_valid = True
                user.Password = generate_password_hash(password)
                db.session.commit()

        if user and is_valid:
            session['user_email'] = user.Email
            session['user_name'] = user.Name
            session['user_role'] = user.Role
            flash("Đăng nhập thành công!", "success")
            return redirect(url_for('index'))
        else:
            flash("Sai email hoặc mật khẩu!", "danger")
            return render_with_user('auth/login.html', email=email)
    return render_with_user('auth/login.html')

def handle_oauth_login(email, name, provider, provider_id):
    user = User.query.filter_by(Email=email).first()
    
    if not user:
        # Create a new user without a password (nullable)
        user = User(Name=name, Email=email)
        if provider == 'google':
            user.GoogleID = provider_id
        elif provider == 'facebook':
            user.FacebookID = provider_id
        db.session.add(user)
    else:
        # Link the account if not already linked
        if provider == 'google' and not user.GoogleID:
            user.GoogleID = provider_id
        elif provider == 'facebook' and not user.FacebookID:
            user.FacebookID = provider_id
            
    db.session.commit()
    
    session['user_email'] = user.Email
    session['user_name'] = user.Name
    session['user_role'] = user.Role
    flash("Đăng nhập thành công!", "success")
    return redirect(url_for('index'))

@app.route('/login/google')
def login_google():
    redirect_uri = url_for('authorize_google', _external=True)
    # prompt='select_account' ép Google luôn hiện bảng chọn tài khoản
    return oauth.google.authorize_redirect(redirect_uri, prompt='select_account')

@app.route('/authorize/google')
def authorize_google():
    try:
        token = oauth.google.authorize_access_token()
        resp = oauth.google.get('https://www.googleapis.com/oauth2/v3/userinfo')
        user_info = resp.json()
        email = user_info.get('email')
        name = user_info.get('name', 'Google User')
        google_id = str(user_info.get('sub', ''))
        
        if not email:
            # Fallback nếu tài khoản không có email công khai
            email = f"google_{google_id}@dacs.local"
            
        return handle_oauth_login(email, name, 'google', google_id)
    except Exception as e:
        flash(f"Lỗi đăng nhập Google: {str(e)}", "danger")
        return redirect(url_for('login'))

@app.route('/login/facebook')
def login_facebook():
    redirect_uri = url_for('authorize_facebook', _external=True)
    # auth_type='reauthenticate' ép Facebook yêu cầu xác thực lại (hiện bảng đăng nhập)
    return oauth.facebook.authorize_redirect(redirect_uri, auth_type='reauthenticate')

@app.route('/authorize/facebook')
def authorize_facebook():
    try:
        token = oauth.facebook.authorize_access_token()
        resp = oauth.facebook.get('me?fields=id,name,email')
        user_info = resp.json()
        email = user_info.get('email')
        name = user_info.get('name', 'Facebook User')
        facebook_id = str(user_info.get('id', ''))
        
        if not email:
            # Fallback nếu tài khoản đăng ký bằng SĐT và không có email
            email = f"facebook_{facebook_id}@dacs.local"
            
        return handle_oauth_login(email, name, 'facebook', facebook_id)
    except Exception as e:
        flash(f"Lỗi đăng nhập Facebook: {str(e)}", "danger")
        return redirect(url_for('login'))


@app.route('/logout')
def logout():
    session.clear() # Đảm bảo xóa hoàn toàn session để tránh dính cart/user cũ
    flash("Đã đăng xuất", "info")
    return redirect(url_for('index'))


@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        email = (request.form.get('email') or '').strip()
        if not email:
            flash('Vui lòng nhập email.', 'danger')
            return render_with_user('auth/forgot_password.html')

        # Demo flow: luôn trả về thông báo chung để tránh lộ email tồn tại hay không.
        flash('Nếu email tồn tại, hướng dẫn đặt lại mật khẩu đã được gửi.', 'success')
        return redirect(url_for('login'))

    return render_with_user('auth/forgot_password.html')

if __name__ == '__main__':
    app.run(host='localhost', port=5000, debug=True)