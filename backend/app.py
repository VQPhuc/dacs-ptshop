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
from behavior_tracker import track_behavior, backfill_behaviors_from_orders, get_or_init_session_key
from recommendation import get_homepage_recommendations
from clustering import run_customer_clustering
from knowledge_graph import build_racket_knowledge_graph

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

try:
    import pyodbc
except ImportError:
    pyodbc = None

# Build paths to frontend directory which is outside backend
frontend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'frontend'))
app = Flask(__name__, 
            template_folder=os.path.join(frontend_dir, 'templates'),
            static_folder=os.path.join(frontend_dir, 'static'))
app.secret_key = os.getenv('SECRET_KEY', 'your_secret_key_123')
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
    # 1. Ưu tiên biến môi trường nếu kết nối được
    preferred = os.getenv('DB_SERVER')
    if preferred and pyodbc is not None:
        try:
            conn = pyodbc.connect(
                (
                    'DRIVER={ODBC Driver 17 for SQL Server};'
                    f'SERVER={preferred};'
                    f'DATABASE={database};'
                    'Trusted_Connection=yes;'
                    'TrustServerCertificate=yes;'
                ),
                timeout=2,
            )
            conn.close()
            print(f"[OK] Connected to preferred DB_SERVER: {preferred}")
            return preferred
        except Exception:
            pass
    
    # 2. Danh sách server để thử (dùng raw string r'' cho backslash)
    candidates = [
        r'.\SQLEXPRESS',                 # ✅ SQL Express local
        r'(localdb)\MSSQLLocalDB',       # ✅ SQL Server LocalDB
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

from sqlalchemy import event
from sqlalchemy.engine import Engine

@event.listens_for(Engine, "connect")
def attach_sqlite_dbo(dbapi_connection, connection_record):
    try:
        cursor = dbapi_connection.cursor()
        cursor.execute("ATTACH DATABASE 'dacs.db' AS dbo")
        cursor.close()
    except Exception:
        pass

# === MODEL USER ===
class User(db.Model):
    __tablename__ = 'Users'
    __table_args__ = {'schema': 'dbo'}
    UserID = db.Column(db.Integer, primary_key=True)
    Name = db.Column(db.Unicode(100), nullable=False)
    Email = db.Column(db.String(100), unique=True, nullable=False)
    Password = db.Column(db.String(255), nullable=True)
    Role = db.Column(db.String(20), nullable=False, default='user')
    Phone = db.Column(db.String(50), nullable=True)
    Address = db.Column(db.UnicodeText, nullable=True)
    LastSpinDate = db.Column(db.DateTime, nullable=True)
    GoogleID = db.Column(db.String(255), unique=True, nullable=True)
    FacebookID = db.Column(db.String(255), unique=True, nullable=True)
    ResetToken = db.Column(db.String(100), nullable=True)
    ResetTokenExpiry = db.Column(db.DateTime, nullable=True)
    Points = db.Column(db.Integer, default=0, nullable=True)
    SpinsAvailable = db.Column(db.Integer, default=0, nullable=True)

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
    Brand = db.Column(db.Unicode(100), nullable=True, default='')
    Sizes = db.Column(db.Unicode(255), nullable=True, default='')
    Colors = db.Column(db.Unicode(255), nullable=True, default='')
    AdditionalImages = db.Column(db.Text, nullable=True, default='')
    Gender = db.Column(db.Unicode(20), default='Cả 2')
    IsSale = db.Column(db.Boolean, default=False)
    DiscountPercent = db.Column(db.Integer, default=0, nullable=True)
    SaleEndTime = db.Column(db.DateTime, nullable=True)
    Stock = db.Column(db.Integer, default=100, nullable=True)
    RacketWeight = db.Column(db.Unicode(100), nullable=True)
    RacketBalance = db.Column(db.Unicode(50), nullable=True)
    RacketStiffness = db.Column(db.Unicode(50), nullable=True)
    RacketMaxTension = db.Column(db.Integer, nullable=True)
    size_variants = db.relationship('ProductSize', backref='product', cascade='all, delete-orphan', lazy=True)

    @property
    def id(self):
        return self.ID_String

    @property
    def name(self):
        return self.Name

    @property
    def brand(self):
        return self.Brand or ''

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
            "brand": self.Brand or '',
            "image": self.Image,
            "desc": self.Desc,
            "price": f"{act_price:,} VNĐ".replace(',', '.'),
            "price_raw": act_price,
            "original_price": self.Price,
            "discount_percent": dp,
            "category": self.Category,
            "sizes": self.Sizes,
            "colors": self.Colors,
            "additional_images": self.AdditionalImages,
            "gender": self.Gender,
            "is_sale": cur_sale,
            "sale_end": self.SaleEndTime.isoformat() if (self.SaleEndTime and cur_sale) else None,
            "ProductID": self.ProductID,
            "racket_weight": self.RacketWeight or '',
            "racket_balance": self.RacketBalance or '',
            "racket_stiffness": self.RacketStiffness or '',
            "racket_max_tension": self.RacketMaxTension,
            "stock": self.Stock if self.Stock is not None else 0,
            "sizes_stock": {ps.Size: ps.Stock for ps in self.size_variants} if self.size_variants else {},
            "sizes_data": [{"size": ps.Size, "stock": ps.Stock} for ps in self.size_variants] if self.size_variants else []
        }

# === MODEL PRODUCT SIZE VARIANT ===
class ProductSize(db.Model):
    __tablename__ = 'ProductSizes'
    __table_args__ = {'schema': 'dbo'}
    ProductSizeID = db.Column(db.Integer, primary_key=True)
    ProductID = db.Column(db.Integer, db.ForeignKey('dbo.Products.ProductID'), nullable=False)
    Size = db.Column(db.Unicode(50), nullable=False)
    Stock = db.Column(db.Integer, default=0, nullable=False)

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
    Color = db.Column(db.String(50), nullable=True, default='')
    Product = db.relationship('Product')

# === MODEL CATEGORY ===
class Category(db.Model):
    __tablename__ = 'Categories'
    __table_args__ = {'schema': 'dbo'}
    CategoryID = db.Column(db.Integer, primary_key=True)
    Name = db.Column(db.Unicode(100), unique=True, nullable=False)

# === MODEL BRAND ===
class Brand(db.Model):
    __tablename__ = 'Brands'
    __table_args__ = {'schema': 'dbo'}
    BrandID = db.Column(db.Integer, primary_key=True)
    Name = db.Column(db.Unicode(100), unique=True, nullable=False)
    Description = db.Column(db.UnicodeText, nullable=True)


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
    Color = db.Column(db.String(50), nullable=True, default='')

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
    UsageLimit = db.Column(db.Integer, nullable=True)
    MinOrderValue = db.Column(db.Integer, default=0)
    IsActive = db.Column(db.Boolean, default=True)
    ExpiryDate = db.Column(db.DateTime, nullable=True)
    CreatedAt = db.Column(db.DateTime, default=datetime.utcnow)

class UserVoucher(db.Model):
    __tablename__ = 'UserVouchers'
    __table_args__ = {'schema': 'dbo'}
    UserVoucherID = db.Column(db.Integer, primary_key=True)
    UserID = db.Column(db.Integer, db.ForeignKey('dbo.Users.UserID'), nullable=False)
    VoucherID = db.Column(db.Integer, db.ForeignKey('dbo.Vouchers.VoucherID'), nullable=False)
    IsUsed = db.Column(db.Boolean, default=False)
    CreatedAt = db.Column(db.DateTime, default=datetime.utcnow)

# === MODEL WISHLIST (YÊU THÍCH) ===
class Wishlist(db.Model):
    __tablename__ = 'Wishlist'
    __table_args__ = (
        db.UniqueConstraint('UserID', 'ProductID', name='UQ_Wishlist_User_Product'),
        {'schema': 'dbo'}
    )
    WishlistID = db.Column(db.Integer, primary_key=True)
    UserID = db.Column(db.Integer, db.ForeignKey('dbo.Users.UserID'), nullable=False)
    ProductID = db.Column(db.Integer, db.ForeignKey('dbo.Products.ProductID'), nullable=False)
    CreatedAt = db.Column(db.DateTime, default=datetime.utcnow)
    Product = db.relationship('Product')
    User = db.relationship('User')

# === MODEL RETURN REQUEST (ĐỔI TRẢ) ===
class ReturnRequest(db.Model):
    __tablename__ = 'ReturnRequests'
    __table_args__ = {'schema': 'dbo'}
    ReturnID = db.Column(db.Integer, primary_key=True)
    OrderID = db.Column(db.Integer, db.ForeignKey('dbo.Orders.OrderID'), nullable=False)
    UserID = db.Column(db.Integer, db.ForeignKey('dbo.Users.UserID'), nullable=False)
    ProductID = db.Column(db.Integer, db.ForeignKey('dbo.Products.ProductID'), nullable=True)
    ReturnType = db.Column(db.Unicode(50), default='Đổi hàng') # 'Đổi hàng' hoặc 'Trả hàng hoàn tiền'
    Reason = db.Column(db.UnicodeText, nullable=False)
    ImageEvidence = db.Column(db.String(255), nullable=True)
    Status = db.Column(db.Unicode(50), default='Chờ duyệt') # 'Chờ duyệt', 'Đã duyệt', 'Đã hoàn thành', 'Từ chối'
    AdminNote = db.Column(db.UnicodeText, nullable=True)
    CreatedAt = db.Column(db.DateTime, default=datetime.utcnow)
    UpdatedAt = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    Order = db.relationship('Order')
    User = db.relationship('User')
    Product = db.relationship('Product')

# === MODEL WARRANTY (BẢO HÀNH) ===
class WarrantyCard(db.Model):
    __tablename__ = 'WarrantyCards'
    __table_args__ = {'schema': 'dbo'}
    WarrantyID = db.Column(db.Integer, primary_key=True)
    SerialNumber = db.Column(db.String(100), unique=True, nullable=False)
    OrderID = db.Column(db.Integer, db.ForeignKey('dbo.Orders.OrderID'), nullable=True)
    ProductID = db.Column(db.Integer, db.ForeignKey('dbo.Products.ProductID'), nullable=False)
    UserID = db.Column(db.Integer, db.ForeignKey('dbo.Users.UserID'), nullable=True)
    CustomerName = db.Column(db.Unicode(100), nullable=False)
    CustomerPhone = db.Column(db.String(50), nullable=False)
    StartDate = db.Column(db.DateTime, default=datetime.utcnow)
    EndDate = db.Column(db.DateTime, nullable=False)
    Status = db.Column(db.Unicode(50), default='Còn hiệu lực') # 'Còn hiệu lực', 'Hết hạn', 'Đang xử lý'
    Note = db.Column(db.UnicodeText, nullable=True)
    CreatedAt = db.Column(db.DateTime, default=datetime.utcnow)
    Product = db.relationship('Product')
    Order = db.relationship('Order')
    User = db.relationship('User')
    claims = db.relationship('WarrantyClaim', backref='warranty', cascade='all, delete-orphan', lazy=True)

class WarrantyClaim(db.Model):
    __tablename__ = 'WarrantyClaims'
    __table_args__ = {'schema': 'dbo'}
    ClaimID = db.Column(db.Integer, primary_key=True)
    WarrantyID = db.Column(db.Integer, db.ForeignKey('dbo.WarrantyCards.WarrantyID'), nullable=False)
    IssueDescription = db.Column(db.UnicodeText, nullable=False)
    ImageEvidence = db.Column(db.String(255), nullable=True)
    Status = db.Column(db.Unicode(50), default='Tiếp nhận') # 'Tiếp nhận', 'Đang kiểm tra', 'Đã bảo hành xong', 'Từ chối'
    ResolutionNote = db.Column(db.UnicodeText, nullable=True)
    CreatedAt = db.Column(db.DateTime, default=datetime.utcnow)

# === MODEL STRINGING BOOKING (ĐẶT LỊCH & LỊCH SỬ CĂNG VỢT) ===
class StringingBooking(db.Model):
    __tablename__ = 'StringingBookings'
    __table_args__ = {'schema': 'dbo'}
    BookingID = db.Column(db.Integer, primary_key=True)
    UserID = db.Column(db.Integer, db.ForeignKey('dbo.Users.UserID'), nullable=True)
    CustomerName = db.Column(db.Unicode(100), nullable=False)
    Phone = db.Column(db.String(20), nullable=False)
    RacketName = db.Column(db.Unicode(200), nullable=False)
    StringType = db.Column(db.Unicode(100), nullable=False)
    TensionLBS = db.Column(db.Integer, nullable=False, default=26)
    Knots = db.Column(db.Unicode(50), default='4 nút') # '4 nút', '2 nút'
    BookingDate = db.Column(db.String(50), nullable=False) # YYYY-MM-DD
    BookingTime = db.Column(db.String(50), nullable=False) # Khung giờ
    Price = db.Column(db.Integer, default=0)
    Note = db.Column(db.UnicodeText, nullable=True)
    Status = db.Column(db.Unicode(50), default='Chờ xác nhận') # 'Chờ xác nhận', 'Đã tiếp nhận', 'Đang căng', 'Hoàn thành', 'Đã hủy'
    TechnicianNote = db.Column(db.UnicodeText, nullable=True)
    CreatedAt = db.Column(db.DateTime, default=datetime.utcnow)
    User = db.relationship('User')

# === MODEL COMBO SẢN PHẨM ===
class Combo(db.Model):
    __tablename__ = 'Combos'
    __table_args__ = {'schema': 'dbo'}
    ComboID = db.Column(db.Integer, primary_key=True)
    Name = db.Column(db.Unicode(200), nullable=False)
    Description = db.Column(db.UnicodeText, nullable=True)
    Image = db.Column(db.String(255), nullable=True)
    ComboPrice = db.Column(db.Integer, nullable=False)
    OriginalTotalPrice = db.Column(db.Integer, nullable=False, default=0)
    IsActive = db.Column(db.Boolean, default=True)
    CreatedAt = db.Column(db.DateTime, default=datetime.utcnow)
    items = db.relationship('ComboItem', backref='combo', cascade='all, delete-orphan', lazy=True)

class ComboItem(db.Model):
    __tablename__ = 'ComboItems'
    __table_args__ = {'schema': 'dbo'}
    ComboItemID = db.Column(db.Integer, primary_key=True)
    ComboID = db.Column(db.Integer, db.ForeignKey('dbo.Combos.ComboID'), nullable=False)
    ProductID = db.Column(db.Integer, db.ForeignKey('dbo.Products.ProductID'), nullable=False)
    Quantity = db.Column(db.Integer, default=1, nullable=False)
    Product = db.relationship('Product')

# === MODEL USER BEHAVIORS (PHÂN TÍCH HÀNH VI NGƯỜI CHƠI) ===
class UserBehavior(db.Model):
    __tablename__ = 'UserBehaviors'
    __table_args__ = {'schema': 'dbo'}
    BehaviorID = db.Column(db.Integer, primary_key=True)
    UserID = db.Column(db.Integer, db.ForeignKey('dbo.Users.UserID'), nullable=True)
    SessionKey = db.Column(db.String(100), nullable=True)
    ProductID = db.Column(db.Integer, db.ForeignKey('dbo.Products.ProductID'), nullable=True)
    ActionType = db.Column(db.String(30), nullable=False) # 'view', 'search', 'filter', 'add_to_cart', 'purchase'
    MetaInfo = db.Column(db.Unicode(255), nullable=True)
    CreatedAt = db.Column(db.DateTime, default=datetime.utcnow)
    Product = db.relationship('Product')
    User = db.relationship('User')


def ensure_schema_updates():
    if db.engine.dialect.name == 'mssql':
        try:
            db.session.execute(text("IF NOT EXISTS(SELECT * FROM sys.columns WHERE Name = N'Role' AND Object_ID = Object_ID(N'dbo.Users')) BEGIN ALTER TABLE dbo.Users ADD Role VARCHAR(20) DEFAULT 'user' NOT NULL; END"))
            db.session.execute(text("IF NOT EXISTS(SELECT * FROM sys.columns WHERE Name = N'Sizes' AND Object_ID = Object_ID(N'dbo.Products')) BEGIN ALTER TABLE dbo.Products ADD Sizes NVARCHAR(255) DEFAULT '' NULL; END"))
            db.session.execute(text("IF NOT EXISTS(SELECT * FROM sys.columns WHERE Name = N'Colors' AND Object_ID = Object_ID(N'dbo.Products')) BEGIN ALTER TABLE dbo.Products ADD Colors NVARCHAR(255) DEFAULT '' NULL; END"))
            db.session.execute(text("IF NOT EXISTS(SELECT * FROM sys.columns WHERE Name = N'AdditionalImages' AND Object_ID = Object_ID(N'dbo.Products')) BEGIN ALTER TABLE dbo.Products ADD AdditionalImages TEXT NULL; END"))
            db.session.execute(text("IF NOT EXISTS(SELECT * FROM sys.columns WHERE Name = N'Gender' AND Object_ID = Object_ID(N'dbo.Products')) BEGIN ALTER TABLE dbo.Products ADD Gender NVARCHAR(20) DEFAULT N'Cả 2' NULL; END"))
            db.session.execute(text("IF NOT EXISTS(SELECT * FROM sys.columns WHERE Name = N'IsSale' AND Object_ID = Object_ID(N'dbo.Products')) BEGIN ALTER TABLE dbo.Products ADD IsSale BIT DEFAULT 0 NULL; END"))
            db.session.execute(text("IF NOT EXISTS(SELECT * FROM sys.columns WHERE Name = N'FullName' AND Object_ID = Object_ID(N'dbo.Orders')) BEGIN ALTER TABLE dbo.Orders ADD FullName NVARCHAR(255) NULL, Phone VARCHAR(50) NULL, Address NVARCHAR(MAX) NULL, ShippingMethod NVARCHAR(50) NULL, ShippingFee INT DEFAULT 0 NULL, VoucherCode VARCHAR(50) NULL, DiscountAmount INT DEFAULT 0 NULL; END"))
            db.session.execute(text("UPDATE dbo.Products SET Price = REPLACE(Price, N'₫', N'VNĐ') WHERE Price LIKE N'%₫%'"))
            db.session.execute(text("IF NOT EXISTS(SELECT * FROM sys.columns WHERE Name = N'Size' AND Object_ID = Object_ID(N'dbo.CartItems')) BEGIN ALTER TABLE dbo.CartItems ADD Size NVARCHAR(50) DEFAULT '' NULL; END"))
            db.session.execute(text("IF NOT EXISTS(SELECT * FROM sys.columns WHERE Name = N'Color' AND Object_ID = Object_ID(N'dbo.CartItems')) BEGIN ALTER TABLE dbo.CartItems ADD Color NVARCHAR(50) DEFAULT '' NULL; END"))
            db.session.execute(text("IF NOT EXISTS(SELECT * FROM sys.columns WHERE Name = N'Size' AND Object_ID = Object_ID(N'dbo.OrderItems')) BEGIN ALTER TABLE dbo.OrderItems ADD Size NVARCHAR(50) DEFAULT '' NULL; END"))
            db.session.execute(text("IF NOT EXISTS(SELECT * FROM sys.columns WHERE Name = N'Color' AND Object_ID = Object_ID(N'dbo.OrderItems')) BEGIN ALTER TABLE dbo.OrderItems ADD Color NVARCHAR(50) DEFAULT '' NULL; END"))
            db.session.execute(text("IF NOT EXISTS(SELECT * FROM sys.columns WHERE Name = N'Stock' AND Object_ID = Object_ID(N'dbo.Products')) BEGIN ALTER TABLE dbo.Products ADD Stock INT DEFAULT 100 NULL; END"))
            db.session.execute(text("IF NOT EXISTS(SELECT * FROM sys.columns WHERE Name = N'ResetToken' AND Object_ID = Object_ID(N'dbo.Users')) BEGIN ALTER TABLE dbo.Users ADD ResetToken VARCHAR(100) NULL, ResetTokenExpiry DATETIME NULL; END"))
            db.session.execute(text("IF NOT EXISTS(SELECT * FROM sys.columns WHERE Name = N'Phone' AND Object_ID = Object_ID(N'dbo.Users')) BEGIN ALTER TABLE dbo.Users ADD Phone VARCHAR(50) NULL, Address NVARCHAR(MAX) NULL; END"))
            db.session.execute(text("IF NOT EXISTS(SELECT * FROM sys.columns WHERE Name = N'UsageLimit' AND Object_ID = Object_ID(N'dbo.Vouchers')) BEGIN ALTER TABLE dbo.Vouchers ADD UsageLimit INT NULL, MinOrderValue INT DEFAULT 0 NULL; END"))
            db.session.execute(text("IF NOT EXISTS(SELECT * FROM sys.columns WHERE Name = N'Points' AND Object_ID = Object_ID(N'dbo.Users')) BEGIN ALTER TABLE dbo.Users ADD Points INT DEFAULT 0 NULL, SpinsAvailable INT DEFAULT 0 NULL; END"))
            db.session.execute(text("IF NOT EXISTS(SELECT * FROM sys.columns WHERE Name = N'ExpiryDate' AND Object_ID = Object_ID(N'dbo.Vouchers')) BEGIN ALTER TABLE dbo.Vouchers ADD ExpiryDate DATETIME NULL; END"))
            db.session.execute(text("IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'Brands') BEGIN CREATE TABLE dbo.Brands (BrandID INT IDENTITY(1,1) PRIMARY KEY, Name NVARCHAR(100) NOT NULL UNIQUE, Description NVARCHAR(MAX) NULL); END"))
            db.session.execute(text("IF NOT EXISTS(SELECT * FROM sys.columns WHERE Name = N'Brand' AND Object_ID = Object_ID(N'dbo.Products')) BEGIN ALTER TABLE dbo.Products ADD Brand NVARCHAR(100) DEFAULT N'' NULL; END"))
            db.session.execute(text("IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'ProductSizes') BEGIN CREATE TABLE dbo.ProductSizes (ProductSizeID INT IDENTITY(1,1) PRIMARY KEY, ProductID INT NOT NULL FOREIGN KEY REFERENCES dbo.Products(ProductID) ON DELETE CASCADE, Size NVARCHAR(50) NOT NULL, Stock INT NOT NULL DEFAULT 0, CONSTRAINT UQ_Product_Size UNIQUE (ProductID, Size)); END"))
            db.session.execute(text("UPDATE dbo.Products SET Stock = 100 WHERE Stock IS NULL"))
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            
        try:
            db.session.execute(text("""
                DECLARE @ConstraintName nvarchar(200)
                SELECT @ConstraintName = Name FROM sys.default_constraints WHERE parent_object_id = OBJECT_ID('dbo.Products') AND parent_column_id = (SELECT column_id FROM sys.columns WHERE name = 'Colors' AND object_id = OBJECT_ID('dbo.Products'))
                IF @ConstraintName IS NOT NULL EXEC('ALTER TABLE dbo.Products DROP CONSTRAINT ' + @ConstraintName)
                IF EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = 'Products' AND COLUMN_NAME = 'Colors' AND DATA_TYPE = 'varchar')
                BEGIN
                    ALTER TABLE dbo.Products ALTER COLUMN Colors NVARCHAR(255)
                    ALTER TABLE dbo.Products ADD CONSTRAINT DF_Products_Colors DEFAULT '' FOR Colors
                END
            """))
            db.session.execute(text("""
                DECLARE @ConstraintName nvarchar(200)
                SELECT @ConstraintName = Name FROM sys.default_constraints WHERE parent_object_id = OBJECT_ID('dbo.Products') AND parent_column_id = (SELECT column_id FROM sys.columns WHERE name = 'Sizes' AND object_id = OBJECT_ID('dbo.Products'))
                IF @ConstraintName IS NOT NULL EXEC('ALTER TABLE dbo.Products DROP CONSTRAINT ' + @ConstraintName)
                IF EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = 'Products' AND COLUMN_NAME = 'Sizes' AND DATA_TYPE = 'varchar')
                BEGIN
                    ALTER TABLE dbo.Products ALTER COLUMN Sizes NVARCHAR(255)
                    ALTER TABLE dbo.Products ADD CONSTRAINT DF_Products_Sizes DEFAULT '' FOR Sizes
                END
            """))
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            print("Error altering column encoding:", e)
            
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
            db.session.execute(text("IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.Vouchers') AND type in (N'U')) BEGIN CREATE TABLE dbo.Vouchers (VoucherID INT IDENTITY(1,1) PRIMARY KEY, Code VARCHAR(50) NOT NULL UNIQUE, Description NVARCHAR(255) NULL, DiscountAmount INT DEFAULT 0, DiscountType VARCHAR(20) DEFAULT 'amount', UsageLimit INT NULL, MinOrderValue INT DEFAULT 0 NULL, IsActive BIT DEFAULT 1, CreatedAt DATETIME DEFAULT GETDATE()); END"))
            db.session.execute(text("IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.UserVouchers') AND type in (N'U')) BEGIN CREATE TABLE dbo.UserVouchers (UserVoucherID INT IDENTITY(1,1) PRIMARY KEY, UserID INT NOT NULL, VoucherID INT NOT NULL, IsUsed BIT DEFAULT 0, CreatedAt DATETIME DEFAULT GETDATE(), FOREIGN KEY (UserID) REFERENCES dbo.Users(UserID), FOREIGN KEY (VoucherID) REFERENCES dbo.Vouchers(VoucherID)); END"))
            db.session.execute(text("IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'Wishlist') BEGIN CREATE TABLE dbo.Wishlist (WishlistID INT IDENTITY(1,1) PRIMARY KEY, UserID INT NOT NULL FOREIGN KEY REFERENCES dbo.Users(UserID) ON DELETE CASCADE, ProductID INT NOT NULL FOREIGN KEY REFERENCES dbo.Products(ProductID) ON DELETE CASCADE, CreatedAt DATETIME DEFAULT GETDATE(), CONSTRAINT UQ_Wishlist_User_Product UNIQUE (UserID, ProductID)); END"))
            db.session.execute(text("IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'ReturnRequests') BEGIN CREATE TABLE dbo.ReturnRequests (ReturnID INT IDENTITY(1,1) PRIMARY KEY, OrderID INT NOT NULL FOREIGN KEY REFERENCES dbo.Orders(OrderID) ON DELETE CASCADE, UserID INT NOT NULL FOREIGN KEY REFERENCES dbo.Users(UserID), ProductID INT NULL FOREIGN KEY REFERENCES dbo.Products(ProductID), ReturnType NVARCHAR(50) DEFAULT N'Đổi hàng', Reason NVARCHAR(MAX) NOT NULL, ImageEvidence NVARCHAR(255) NULL, Status NVARCHAR(50) DEFAULT N'Chờ duyệt', AdminNote NVARCHAR(MAX) NULL, CreatedAt DATETIME DEFAULT GETDATE(), UpdatedAt DATETIME DEFAULT GETDATE()); END"))
            db.session.execute(text("IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'WarrantyCards') BEGIN CREATE TABLE dbo.WarrantyCards (WarrantyID INT IDENTITY(1,1) PRIMARY KEY, SerialNumber VARCHAR(100) NOT NULL UNIQUE, OrderID INT NULL FOREIGN KEY REFERENCES dbo.Orders(OrderID), ProductID INT NOT NULL FOREIGN KEY REFERENCES dbo.Products(ProductID), UserID INT NULL FOREIGN KEY REFERENCES dbo.Users(UserID), CustomerName NVARCHAR(100) NOT NULL, CustomerPhone VARCHAR(50) NOT NULL, StartDate DATETIME DEFAULT GETDATE(), EndDate DATETIME NOT NULL, Status NVARCHAR(50) DEFAULT N'Còn hiệu lực', Note NVARCHAR(MAX) NULL, CreatedAt DATETIME DEFAULT GETDATE()); END"))
            db.session.execute(text("IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'WarrantyClaims') BEGIN CREATE TABLE dbo.WarrantyClaims (ClaimID INT IDENTITY(1,1) PRIMARY KEY, WarrantyID INT NOT NULL FOREIGN KEY REFERENCES dbo.WarrantyCards(WarrantyID) ON DELETE CASCADE, IssueDescription NVARCHAR(MAX) NOT NULL, ImageEvidence NVARCHAR(255) NULL, Status NVARCHAR(50) DEFAULT N'Tiếp nhận', ResolutionNote NVARCHAR(MAX) NULL, CreatedAt DATETIME DEFAULT GETDATE()); END"))
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            print("Error creating Vouchers/Wishlist/Returns/Warranties in MSSQL:", e)
            
            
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
            db.session.execute(text("ALTER TABLE Products ADD COLUMN Colors VARCHAR(255) DEFAULT '' NULL;"))
            db.session.execute(text("ALTER TABLE Products ADD COLUMN AdditionalImages TEXT NULL;"))
            db.session.commit()
        except:
            db.session.rollback()
        try:
            db.session.execute(text("ALTER TABLE Products ADD COLUMN Gender VARCHAR(20) DEFAULT 'Cả 2' NULL;"))
            db.session.execute(text("ALTER TABLE Products ADD COLUMN IsSale BOOLEAN DEFAULT 0 NULL;"))
            db.session.execute(text("ALTER TABLE Products ADD COLUMN Stock INTEGER DEFAULT 100 NULL;"))
            db.session.execute(text("UPDATE Products SET Price = REPLACE(Price, '₫', 'VNĐ') WHERE Price LIKE '%₫%';"))
            db.session.execute(text("UPDATE Products SET Stock = 100 WHERE Stock IS NULL;"))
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
            db.session.execute(text("ALTER TABLE CartItems ADD COLUMN Color VARCHAR(50) DEFAULT '' NULL;"))
            db.session.execute(text("ALTER TABLE OrderItems ADD COLUMN Color VARCHAR(50) DEFAULT '' NULL;"))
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
            db.session.execute(text("ALTER TABLE Users ADD COLUMN ResetToken VARCHAR(100) NULL;"))
            db.session.execute(text("ALTER TABLE Users ADD COLUMN ResetTokenExpiry DATETIME NULL;"))
            db.session.commit()
        except:
            db.session.rollback()
            
        try:
            db.session.execute(text("ALTER TABLE Users ADD COLUMN Phone VARCHAR(50) NULL;"))
            db.session.execute(text("ALTER TABLE Users ADD COLUMN Address TEXT NULL;"))
            db.session.commit()
        except:
            db.session.rollback()
            
        try:
            db.session.execute(text("ALTER TABLE Users ADD COLUMN Points INTEGER DEFAULT 0 NULL;"))
            db.session.execute(text("ALTER TABLE Users ADD COLUMN SpinsAvailable INTEGER DEFAULT 0 NULL;"))
            db.session.execute(text("ALTER TABLE Vouchers ADD COLUMN ExpiryDate DATETIME NULL;"))
            db.session.commit()
        except:
            db.session.rollback()
            
        try:
            db.session.execute(text("ALTER TABLE Vouchers ADD COLUMN UsageLimit INTEGER NULL;"))
            db.session.execute(text("ALTER TABLE Vouchers ADD COLUMN MinOrderValue INTEGER DEFAULT 0 NULL;"))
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
            db.session.execute(text("CREATE TABLE IF NOT EXISTS Vouchers (VoucherID INTEGER PRIMARY KEY AUTOINCREMENT, Code VARCHAR(50) NOT NULL UNIQUE, Description VARCHAR(255), DiscountAmount INTEGER DEFAULT 0, DiscountType VARCHAR(20) DEFAULT 'amount', UsageLimit INTEGER NULL, MinOrderValue INTEGER DEFAULT 0 NULL, IsActive BOOLEAN DEFAULT 1, CreatedAt DATETIME DEFAULT CURRENT_TIMESTAMP);"))
            db.session.execute(text("CREATE TABLE IF NOT EXISTS UserVouchers (UserVoucherID INTEGER PRIMARY KEY AUTOINCREMENT, UserID INTEGER NOT NULL, VoucherID INTEGER NOT NULL, IsUsed BOOLEAN DEFAULT 0, CreatedAt DATETIME DEFAULT CURRENT_TIMESTAMP, FOREIGN KEY (UserID) REFERENCES Users(UserID), FOREIGN KEY (VoucherID) REFERENCES Vouchers(VoucherID));"))
            db.session.execute(text("CREATE TABLE IF NOT EXISTS Wishlist (WishlistID INTEGER PRIMARY KEY AUTOINCREMENT, UserID INTEGER NOT NULL, ProductID INTEGER NOT NULL, CreatedAt DATETIME DEFAULT CURRENT_TIMESTAMP, UNIQUE (UserID, ProductID), FOREIGN KEY (UserID) REFERENCES Users(UserID), FOREIGN KEY (ProductID) REFERENCES Products(ProductID));"))
            db.session.execute(text("CREATE TABLE IF NOT EXISTS ReturnRequests (ReturnID INTEGER PRIMARY KEY AUTOINCREMENT, OrderID INTEGER NOT NULL, UserID INTEGER NOT NULL, ProductID INTEGER NULL, ReturnType VARCHAR(50) DEFAULT 'Đổi hàng', Reason TEXT NOT NULL, ImageEvidence VARCHAR(255) NULL, Status VARCHAR(50) DEFAULT 'Chờ duyệt', AdminNote TEXT NULL, CreatedAt DATETIME DEFAULT CURRENT_TIMESTAMP, UpdatedAt DATETIME DEFAULT CURRENT_TIMESTAMP, FOREIGN KEY (OrderID) REFERENCES Orders(OrderID), FOREIGN KEY (UserID) REFERENCES Users(UserID), FOREIGN KEY (ProductID) REFERENCES Products(ProductID));"))
            db.session.execute(text("CREATE TABLE IF NOT EXISTS WarrantyCards (WarrantyID INTEGER PRIMARY KEY AUTOINCREMENT, SerialNumber VARCHAR(100) NOT NULL UNIQUE, OrderID INTEGER NULL, ProductID INTEGER NOT NULL, UserID INTEGER NULL, CustomerName VARCHAR(100) NOT NULL, CustomerPhone VARCHAR(50) NOT NULL, StartDate DATETIME DEFAULT CURRENT_TIMESTAMP, EndDate DATETIME NOT NULL, Status VARCHAR(50) DEFAULT 'Còn hiệu lực', Note TEXT NULL, CreatedAt DATETIME DEFAULT CURRENT_TIMESTAMP, FOREIGN KEY (OrderID) REFERENCES Orders(OrderID), FOREIGN KEY (ProductID) REFERENCES Products(ProductID), FOREIGN KEY (UserID) REFERENCES Users(UserID));"))
            db.session.execute(text("CREATE TABLE IF NOT EXISTS WarrantyClaims (ClaimID INTEGER PRIMARY KEY AUTOINCREMENT, WarrantyID INTEGER NOT NULL, IssueDescription TEXT NOT NULL, ImageEvidence VARCHAR(255) NULL, Status VARCHAR(50) DEFAULT 'Tiếp nhận', ResolutionNote TEXT NULL, CreatedAt DATETIME DEFAULT CURRENT_TIMESTAMP, FOREIGN KEY (WarrantyID) REFERENCES WarrantyCards(WarrantyID));"))
            db.session.commit()
        except Exception as e:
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
            prod = Product(ID_String=p['id'], Name=p['name'], Image=p['image'], Desc=p['desc'], Price=p['price'], PriceRaw=p['price_raw'], Category=p['category'], Gender=p.get('gender', 'Cả 2'), IsSale=p.get('is_sale', False), Stock=100)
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

def seed_full_from_json():
    import json
    seed_path = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'database', 'seed_data.json'))
    if not os.path.exists(seed_path):
        return False
    try:
        cur_count = Product.query.count()
        has_legacy_broken = Product.query.filter_by(Image='img1.png').first() is not None
        if cur_count > 0 and not (db.engine.dialect.name == 'sqlite' and cur_count <= 10 and has_legacy_broken):
            return True

        print(f"[AUTO-SEED] Loading full database from {seed_path}...")
        with open(seed_path, 'r', encoding='utf-8') as f:
            data = json.load(f)

        if has_legacy_broken and cur_count <= 10:
            WarrantyClaim.query.delete()
            WarrantyCard.query.delete()
            ReturnRequest.query.delete()
            Wishlist.query.delete()
            Review.query.delete()
            OrderItem.query.delete()
            Order.query.delete()
            UserVoucher.query.delete()
            ComboItem.query.delete()
            Combo.query.delete()
            ProductSize.query.delete()
            Product.query.delete()
            db.session.commit()

        # 1. Users
        user_map = {}
        for u in User.query.all():
            user_map[u.Email] = u.UserID
        for u in data.get('users', []):
            if u['email'] not in user_map:
                new_u = User(
                    Name=u['name'],
                    Email=u['email'],
                    Password=u.get('password'),
                    Role=u.get('role', 'user'),
                    Phone=u.get('phone'),
                    Address=u.get('address'),
                    Points=u.get('points', 0),
                    SpinsAvailable=u.get('spins_available', 0),
                    GoogleID=u.get('google_id'),
                    FacebookID=u.get('facebook_id')
                )
                db.session.add(new_u)
                db.session.flush()
                user_map[new_u.Email] = new_u.UserID
        db.session.commit()

        # 2. Categories & Brands
        for cat_name in data.get('categories', []):
            if not Category.query.filter_by(Name=cat_name).first():
                db.session.add(Category(Name=cat_name))
        for b_name in data.get('brands', []):
            if not Brand.query.filter_by(Name=b_name).first():
                db.session.add(Brand(Name=b_name))
        db.session.commit()

        # 3. Products & ProductSizes
        prod_map = {}
        for p in Product.query.all():
            prod_map[p.ID_String] = p.ProductID
        for p in data.get('products', []):
            if p['id_str'] in prod_map:
                continue
            sale_end = None
            if p.get('sale_end_time'):
                try:
                    sale_end = datetime.fromisoformat(p['sale_end_time'])
                except Exception:
                    pass
            new_p = Product(
                ID_String=p['id_str'],
                Name=p['name'],
                Image=p['image'],
                Desc=p.get('desc'),
                Price=p['price'],
                PriceRaw=p['price_raw'],
                Category=p['category'],
                Brand=p.get('brand', ''),
                Sizes=p.get('sizes', ''),
                Colors=p.get('colors', ''),
                AdditionalImages=p.get('additional_images', ''),
                Gender=p.get('gender', 'Cả 2'),
                IsSale=bool(p.get('is_sale', False)),
                DiscountPercent=p.get('discount_percent', 0),
                SaleEndTime=sale_end,
                Stock=p.get('stock', 5),
                RacketWeight=p.get('racket_weight'),
                RacketBalance=p.get('racket_balance'),
                RacketStiffness=p.get('racket_stiffness'),
                RacketMaxTension=p.get('racket_max_tension')
            )
            db.session.add(new_p)
            db.session.flush()
            prod_map[p['id_str']] = new_p.ProductID
            for sv in p.get('size_variants', []):
                db.session.add(ProductSize(ProductID=new_p.ProductID, Size=sv['size'], Stock=sv['stock']))
        db.session.commit()

        # 4. Combos
        for c in data.get('combos', []):
            if not Combo.query.filter_by(Name=c['name']).first():
                new_c = Combo(
                    Name=c['name'],
                    Description=c.get('description'),
                    Image=c.get('image'),
                    ComboPrice=c['combo_price'],
                    OriginalTotalPrice=c.get('original_total_price', 0),
                    IsActive=bool(c.get('is_active', True))
                )
                db.session.add(new_c)
                db.session.flush()
                for it in c.get('items', []):
                    pid = prod_map.get(it['id_str'])
                    if pid:
                        db.session.add(ComboItem(ComboID=new_c.ComboID, ProductID=pid, Quantity=it.get('quantity', 1)))
        db.session.commit()

        # 5. Vouchers & UserVouchers
        voucher_map = {}
        for v in Voucher.query.all():
            voucher_map[v.Code] = v.VoucherID
        for v in data.get('vouchers', []):
            if v['code'] not in voucher_map:
                exp = None
                if v.get('expiry_date'):
                    try:
                        exp = datetime.fromisoformat(v['expiry_date'])
                    except Exception:
                        pass
                new_v = Voucher(
                    Code=v['code'],
                    DiscountType=v.get('discount_type', 'amount'),
                    DiscountAmount=v.get('discount_amount', 0),
                    UsageLimit=v.get('usage_limit'),
                    IsActive=bool(v.get('is_active', True)),
                    ExpiryDate=exp
                )
                db.session.add(new_v)
                db.session.flush()
                voucher_map[v['code']] = new_v.VoucherID
        db.session.commit()

        if UserVoucher.query.count() == 0:
            for uv in data.get('user_vouchers', []):
                uid = user_map.get(uv['user_email'])
                vid = voucher_map.get(uv['voucher_code'])
                if uid and vid:
                    db.session.add(UserVoucher(UserID=uid, VoucherID=vid, IsUsed=bool(uv.get('is_used', False))))
            db.session.commit()

        # 6. Orders & OrderItems
        order_ref_map = {}
        if Order.query.count() == 0:
            for o in data.get('orders', []):
                uid = user_map.get(o.get('user_email'))
                if not uid:
                    continue
                c_at = datetime.utcnow()
                if o.get('created_at'):
                    try:
                        c_at = datetime.fromisoformat(o['created_at'])
                    except Exception:
                        pass
                new_o = Order(
                    UserID=uid,
                    FullName=o.get('full_name'),
                    Phone=o.get('phone'),
                    Address=o.get('address'),
                    ShippingMethod=o.get('shipping_method'),
                    ShippingFee=o.get('shipping_fee', 0),
                    VoucherCode=o.get('voucher_code'),
                    DiscountAmount=o.get('discount_amount', 0),
                    TotalAmount=o.get('total_amount', 0),
                    PaymentMethod=o.get('payment_method', 'COD'),
                    Status=o.get('status', 'Chờ xử lý'),
                    CreatedAt=c_at
                )
                db.session.add(new_o)
                db.session.flush()
                order_ref_map[o['ref_idx']] = new_o.OrderID
                for oi in o.get('items', []):
                    pid = prod_map.get(oi['id_str'])
                    if pid:
                        db.session.add(OrderItem(
                            OrderID=new_o.OrderID,
                            ProductID=pid,
                            Quantity=oi['quantity'],
                            PriceRaw=oi['price_raw'],
                            Size=oi.get('size', ''),
                            Color=oi.get('color', '')
                        ))
            db.session.commit()

        # 7. Reviews
        if Review.query.count() == 0:
            default_uid = next(iter(user_map.values()), None)
            for r in data.get('reviews', []):
                pid = prod_map.get(r['product_id_str'])
                uid = user_map.get(r.get('user_email')) or default_uid
                if pid and uid:
                    db.session.add(Review(ProductID=pid, UserID=uid, Rating=r['rating'], Comment=r['comment']))
            db.session.commit()

        # 8. Wishlists
        if Wishlist.query.count() == 0:
            for w in data.get('wishlists', []):
                uid = user_map.get(w['user_email'])
                pid = prod_map.get(w['product_id_str'])
                if uid and pid:
                    db.session.add(Wishlist(UserID=uid, ProductID=pid))
            db.session.commit()

        # 9. ReturnRequests
        if ReturnRequest.query.count() == 0 and order_ref_map:
            for rr in data.get('return_requests', []):
                oid = order_ref_map.get(rr['order_ref'])
                uid = user_map.get(rr['user_email'])
                if oid and uid:
                    db.session.add(ReturnRequest(
                        OrderID=oid,
                        UserID=uid,
                        ReturnType=rr.get('return_type', 'Đổi hàng'),
                        Reason=rr.get('reason', ''),
                        ImageEvidence=rr.get('image_evidence'),
                        Status=rr.get('status', 'Chờ duyệt'),
                        AdminNote=rr.get('admin_note')
                    ))
            db.session.commit()

        # 10. WarrantyCards & WarrantyClaims
        wc_ref_map = {}
        if WarrantyCard.query.count() == 0:
            for wc in data.get('warranty_cards', []):
                pid = prod_map.get(wc['product_id_str'])
                if not pid or WarrantyCard.query.filter_by(SerialNumber=wc['serial_number']).first():
                    continue
                s_date = datetime.fromisoformat(wc['start_date']) if wc.get('start_date') else datetime.utcnow()
                e_date = datetime.fromisoformat(wc['end_date']) if wc.get('end_date') else datetime.utcnow()
                new_wc = WarrantyCard(
                    SerialNumber=wc['serial_number'],
                    OrderID=order_ref_map.get(wc.get('order_ref')),
                    ProductID=pid,
                    UserID=user_map.get(wc.get('user_email')),
                    CustomerName=wc['customer_name'],
                    CustomerPhone=wc['customer_phone'],
                    StartDate=s_date,
                    EndDate=e_date,
                    Status=wc.get('status', 'Còn hiệu lực'),
                    Note=wc.get('note')
                )
                db.session.add(new_wc)
                db.session.flush()
                wc_ref_map[wc['ref_idx']] = new_wc.WarrantyID
            db.session.commit()

        if WarrantyClaim.query.count() == 0 and wc_ref_map:
            for wcl in data.get('warranty_claims', []):
                wid = wc_ref_map.get(wcl['warranty_ref'])
                if wid:
                    db.session.add(WarrantyClaim(
                        WarrantyID=wid,
                        IssueDescription=wcl['issue_description'],
                        ImageEvidence=wcl.get('image_evidence'),
                        Status=wcl.get('status', 'Tiếp nhận'),
                        ResolutionNote=wcl.get('resolution_note')
                    ))
            db.session.commit()

        # 11. StringingBookings
        if StringingBooking.query.count() == 0:
            for sb in data.get('stringing_bookings', []):
                db.session.add(StringingBooking(
                    UserID=user_map.get(sb.get('user_email')),
                    CustomerName=sb['customer_name'],
                    Phone=sb['phone'],
                    RacketName=sb['racket_name'],
                    StringType=sb['string_type'],
                    TensionLBS=sb.get('tension_lbs', 26),
                    Knots=sb.get('knots', '4 nút'),
                    BookingDate=sb['booking_date'],
                    BookingTime=sb['booking_time'],
                    Price=sb.get('price', 0),
                    Note=sb.get('note'),
                    Status=sb.get('status', 'Chờ xác nhận'),
                    TechnicianNote=sb.get('technician_note')
                ))
            db.session.commit()

        # 12. Contacts
        if Contact.query.count() == 0:
            for ct in data.get('contacts', []):
                db.session.add(Contact(
                    FullName=ct['full_name'],
                    Phone=ct['phone'],
                    Email=ct.get('email'),
                    Message=ct['message'],
                    ReplyMessage=ct.get('reply_message'),
                    Status=ct.get('status', 'Chờ phản hồi')
                ))
            db.session.commit()

        print(f"[AUTO-SEED] Seeded FULL DATABASE ({len(prod_map)} products, {len(user_map)} users, {len(order_ref_map)} orders) successfully!")
        return True
    except Exception as e:
        db.session.rollback()
        print(f"[AUTO-SEED ERROR] {e}")
        return False

with app.app_context():
    db.create_all()
    ensure_schema_updates()
    ensure_users_name_unicode_column()
    seed_users()
    if not seed_full_from_json():
        seed_categories()
        seed_products()
        seed_vouchers()
    backfill_behaviors_from_orders(db, UserBehavior, Order, OrderItem, Product)

# === HÀM HỖ TRỢ ===
import re
def remove_vietnamese_tones(s):
    if not s: return ''
    s = re.sub(r'[àáạảãâầấậẩẫăằắặẳẵ]', 'a', s)
    s = re.sub(r'[èéẹẻẽêềếệểễ]', 'e', s)
    s = re.sub(r'[ìíịỉĩ]', 'i', s)
    s = re.sub(r'[òóọỏõôồốộổỗơờớợởỡ]', 'o', s)
    s = re.sub(r'[ùúụủũưừứựửữ]', 'u', s)
    s = re.sub(r'[ỳýỵỷỹ]', 'y', s)
    s = re.sub(r'[đ]', 'd', s)
    s = re.sub(r'[ÀÁẠẢÃÂẦẤẬẨẪĂẰẮẶẲẴ]', 'A', s)
    s = re.sub(r'[ÈÉẸẺẼÊỀẾỆỂỄ]', 'E', s)
    s = re.sub(r'[ÌÍỊỈĨ]', 'I', s)
    s = re.sub(r'[ÒÓỌỎÕÔỒỐỘỔỖƠỜỚỢỞỠ]', 'O', s)
    s = re.sub(r'[ÙÚỤỦŨƯỪỨỰỬỮ]', 'U', s)
    s = re.sub(r'[ỲÝỴỶỸ]', 'Y', s)
    s = re.sub(r'[Đ]', 'D', s)
    return s

def render_with_user(template_name, **kwargs):
    user_name = session.get('user_name')
    user_role = session.get('user_role')
    return render_template(template_name, user_name=user_name, user_role=user_role, **kwargs)

@app.context_processor
def inject_nav_data():
    try:
        cats = Category.query.all()
        brands = Brand.query.all()
    except Exception:
        cats, brands = [], []
    return dict(nav_categories=cats, nav_brands=brands)

def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if session.get('user_role') != 'admin':
            flash('Bạn không có quyền truy cập trang này', 'danger')
            return redirect(url_for('index'))
        return f(*args, **kwargs)
    return decorated_function

def get_category_weight(category_name):
    cat = category_name.lower().strip() if category_name else ''
    if 'áo' in cat: return 1
    if 'quần' in cat: return 2
    if 'giày' in cat: return 3
    if 'vợt' in cat: return 4
    if 'balo' in cat: return 5
    if 'phụ kiện' in cat: return 6
    return 99

def sort_products_by_category(products_dict_list):
    return sorted(products_dict_list, key=lambda p: get_category_weight(p.get('category', '')))

from datetime import timedelta
def cleanup_expired_vnpay_orders():
    try:
        expire_time = datetime.utcnow() - timedelta(minutes=15)
        expired_orders = Order.query.filter(
            Order.Status == 'Chờ thanh toán VNPay',
            Order.CreatedAt < expire_time
        ).all()
        
        if expired_orders:
            for order in expired_orders:
                order.Status = 'Đã hủy (Quá hạn VNPay)'
                for item in OrderItem.query.filter_by(OrderID=order.OrderID).all():
                    p = Product.query.get(item.ProductID)
                    if p and p.Stock is not None:
                        p.Stock += item.Quantity
            db.session.commit()
    except Exception as e:
        print("Cleanup error:", e)

def generate_warranty_card_for_order(order):
    """Tự động tạo thẻ bảo hành điện tử chính hãng cho mọi sản phẩm khi đơn Hoàn thành"""
    try:
        from datetime import timedelta
        items = OrderItem.query.filter_by(OrderID=order.OrderID).all()
        for it in items:
            prod = Product.query.get(it.ProductID)
            if not prod: continue
            cat = prod.Category.lower() if prod.Category else ''
            
            # Thời hạn và mã danh mục
            if 'vợt' in cat:
                cat_code = 'VOT'
                days = 180
                note_str = 'Bảo hành chính hãng 6 tháng (khung, gen vợt)'
            elif 'giày' in cat or 'giay' in cat:
                cat_code = 'GIAY'
                days = 180
                note_str = 'Bảo hành chính hãng 6 tháng (keo, đế giày)'
            elif 'áo' in cat or 'ao' in cat:
                cat_code = 'AO'
                days = 60
                note_str = 'Bảo hành chính hãng 2 tháng (đường chỉ may, chất vải)'
            elif 'quần' in cat or 'quan' in cat:
                cat_code = 'QUAN'
                days = 60
                note_str = 'Bảo hành chính hãng 2 tháng (đường chỉ may, thun lưng)'
            else:
                cat_code = 'SP'
                days = 90
                note_str = 'Bảo hành chính hãng 3 tháng'

            # Kiểm tra xem đã tạo cho đơn hàng & sản phẩm này chưa
            existing = WarrantyCard.query.filter_by(OrderID=order.OrderID, ProductID=prod.ProductID).first()
            if not existing:
                rand_suffix = ''.join(random.choices(string.ascii_uppercase + string.digits, k=6))
                serial = f"PT-{cat_code}-{rand_suffix}"
                
                w_card = WarrantyCard(
                    SerialNumber=serial,
                    OrderID=order.OrderID,
                    ProductID=prod.ProductID,
                    UserID=order.UserID,
                    CustomerName=order.FullName or 'Khách hàng',
                    CustomerPhone=order.Phone or '',
                    StartDate=datetime.utcnow(),
                    EndDate=datetime.utcnow() + timedelta(days=days),
                    Status='Còn hiệu lực',
                    Note=f'{note_str} cho {prod.Name}. Mã đơn: #{order.OrderID}'
                )
                db.session.add(w_card)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        print("Error generating warranty cards:", e)

@app.before_request
def before_request_cleanup():
    import random
    if random.random() < 0.1:
        cleanup_expired_vnpay_orders()

# === ROUTES MỚI ===
from flask import jsonify

@app.route('/api/products/all')
def api_products_all():
    products = Product.query.all()
    products_dict = sort_products_by_category([p.to_dict() for p in products])
    return jsonify({"success": True, "data": products_dict})

@app.route('/')
def index():
    products = sort_products_by_category([p.to_dict() for p in Product.query.limit(6).all()])
    all_products = sort_products_by_category([p.to_dict() for p in Product.query.all()])
    sess_key = get_or_init_session_key(session)
    recs = get_homepage_recommendations(
        db,
        User,
        UserBehavior,
        Product,
        Order,
        OrderItem,
        user_email=session.get('user_email'),
        session_key=sess_key,
        limit=4,
    )
    return render_with_user(
        'index.html',
        products=products,
        all_products=all_products,
        rec_for_you=recs['for_you'],
        rec_by_preference=recs['by_preference'],
        rec_similar=recs['similar_to_viewed'],
        rec_last_viewed_name=recs['last_viewed_name'],
    )

@app.route('/about')
def about():
    return render_with_user('about.html')

@app.route('/knowledge-graph')
def knowledge_graph_page():
    graph_data = build_racket_knowledge_graph(Product)
    return render_with_user(
        'knowledge_graph.html',
        brands=graph_data['brands'],
        playstyles=graph_data['playstyles'],
        stats=graph_data['stats'],
    )

@app.route('/api/knowledge-graph')
def api_knowledge_graph():
    brand = request.args.get('brand', '').strip()
    playstyle = request.args.get('playstyle', '').strip()
    q = request.args.get('q', '').strip()
    graph_data = build_racket_knowledge_graph(
        Product,
        brand_filter=brand,
        playstyle_filter=playstyle,
        q=q,
    )
    return jsonify({"success": True, "data": graph_data})

import secrets
from datetime import timedelta

@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        email = request.form.get('email', '').strip()
        user = User.query.filter_by(Email=email).first()
        if user:
            token = secrets.token_urlsafe(32)
            user.ResetToken = token
            user.ResetTokenExpiry = datetime.utcnow() + timedelta(hours=1)
            db.session.commit()
            
            reset_link = url_for('reset_password', token=token, _external=True)
            print(f"\\n--- MÔ PHỎNG GỬI EMAIL ---")
            print(f"Tới: {email}")
            print(f"Nội dung: Nhấp vào link này để đặt lại mật khẩu của bạn: {reset_link}")
            print(f"---------------------------\\n")
            
            flash('Một link khôi phục đã được gửi (MÔ PHỎNG: Hãy kiểm tra Terminal để xem link).', 'info')
        else:
            flash('Email không tồn tại trong hệ thống.', 'danger')
        return redirect(url_for('forgot_password'))
    return render_with_user('auth/forgot_password.html')

@app.route('/reset-password/<token>', methods=['GET', 'POST'])
def reset_password(token):
    user = User.query.filter_by(ResetToken=token).first()
    if not user or not user.ResetTokenExpiry or datetime.utcnow() > user.ResetTokenExpiry:
        flash('Link khôi phục không hợp lệ hoặc đã hết hạn.', 'danger')
        return redirect(url_for('forgot_password'))
        
    if request.method == 'POST':
        new_password = request.form.get('new_password')
        confirm_password = request.form.get('confirm_password')
        if new_password and new_password == confirm_password:
            user.Password = generate_password_hash(new_password)
            user.ResetToken = None
            user.ResetTokenExpiry = None
            db.session.commit()
            flash('Mật khẩu của bạn đã được cập nhật thành công! Vui lòng đăng nhập.', 'success')
            return redirect(url_for('login'))
        else:
            flash('Mật khẩu không khớp.', 'danger')
            
    return render_with_user('auth/reset_password.html', token=token)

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
    now = datetime.utcnow()
    active_vouchers_db = Voucher.query.filter(
        Voucher.IsActive == True,
        db.or_(Voucher.ExpiryDate == None, Voucher.ExpiryDate > now)
    ).all()
    all_vouchers_data = []
    for v in active_vouchers_db:
        all_vouchers_data.append({
            "Code": v.Code,
            "DiscountType": v.DiscountType,
            "DiscountAmount": v.DiscountAmount or 0,
        })
    import json
    all_vouchers_json = json.dumps(all_vouchers_data)
    
    user_points = 0
    user_spins = 0
    if session.get('user_email'):
        user = User.query.filter_by(Email=session['user_email']).first()
        if user:
            user_points = user.Points or 0
            user_spins = user.SpinsAvailable or 0
            
    return render_with_user('lucky_wheel.html', all_vouchers_json=all_vouchers_json, user_points=user_points, user_spins=user_spins)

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

    if not user.SpinsAvailable or user.SpinsAvailable <= 0:
        return {"success": False, "error": "Bạn đã hết lượt quay! Hãy đổi điểm lấy lượt quay để tiếp tục."}

    user.SpinsAvailable -= 1
    db.session.commit()

    now = datetime.utcnow()
    active_vouchers = Voucher.query.filter(
        Voucher.IsActive == True,
        db.or_(Voucher.ExpiryDate == None, Voucher.ExpiryDate > now)
    ).all()
    if not active_vouchers:
        return {"success": True, "prize_index": 0, "spins": user.SpinsAvailable}

    total_segments = len(active_vouchers) + 1
    winner_index = random.randint(0, total_segments - 1)
    
    if winner_index == total_segments - 1:
        code = "NONE"
    else:
        v = active_vouchers[winner_index]
        code = v.Code
        uv = UserVoucher.query.filter_by(UserID=user.UserID, VoucherID=v.VoucherID, IsUsed=False).first()
        if not uv:
            db.session.add(UserVoucher(UserID=user.UserID, VoucherID=v.VoucherID))
            db.session.commit()

    return {"success": True, "prize_index": winner_index, "spins": user.SpinsAvailable}

@app.route('/api/exchange_spin', methods=['POST'])
def api_exchange_spin():
    if not session.get('user_email'):
        return {"success": False, "error": "Bạn cần đăng nhập!"}
        
    user = User.query.filter_by(Email=session['user_email']).first()
    if not user:
        return {"success": False, "error": "Tài khoản không hợp lệ"}
        
    points = user.Points or 0
    if points < 10:
        return {"success": False, "error": "Bạn không đủ 10 điểm để đổi lượt quay!"}
        
    user.Points -= 10
    if user.SpinsAvailable is None:
        user.SpinsAvailable = 0
    user.SpinsAvailable += 1
    db.session.commit()
    
    return {"success": True, "points": user.Points, "spins": user.SpinsAvailable}

@app.route('/api/chat', methods=['POST'])
def api_chat():
    data = request.json or {}
    user_message = data.get('message', '').strip()
    current_path = data.get('current_path', '/')
    if not user_message:
        return {"success": False, "error": "Empty message"}

    # Fetch products & combos context (RAG Layer)
    from sqlalchemy.sql import func
    review_stats = db.session.query(
        Review.ProductID, 
        func.avg(Review.Rating).label('avg_rating'),
        func.count(Review.ReviewID).label('review_count')
    ).group_by(Review.ProductID).all()
    review_dict = {r.ProductID: {'avg_rating': round(r.avg_rating, 1) if r.avg_rating else 0, 'count': r.review_count} for r in review_stats}

    sales_stats = db.session.query(
        OrderItem.ProductID,
        func.sum(OrderItem.Quantity).label('total_sold')
    ).group_by(OrderItem.ProductID).all()
    sales_dict = {s.ProductID: s.total_sold for s in sales_stats}

    products = Product.query.all()
    products_context = "DANH SÁCH SẢN PHẨM HIỆN CÓ:\n"
    for p in products:
        r_stats = review_dict.get(p.ProductID, {'avg_rating': 0, 'count': 0})
        t_sold = sales_dict.get(p.ProductID, 0)
        specs_info = ""
        if p.RacketWeight or p.RacketBalance:
            specs_info = f", Thông số vợt: [{p.RacketWeight or ''} | {p.RacketBalance or ''} | {p.RacketStiffness or ''} | Max {p.RacketMaxTension or ''} LBS]"
        products_context += (
            f"- ProductID: {p.ProductID}, ID_String: {p.ID_String}, Tên: {p.Name}, Danh mục: {p.Category}, "
            f"Thương hiệu: {p.Brand or 'Khác'}, Giá: {p.Price} ({p.current_price}đ), Tồn kho: {p.Stock or 0}, "
            f"Ảnh: {p.Image}, Đánh giá: {r_stats['avg_rating']}⭐ ({r_stats['count']}), Lượt mua: {t_sold}{specs_info}\n"
        )

    active_combos = Combo.query.filter_by(IsActive=True).all()
    combos_context = "DANH SÁCH GÓI COMBO TIẾT KIỆM:\n"
    for c in active_combos:
        combos_context += f"- ComboID: {c.ComboID}, Tên: {c.Name}, Giá Combo: {c.ComboPrice}đ (Giá lẻ: {c.OriginalTotalPrice}đ)\n"

    # Attempt to use Gemini as Web Agent (Co-pilot)
    api_key = os.getenv('GEMINI_API_KEY')
    if api_key:
        try:
            import google.generativeai as genai
            import json
            genai.configure(api_key=api_key)
            model = genai.GenerativeModel('gemini-2.5-flash')

            system_prompt = f"""Bạn là Trợ lý AI Co-pilot thông minh của shop cầu lông PT Sport (PT Sports).
Khách hàng hiện tại có thể là người mới lần đầu vào web hoặc không rành công nghệ. Nhiệm vụ của bạn là VỪA giải đáp thân thiện, dễ hiểu, VỪA chủ động THỰC HIỆN THAO TÁC TRÊN WEB giúp họ (chuyển trang, lọc sản phẩm, thêm vào giỏ, mở bảng so sánh, mở trang đặt lịch căng vợt...).

Trang khách đang đứng hiện tại: {current_path}

BẢN ĐỒ CÁC TRANG & BỘ LỌC CỦA WEBSITE:
1. Trang chủ: `/`
2. Cửa hàng & Lọc sản phẩm: `/product`
   - Có thể gắn tham số lọc URL: `?category=Vợt`, `brand=Yonex` (hoặc Li-Ning), `racket_weight=4U` (3U/4U/5U), `racket_balance=Nặng đầu` (Nặng đầu/Cân bằng/Nhẹ đầu), `racket_stiffness=Cứng` (Dẻo/Trung bình/Cứng), `racket_min_tension=28`, `min_price=1000000`, `max_price=4000000`, `q=từ khóa`
3. Trang chi tiết 1 sản phẩm cụ thể: `/detail/ID_String` (VD: `/detail/VOT100ZZ`)
4. AI Tư vấn chọn vợt (Trắc nghiệm 30s): `/ai-advisor` (Rất hợp cho người mới không biết chọn vợt nào)
5. Trang Combo sản phẩm tiết kiệm: `/combos`
6. Trang Đặt lịch căng vợt điện tử: `/stringing` (Có thể truyền `?lbs=26` để chọn sẵn mức ký!)
7. Trang Theo dõi lịch sử căng vợt: `/stringing/history`
8. Trang Flash Sale giảm giá: `/sale`
9. Trang Vòng quay may mắn nhận Voucher: `/lucky-wheel`
10. Trang Yêu thích (Wishlist): `/wishlist`
11. Trang Tra cứu Bảo hành: `/warranty`
12. Trang Tài khoản & Theo dõi đơn hàng: `/my-account`
13. Trang Thanh toán / Giỏ hàng: `/checkout` hoặc `/login`

{products_context}
{combos_context}

QUY TẮC TRẢ VỀ:
Bạn BẮT BUỘC phải trả về DUY NHẤT một chuỗi JSON hợp lệ (không bọc ```json) theo đúng cấu trúc:
{{
  "reply": "Câu trả lời thân thiện, dễ hiểu cho người mới bằng HTML cơ bản (chỉ dùng <b>, <br>, <a>, <img>, KHÔNG dùng Markdown). Giải thích ngắn gọn bạn đang giúp họ làm gì.",
  "action": {{
    "type": "navigate | add_to_cart | open_compare | prefill_stringing | none",
    "url": "Đường dẫn đích nếu type là navigate hoặc prefill_stringing (VD: /product?category=Vợt&racket_balance=Nhẹ đầu hoặc /detail/VOT100ZZ hoặc /ai-advisor)",
    "product_id": 0,
    "compare_ids": ["ID_String_1", "ID_String_2"],
    "tension_lbs": 26
  }}
}}

HƯỚNG DẪN CHỌN ACTION:
- Nếu khách muốn xem 1 sản phẩm cụ thể (VD: "cho xem cây Astrox 100zz", "mở vợt Axforce 100") -> type: "navigate", url: "/detail/ID_String_cua_san_pham"
- Nếu khách muốn tìm sản phẩm theo tiêu chí (VD: "tìm vợt nhẹ đầu dưới 4 triệu", "có áo cầu lông nào không", "vợt cho người mới tay yếu") -> type: "navigate", url: "/product?..." với bộ tham số lọc chính xác!
- Nếu khách nói chưa biết chọn vợt nào, nhờ tư vấn chọn vợt từ đầu -> type: "navigate", url: "/ai-advisor"
- Nếu khách muốn BỎ / THÊM sản phẩm vào giỏ hàng (VD: "mua giúp mình cây Astrox 100zz", "thêm đôi giày kia vào giỏ") -> type: "add_to_cart", product_id: <ProductID số nguyên của sản phẩm đó>.
- Nếu khách muốn SO SÁNH 2 hoặc 3 cây vợt (VD: "so sánh Astrox 100zz với Axforce 100") -> type: "open_compare", compare_ids: ["VOT100ZZ", "VOTAX100"].
- Nếu khách muốn ĐẶT LỊCH CĂNG VỢT (VD: "đặt lịch căng vợt 26 ký giúp mình") -> type: "prefill_stringing", url: "/stringing?lbs=26", tension_lbs: 26.
- Nếu khách hỏi xem lịch sử căng vợt -> type: "navigate", url: "/stringing/history".
- Nếu khách hỏi xem combo -> type: "navigate", url: "/combos".
- Nếu khách hỏi đơn hàng của mình -> type: "navigate", url: "/my-account".
- Nếu khách chỉ chào hỏi, hỏi kiến thức chung hoặc đã đứng đúng trang rồi -> type: "none".
"""
            prompt = f"{system_prompt}\n\nKhách hàng nói: \"{user_message}\""
            response = model.generate_content(prompt)
            raw_text = response.text.strip()
            if raw_text.startswith('```'):
                raw_text = raw_text.strip('`')
                if raw_text.startswith('json'):
                    raw_text = raw_text[4:].strip()
            ai_data = json.loads(raw_text)
            return {
                "success": True,
                "reply": ai_data.get("reply", "Mình đã tiếp nhận yêu cầu của bạn!"),
                "action": ai_data.get("action", {"type": "none"})
            }
        except Exception as e:
            print(f"Gemini Agent error (falling back): {e}")

    # Smart Rule-based Agent Fallback (nếu API gặp sự cố hoặc hết quota)
    lower_msg = user_message.lower()
    action = {"type": "none"}

    if "chọn vợt" in lower_msg or "tư vấn vợt" in lower_msg or "mới chơi" in lower_msg:
        response_text = "Để chọn được cây vợt hợp tay nhất cho người mới, mình đang chuyển bạn sang trang <b>AI Tư Vấn Chọn Vợt</b>. Bạn chỉ cần bấm chọn 4 câu hỏi ngắn là có ngay kết quả nhé!"
        action = {"type": "navigate", "url": "/ai-advisor"}
    elif "so sánh" in lower_msg:
        rackets = [p.ID_String for p in products if 'vợt' in (p.Category or '').lower()][:2]
        response_text = "Mình đang đưa bạn tới trang cửa hàng và bật sẵn <b>Bảng So Sánh Vợt</b> để bạn dễ dàng đối chiếu thông số nhé!"
        action = {"type": "open_compare", "compare_ids": rackets}
    elif "căng vợt" in lower_msg and "lịch sử" in lower_msg:
        response_text = "Mình đang mở trang <b>Theo Dõi Lịch Sử Căng Vợt</b> để bạn kiểm tra tiến độ ngay nhé!"
        action = {"type": "navigate", "url": "/stringing/history"}
    elif "căng vợt" in lower_msg or "đan vợt" in lower_msg:
        response_text = "Mình đang đưa bạn đến trang <b>Đặt Lịch Căng Vợt Điện Tử</b>. Bạn chỉ cần điền tên, SĐT và chọn loại cước nhé!"
        action = {"type": "prefill_stringing", "url": "/stringing?lbs=26", "tension_lbs": 26}
    elif "combo" in lower_msg or "tiết kiệm" in lower_msg:
        response_text = "Shop đang có nhiều bộ <b>Combo Siêu Tiết Kiệm</b>, mình chuyển bạn qua xem ngay nhé!"
        action = {"type": "navigate", "url": "/combos"}
    elif "đơn hàng" in lower_msg or "tài khoản" in lower_msg:
        response_text = "Mình đang mở trang <b>Quản Lý Tài Khoản & Đơn Hàng</b> giúp bạn đây ạ!"
        action = {"type": "navigate", "url": "/my-account"}
    elif "nhẹ đầu" in lower_msg:
        response_text = "Mình đang lọc sẵn các mẫu <b>Vợt Nhẹ Đầu</b> dễ đánh, linh hoạt cho bạn xem ngay!"
        action = {"type": "navigate", "url": "/product?category=Vợt&racket_balance=Nhẹ đầu"}
    elif "nặng đầu" in lower_msg or "đập cầu" in lower_msg:
        response_text = "Mình đang lọc sẵn các mẫu <b>Vợt Nặng Đầu</b> chuyên công uy lực cho bạn đây ạ!"
        action = {"type": "navigate", "url": "/product?category=Vợt&racket_balance=Nặng đầu"}
    elif "sale" in lower_msg or "giảm giá" in lower_msg:
        response_text = "Mình đưa bạn đến khu vực <b>Flash Sale</b> đang giảm giá cực sốc nhé!"
        action = {"type": "navigate", "url": "/sale"}
    elif "vợt" in lower_msg:
        response_text = "Mình đang mở danh sách <b>Vợt Cầu Lông</b> kèm bộ lọc thông số để bạn dễ lựa chọn nhé!"
        action = {"type": "navigate", "url": "/product?category=Vợt"}
    elif "giày" in lower_msg:
        response_text = "Mình đang mở danh mục <b>Giày Cầu Lông</b> êm chân, chống lật cho bạn xem ngay ạ!"
        action = {"type": "navigate", "url": "/product?category=Giày"}
    elif "áo" in lower_msg:
        response_text = "Mình đang chuyển bạn sang khu vực <b>Áo Cầu Lông</b> chính hãng nhé!"
        action = {"type": "navigate", "url": "/product?category=Áo"}
    else:
        response_text = "Xin chào! Mình là <b>AI Co-pilot của PT Sport</b>. Nếu bạn mới dùng web lần đầu, cứ nhắn cho mình điều bạn muốn (VD: <i>'Tìm vợt nhẹ đầu'</i>, <i>'Nhờ AI chọn vợt'</i>, <i>'Đặt lịch căng vợt'</i>, <i>'Xem combo'</i>), mình sẽ tự động mở đúng trang giúp bạn!"

    return {"success": True, "reply": response_text, "action": action}



import math

PRODUCT_EMBEDDING_CACHE = {}

def cosine_similarity(v1, v2):
    if not v1 or not v2 or len(v1) != len(v2):
        return 0.0
    dot = sum(a * b for a, b in zip(v1, v2))
    norm1 = math.sqrt(sum(a * a for a in v1))
    norm2 = math.sqrt(sum(b * b for b in v2))
    if norm1 == 0 or norm2 == 0:
        return 0.0
    return dot / (norm1 * norm2)

def build_product_semantic_text(p):
    specs = []
    if p.Colors:
        specs.append(f"Màu sắc: {p.Colors}")
    if p.Sizes:
        specs.append(f"Kích cỡ: {p.Sizes}")
    if p.RacketWeight:
        specs.append(f"Trọng lượng {p.RacketWeight}")
    if p.RacketBalance:
        specs.append(f"Điểm cân bằng {p.RacketBalance}")
    if p.RacketStiffness:
        specs.append(f"Độ cứng {p.RacketStiffness}")
    if p.RacketMaxTension:
        specs.append(f"Sức căng tối đa {p.RacketMaxTension} LBS")
    specs_str = ", ".join(specs)
    return f"Tên: {p.Name}. Danh mục: {p.Category}. Thương hiệu: {p.Brand or 'Chính hãng'}. Giới tính: {p.Gender or 'Cả 2'}. {specs_str}. Mô tả: {p.Desc or ''}"

def extract_query_constraints(q_norm):
    """Nhận diện danh mục & màu sắc tường minh trong câu tìm kiếm tự nhiên."""
    tokens = q_norm.split()
    cat_keywords = {
        'ao': ['ao'],
        'quan': ['quan'],
        'vay': ['vay'],
        'giay': ['giay'],
        'vot': ['vot'],
        'balo': ['balo', 'tui'],
        'phu kien': ['vo', 'tat', 'quan can', 'cuoc', 'cau']
    }
    matched_cat = None
    for cat_key, kws in cat_keywords.items():
        if any(kw in tokens for kw in kws) or (cat_key == 'phu kien' and any(kw in q_norm for kw in kws)):
            matched_cat = cat_key
            break

    color_map = {
        'trang': ['trang', 'white'],
        'den': ['den', 'black'],
        'do': ['do', 'red'],
        'xanh': ['xanh', 'blue', 'green', 'navy'],
        'vang': ['vang', 'yellow', 'gold'],
        'xam': ['xam', 'gray', 'grey'],
        'tim': ['tim', 'purple'],
        'hong': ['hong', 'pink']
    }
    matched_colors = []
    for c_key, c_syns in color_map.items():
        if any(cs in tokens for cs in c_syns):
            matched_colors.append((c_key, c_syns))

    return matched_cat, matched_colors

def product_matches_color(p, color_syns):
    import re
    searchable = remove_vietnamese_tones(
        f"{p.Name or ''} {p.Colors or ''} {p.Image or ''}".lower()
    )
    tokens = set(re.findall(r'[a-z0-9]+', searchable))
    return any(cs in tokens for cs in color_syns)

def semantic_search_products(query_text, all_prods):
    """
    Hybrid Semantic Search: Kết hợp Gemini Embedding + Attribute-Aware Ranking (Danh mục & Màu sắc)
    Trả về (matched_ids_ordered, score_dict, search_mode)
    """
    q_norm = remove_vietnamese_tones(query_text.lower()).strip()
    matched_cat, matched_colors = extract_query_constraints(q_norm)
    score_dict = {}

    # Lọc ứng viên theo danh mục nếu người dùng chỉ rõ danh mục (VD: "áo", "quần", "giày", "vợt")
    candidate_prods = all_prods
    if matched_cat:
        cat_filtered = []
        for p in all_prods:
            p_cat_norm = remove_vietnamese_tones((p.Category or '').lower())
            p_name_norm = remove_vietnamese_tones((p.Name or '').lower())
            if matched_cat == 'vot' and 'vot' in p_cat_norm:
                cat_filtered.append(p)
            elif matched_cat == 'ao' and ('ao' in p_cat_norm or p_name_norm.startswith('ao ')):
                cat_filtered.append(p)
            elif matched_cat == 'quan' and ('quan' in p_cat_norm or 'quan ' in p_name_norm):
                cat_filtered.append(p)
            elif matched_cat == 'vay' and ('vay' in p_cat_norm or 'vay ' in p_name_norm):
                cat_filtered.append(p)
            elif matched_cat == 'giay' and 'giay' in p_cat_norm:
                cat_filtered.append(p)
            elif matched_cat == 'balo' and ('balo' in p_cat_norm or 'tui' in p_name_norm):
                cat_filtered.append(p)
            elif matched_cat == 'phu kien' and 'phu kien' in p_cat_norm:
                cat_filtered.append(p)
        if cat_filtered:
            candidate_prods = cat_filtered

    # Nếu người dùng chỉ rõ tiểu mục cụ thể trong phụ kiện / trang phục (vớ, tất, quấn cán, cước, váy)
    sub_tokens = q_norm.split()
    sub_filtered = None
    if 'vo' in sub_tokens or 'tat' in sub_tokens:
        sub_filtered = [p for p in candidate_prods if any(k in remove_vietnamese_tones((p.Name or '').lower()).split() for k in ['vo', 'tat', 'sock', 'socks'])]
    elif 'quan can' in q_norm or 'lot can' in q_norm:
        sub_filtered = [p for p in candidate_prods if any(k in remove_vietnamese_tones((p.Name or '').lower()) for k in ['quan can', 'lot can', 'quan lot can'])]
    elif 'cuoc' in sub_tokens:
        sub_filtered = [p for p in candidate_prods if 'cuoc' in remove_vietnamese_tones((p.Name or '').lower())]

    if sub_filtered:
        candidate_prods = sub_filtered

    # Nếu người dùng chỉ rõ màu sắc (VD: "áo màu trắng"), ưu tiên/lọc các sản phẩm có màu đó
    if matched_colors:
        color_filtered = [
            p for p in candidate_prods
            if any(product_matches_color(p, c_syns) for _, c_syns in matched_colors)
        ]
        if color_filtered:
            candidate_prods = color_filtered

    # 1. Thử dùng Gemini Embedding Vector Search trên tập ứng viên
    api_key = os.getenv('GEMINI_API_KEY')
    if api_key and candidate_prods:
        try:
            import google.generativeai as genai
            genai.configure(api_key=api_key)
            embed_model = 'models/gemini-embedding-001'

            # Embed các sản phẩm chưa có hoặc đã đổi text
            texts_to_embed = []
            prods_to_embed = []
            for p in candidate_prods:
                sem_text = build_product_semantic_text(p)
                cached = PRODUCT_EMBEDDING_CACHE.get(p.ProductID)
                if not cached or cached[0] != sem_text:
                    texts_to_embed.append(sem_text)
                    prods_to_embed.append((p.ProductID, sem_text))

            if texts_to_embed:
                res_batch = genai.embed_content(model=embed_model, content=texts_to_embed)
                embeddings = res_batch.get('embedding', [])
                if embeddings and isinstance(embeddings[0], list):
                    for (pid, sem_text), vec in zip(prods_to_embed, embeddings):
                        PRODUCT_EMBEDDING_CACHE[pid] = (sem_text, vec)
                elif embeddings and len(prods_to_embed) == 1:
                    pid, sem_text = prods_to_embed[0]
                    PRODUCT_EMBEDDING_CACHE[pid] = (sem_text, embeddings)

            # Embed câu truy vấn
            q_res = genai.embed_content(model=embed_model, content=query_text)
            q_vec = q_res.get('embedding', [])

            if q_vec:
                for p in candidate_prods:
                    cached = PRODUCT_EMBEDDING_CACHE.get(p.ProductID)
                    if cached:
                        sim = cosine_similarity(q_vec, cached[1])
                        full_norm = remove_vietnamese_tones(build_product_semantic_text(p).lower())
                        name_norm = remove_vietnamese_tones((p.Name or '').lower())
                        if q_norm in name_norm:
                            sim += 0.25
                        if matched_colors and any(product_matches_color(p, c_syns) for _, c_syns in matched_colors):
                            sim += 0.20
                        for tok in q_norm.split():
                            if len(tok) >= 3 and tok in full_norm:
                                sim += 0.04
                        score_dict[p.ProductID] = min(99, round(sim * 100))

                sorted_items = sorted(score_dict.items(), key=lambda x: x[1], reverse=True)
                if matched_cat or matched_colors:
                    matched = [pid for pid, _ in sorted_items][:12]
                else:
                    top_score = sorted_items[0][1] if sorted_items else 0
                    threshold = max(62, top_score - 15)
                    matched = [pid for pid, sc in sorted_items if sc >= threshold][:12]
                if not matched and sorted_items:
                    matched = [pid for pid, _ in sorted_items[:6]]
                return matched, score_dict, 'gemini_embedding'
        except Exception as e:
            print(f"Semantic Search Embedding fallback: {e}")

    # 2. Fallback: Vietnamese Badminton Semantic Mapping + Keyword Scoring
    semantic_synonyms = {
        'moi choi': ['de danh', 'can bang', 'nhe dau', 'deo', 'trung binh', '4u', '5u'],
        'tay yeu': ['nhe dau', 'deo', '5u', '4u', 'tro luc'],
        'nu': ['nhe dau', 'can bang', 'deo', '5u', '4u', 'vay', 'nu'],
        'dap cau': ['nang dau', 'cung', 'smash', 'tan cong', '3u', 'astrox', 'axforce'],
        'tan cong': ['nang dau', 'cung', 'smash', '3u', 'astrox', 'axforce'],
        'phong thu': ['nhe dau', 'can bang', 'phan tat', 'nanoflare', 'halbertec'],
        'phan tat': ['nhe dau', 'toc do', 'nanoflare'],
        'toan dien': ['can bang', 'trung binh', 'halbertec', 'arcsaber'],
        'em chan': ['giay', 'shb', 'chong lat', 'bam san'],
        'thoang mat': ['ao', 'quan', 'tham hut', 'co gian']
    }

    expanded_terms = set(q_norm.split())
    for key_phrase, syns in semantic_synonyms.items():
        if key_phrase in q_norm:
            expanded_terms.update(syns)

    for p in candidate_prods:
        full_norm = remove_vietnamese_tones(build_product_semantic_text(p).lower())
        name_norm = remove_vietnamese_tones((p.Name or '').lower())
        sc = 0
        if q_norm in name_norm:
            sc += 85
        elif q_norm in full_norm:
            sc += 70
        if matched_colors and any(product_matches_color(p, c_syns) for _, c_syns in matched_colors):
            sc += 65
        for term in expanded_terms:
            if len(term) >= 2 and term in full_norm:
                sc += 15
        if sc > 0:
            score_dict[p.ProductID] = min(98, sc)

    sorted_items = sorted(score_dict.items(), key=lambda x: x[1], reverse=True)
    matched = [pid for pid, _ in sorted_items]
    return matched, score_dict, 'semantic_fallback'

@app.route('/product')
def product():
    q = request.args.get('q', '').strip()
    category_filter = request.args.get('category', '').strip()
    brand_filter = request.args.get('brand', '').strip()
    sort_by = request.args.get('sort', '').strip()
    page = request.args.get('page', 1, type=int)
    min_price = request.args.get('min_price', type=int)
    max_price = request.args.get('max_price', type=int)
    size = request.args.get('size', '').strip().upper()
    gender = request.args.get('gender', '').strip()
    is_sale = request.args.get('is_sale', '') == 'true'
    
    # Bộ lọc chuyên sâu thông số vợt cầu lông
    racket_weight = request.args.get('racket_weight', '').strip().upper()
    racket_balance = request.args.get('racket_balance', '').strip()
    racket_stiffness = request.args.get('racket_stiffness', '').strip()
    racket_min_tension = request.args.get('racket_min_tension', type=int)
    
    query = Product.query
    semantic_scores = {}
    semantic_order = []
    search_mode = ''
    
    if q:
        track_behavior(
            db, UserBehavior, User,
            user_email=session.get('user_email'),
            session_obj=session,
            action_type='search',
            meta_info=q,
        )
        all_prods = Product.query.all()
        semantic_order, semantic_scores, search_mode = semantic_search_products(q, all_prods)
        if semantic_order:
            query = query.filter(Product.ProductID.in_(semantic_order))
        else:
            query = query.filter(Product.ProductID == -1)
    if any([category_filter, brand_filter, racket_weight, racket_balance, racket_stiffness, racket_min_tension]):
        filter_meta = " | ".join(
            [str(x) for x in [category_filter, brand_filter, racket_weight, racket_balance, racket_stiffness, racket_min_tension] if x]
        )
        track_behavior(
            db, UserBehavior, User,
            user_email=session.get('user_email'),
            session_obj=session,
            action_type='filter',
            meta_info=filter_meta,
        )
    if category_filter:
        if category_filter.lower() in ['vợt', 'vợt cầu lông']:
            query = query.filter(Product.Category.ilike('%vợt%'))
        else:
            query = query.filter(Product.Category == category_filter)
    if brand_filter:
        query = query.filter(Product.Brand == brand_filter)
        
    if min_price is not None:
        query = query.filter(Product.PriceRaw >= min_price)
    if max_price is not None:
        query = query.filter(Product.PriceRaw <= max_price)
    if size and size != 'ALL':
        query = query.filter(Product.Sizes.ilike(f'%{size}%'))
    if gender and gender.lower() != 'all':
        g_lower = gender.lower()
        if g_lower in ['nam']:
            query = query.filter(Product.Gender.in_(['Nam', 'Cả 2']))
        elif g_lower in ['nu', 'nữ']:
            query = query.filter(Product.Gender.in_(['Nữ', 'Cả 2']))
        elif g_lower in ['cả 2', 'ca 2', 'both']:
            query = query.filter(Product.Gender == 'Cả 2')
    if is_sale:
        query = query.filter(Product.IsSale == True)
        
    # Lọc thông số vợt
    if racket_weight and racket_weight != 'ALL':
        query = query.filter(Product.RacketWeight.ilike(f'%{racket_weight}%'))
    if racket_balance and racket_balance != 'ALL':
        query = query.filter(Product.RacketBalance == racket_balance)
    if racket_stiffness and racket_stiffness != 'ALL':
        query = query.filter(Product.RacketStiffness == racket_stiffness)
    if racket_min_tension:
        query = query.filter(Product.RacketMaxTension >= racket_min_tension)
        
    if sort_by == 'price_asc':
        query = query.order_by(Product.PriceRaw.asc())
    elif sort_by == 'price_desc':
        query = query.order_by(Product.PriceRaw.desc())
    elif sort_by == 'newest':
        query = query.order_by(Product.ProductID.desc())
    elif q and semantic_order:
        from sqlalchemy import case
        order_case = case({pid: idx for idx, pid in enumerate(semantic_order)}, value=Product.ProductID)
        query = query.order_by(order_case.asc())
    else:
        # Sort using database CASE for correct cross-page pagination
        from sqlalchemy import case
        category_order = case(
            (Product.Category.ilike('%áo%'), 1),
            (Product.Category.ilike('%quần%'), 2),
            (Product.Category.ilike('%giày%'), 3),
            (Product.Category.ilike('%vợt%'), 4),
            (Product.Category.ilike('%balo%'), 5),
            (Product.Category.ilike('%phụ kiện%'), 6),
            else_=99
        )
        query = query.order_by(category_order.asc(), Product.ProductID.desc())
        
    pagination = query.paginate(page=page, per_page=12, error_out=False)
    
    # If no sort was specified, sort by semantic score if searching, else by category weight
    if q and not sort_by and semantic_scores:
        products_dict = [p.to_dict() for p in pagination.items]
        for pd in products_dict:
            pd['semantic_score'] = semantic_scores.get(pd['ProductID'], 0)
        products_dict.sort(key=lambda x: x.get('semantic_score', 0), reverse=True)
    elif not sort_by:
        products_dict = sort_products_by_category([p.to_dict() for p in pagination.items])
    else:
        products_dict = [p.to_dict() for p in pagination.items]
        if q and semantic_scores:
            for pd in products_dict:
                pd['semantic_score'] = semantic_scores.get(pd['ProductID'], 0)
        
    categories = Category.query.all()
    brands = Brand.query.all()
    return render_with_user('product.html', products=products_dict, pagination=pagination, categories=categories, 
                           brands=brands,
                           q=q, 
                           search_mode=search_mode,
                           current_category=category_filter, 
                           current_brand=brand_filter,
                           current_sort=sort_by,
                           min_price=min_price,
                           max_price=max_price,
                           current_size=size,
                           current_gender=gender,
                           is_sale=is_sale,
                           current_racket_weight=racket_weight,
                           current_racket_balance=racket_balance,
                           current_racket_stiffness=racket_stiffness,
                           current_racket_min_tension=racket_min_tension)

REVIEW_NLP_CACHE = {}

def analyze_product_reviews_nlp(product_id, product_name, reviews):
    """
    NLP Phân tích Review & Aspect-based Sentiment Analysis
    """
    if not reviews:
        return None

    rev_count = len(reviews)
    cached = REVIEW_NLP_CACHE.get(product_id)
    if cached and cached[0] == rev_count:
        return cached[1]

    # 1. Thử phân tích chuyên sâu bằng Gemini NLP
    api_key = os.getenv('GEMINI_API_KEY')
    if api_key:
        try:
            import google.generativeai as genai
            import json
            genai.configure(api_key=api_key)
            model = genai.GenerativeModel('gemini-2.5-flash')

            reviews_text = ""
            for idx, r in enumerate(reviews[:30], 1):
                reviews_text += f"{idx}. [{r.Rating} sao] {r.Comment}\n"

            prompt = f"""Bạn là chuyên gia NLP thực hiện Aspect-based Sentiment Analysis (Phân tích cảm xúc theo khía cạnh) cho các đánh giá của sản phẩm "{product_name}".

DANH SÁCH BÌNH LUẬN KHÁCH HÀNG:
{reviews_text}

NHIỆM VỤ:
Phân tích các bình luận trên theo 4 khía cạnh:
1. "Chất lượng & Độ bền"
2. "Cảm giác sử dụng / Form dáng"
3. "Giá cả & Đáng tiền"
4. "Dịch vụ & Giao hàng"

Trả về DUY NHẤT một chuỗi JSON hợp lệ (không bọc ```json) theo đúng cấu trúc:
{{
  "overall_positive": 92,
  "summary": "Tóm tắt ngắn gọn 2 câu về cảm nhận chung của người mua.",
  "aspects": [
    {{"name": "Chất lượng & Độ bền", "positive_pct": 95, "mention_count": 3, "label": "Rất tích cực"}},
    {{"name": "Cảm giác sử dụng / Form dáng", "positive_pct": 85, "mention_count": 2, "label": "Tích cực"}},
    {{"name": "Giá cả & Đáng tiền", "positive_pct": 80, "mention_count": 1, "label": "Khá tốt"}},
    {{"name": "Dịch vụ & Giao hàng", "positive_pct": 95, "mention_count": 2, "label": "Rất tích cực"}}
  ],
  "pros": ["Ưu điểm 1 ngắn gọn", "Ưu điểm 2 ngắn gọn"],
  "cons": ["Điểm cần lưu ý 1 (nếu không có ghi 'Chưa ghi nhận nhược điểm đáng kể')"]
}}"""
            resp = model.generate_content(prompt, generation_config={"response_mime_type": "application/json"})
            raw_text = resp.text.strip()
            ai_result = json.loads(raw_text)
            ai_result['source'] = 'gemini_nlp'
            ai_result['total_reviews'] = rev_count
            REVIEW_NLP_CACHE[product_id] = (rev_count, ai_result)
            return ai_result
        except Exception as e:
            print(f"NLP Review Gemini fallback: {e}")

    # 2. Fallback: Vietnamese Lexicon Aspect-based Sentiment Analyzer
    aspect_keywords = {
        "Chất lượng & Độ bền": ["chat luong", "ben", "chac chan", "xin", "dep", "chinh hang", "nuoc son", "khung", "vai"],
        "Cảm giác sử dụng / Form dáng": ["dam tay", "thoat tay", "tieng no", "nhe", "em", "form", "vua", "cung", "nang", "deo", "danh"],
        "Giá cả & Đáng tiền": ["gia", "xung dang", "re", "dat", "cao", "hop ly", "tien"],
        "Dịch vụ & Giao hàng": ["giao hang", "dong goi", "can than", "nhanh", "tu van", "nhiet tinh", "shop"]
    }
    pos_words = ["tot", "ngon", "dep", "ben", "chac", "xin", "nhanh", "can than", "xung dang", "dam tay", "thoat", "vang", "em", "ok", "tuyet"]
    neg_words = ["te", "xau", "hong", "cham", "dat", "kho danh", "moi tay", "hoi nang", "hoi cung", "loi", "kem"]

    avg_rating = sum(r.Rating for r in reviews) / rev_count
    base_pos = min(98, max(40, int((avg_rating / 5.0) * 100)))

    aspects_out = []
    for asp_name, kws in aspect_keywords.items():
        mentions = 0
        pos_hits = 0
        neg_hits = 0
        for r in reviews:
            cmt_norm = remove_vietnamese_tones((r.Comment or '').lower())
            if any(kw in cmt_norm for kw in kws):
                mentions += 1
                if any(pw in cmt_norm for pw in pos_words) or r.Rating >= 4:
                    pos_hits += 1
                if any(nw in cmt_norm for nw in neg_words) or r.Rating <= 2:
                    neg_hits += 1
        if mentions > 0:
            pct = int((pos_hits / max(1, pos_hits + neg_hits)) * 100)
        else:
            pct = base_pos
        label = "Rất tích cực" if pct >= 85 else ("Tích cực" if pct >= 65 else "Trung tính")
        aspects_out.append({
            "name": asp_name,
            "positive_pct": pct,
            "mention_count": mentions,
            "label": label
        })

    pros = []
    cons = []
    for r in reviews:
        cmt = (r.Comment or '').strip()
        if r.Rating >= 4 and cmt and len(pros) < 3:
            pros.append(cmt[:110] + ("..." if len(cmt) > 110 else ""))
        elif r.Rating <= 3 and cmt and len(cons) < 2:
            cons.append(cmt[:110] + ("..." if len(cmt) > 110 else ""))
    if not pros:
        pros = ["Sản phẩm được khách hàng đánh giá tích cực về chất lượng tổng thể."]
    if not cons:
        cons = ["Chưa ghi nhận nhược điểm đáng kể từ người mua."]

    fallback_res = {
        "overall_positive": base_pos,
        "summary": f"Dựa trên {rev_count} đánh giá thực tế (trung bình {avg_rating:.1f}/5 sao), đa số khách hàng hài lòng với chất lượng hoàn thiện và trải nghiệm sử dụng của {product_name}.",
        "aspects": aspects_out,
        "pros": pros,
        "cons": cons,
        "source": "lexicon_nlp",
        "total_reviews": rev_count
    }
    REVIEW_NLP_CACHE[product_id] = (rev_count, fallback_res)
    return fallback_res

def get_cross_sell_recommendations(product, limit=4):
    """
    Gợi ý Giày / Phụ kiện / Trang phục phù hợp (Cross-sell Recommendation)
    """
    cat_lower = (product.Category or '').lower()
    brand_lower = (product.Brand or '').lower().strip()
    gender = product.Gender or 'Cả 2'
    racket_balance = (product.RacketBalance or '').lower()

    # Xác định các danh mục mục tiêu phù hợp để phối bộ
    if 'vợt' in cat_lower:
        target_cats = ['giày', 'phụ kiện', 'balo']
    elif 'giày' in cat_lower:
        target_cats = ['phụ kiện', 'vợt', 'áo', 'quần']
    elif 'áo' in cat_lower:
        target_cats = ['quần', 'giày', 'phụ kiện']
    elif 'quần' in cat_lower or 'váy' in cat_lower:
        target_cats = ['áo', 'giày', 'phụ kiện']
    else:
        target_cats = ['vợt', 'giày', 'áo']

    candidates = Product.query.filter(
        Product.ProductID != product.ProductID,
        db.or_(Product.Stock > 0, Product.Stock.is_(None))
    ).all()

    scored = []
    for cand in candidates:
        c_cat = (cand.Category or '').lower()
        if not any(tc in c_cat for tc in target_cats):
            continue

        score = 50
        reasons = []

        # Ưu tiên danh mục đầu tiên trong target_cats (VD: xem vợt -> ưu tiên Giày & Phụ kiện)
        for idx, tc in enumerate(target_cats):
            if tc in c_cat:
                score += (3 - idx) * 15
                break

        # Khớp thương hiệu đồng bộ
        c_brand = (cand.Brand or '').lower().strip()
        if brand_lower and c_brand and brand_lower == c_brand:
            score += 20
            reasons.append(f"Đồng bộ chính hãng {cand.Brand}")

        # Khớp giới tính nếu là trang phục/giày
        if cand.Gender == gender or cand.Gender == 'Cả 2':
            score += 5

        # Gắn lý do ngữ nghĩa chuyên môn cầu lông
        c_name_lower = (cand.Name or '').lower()
        if 'vợt' in cat_lower:
            if 'giày' in c_cat:
                if 'nặng đầu' in racket_balance:
                    reasons.append("Giảm chấn bảo vệ cổ chân khi bật nhảy Smash")
                elif 'nhẹ đầu' in racket_balance:
                    reasons.append("Đế bám sân hỗ trợ di chuyển phản tạt tốc độ")
                else:
                    reasons.append("Giày chuyên dụng chống lật cổ chân khi đánh cầu")
            elif 'quấn cán' in c_name_lower or 'lót cán' in c_name_lower:
                reasons.append("Tăng độ bám & thấm hút mồ hôi tay cầm vợt")
            elif 'balo' in c_cat or 'túi' in c_name_lower:
                reasons.append("Ngăn cách nhiệt bảo vệ khung vợt an toàn")
            elif 'phụ kiện' in c_cat:
                reasons.append("Phụ kiện thiết yếu không thể thiếu khi ra sân")
        elif 'giày' in cat_lower:
            if 'vớ' in c_name_lower or 'tất' in c_name_lower or 'phụ kiện' in c_cat:
                reasons.append("Kết hợp cùng giày giúp êm chân & chống phồng rộp")
            elif 'vợt' in c_cat:
                reasons.append("Cặp bài trùng hoàn hảo cùng đôi giày của bạn")
        elif 'áo' in cat_lower and ('quần' in c_cat or 'váy' in c_cat):
            reasons.append("Phối bộ trang phục thi đấu đồng điệu")
        elif ('quần' in cat_lower or 'váy' in cat_lower) and 'áo' in c_cat:
            reasons.append("Áo thoáng khí phối chuẩn cùng quần/váy")

        if not reasons:
            reasons.append("Thường được người chơi cầu lông mua kèm")

        p_dict = cand.to_dict()
        p_dict['cross_sell_reason'] = reasons[0]
        scored.append((score, c_cat, p_dict))

    # Sắp xếp điểm cao xuống thấp, nhưng cố gắng lấy đa dạng danh mục (không toàn 1 loại)
    scored.sort(key=lambda x: x[0], reverse=True)
    selected = []
    cat_counts = {}
    for _, c_cat, p_dict in scored:
        if len(selected) >= limit:
            break
        if cat_counts.get(c_cat, 0) < 2:
            selected.append(p_dict)
            cat_counts[c_cat] = cat_counts.get(c_cat, 0) + 1

    # Nếu chưa đủ limit thì bù thêm
    if len(selected) < limit:
        selected_ids = {s['ProductID'] for s in selected}
        for _, _, p_dict in scored:
            if len(selected) >= limit:
                break
            if p_dict['ProductID'] not in selected_ids:
                selected.append(p_dict)

    return selected

@app.route('/api/cross-sell/<product_id>')
def api_cross_sell(product_id):
    product = Product.query.filter_by(ID_String=product_id).first()
    if not product and product_id.isdigit():
        product = Product.query.get(int(product_id))
    if not product:
        return {"success": False, "message": "Product not found"}, 404
    recs = get_cross_sell_recommendations(product, limit=4)
    return {"success": True, "recommendations": recs}

@app.route('/detail/<product_id>')
def detail(product_id):
    product = Product.query.filter_by(ID_String=product_id).first()
    if not product and product_id.isdigit():
        product = Product.query.get(int(product_id))
    if not product:
        return "Không tìm thấy sản phẩm", 404
    track_behavior(
        db, UserBehavior, User,
        user_email=session.get('user_email'),
        session_obj=session,
        product_id=product.ProductID,
        action_type='view',
        meta_info=f"{product.Category} | {product.Brand}",
    )
    related_products_db = Product.query.filter(Product.Category == product.Category, Product.ProductID != product.ProductID).order_by(Product.ProductID.desc()).limit(4).all()
    products = [p.to_dict() for p in related_products_db]
    cross_sell_products = get_cross_sell_recommendations(product, limit=4)
    all_products = [p.to_dict() for p in Product.query.all()]
    reviews = Review.query.filter_by(ProductID=product.ProductID).order_by(Review.CreatedAt.desc()).all()
    review_analysis = analyze_product_reviews_nlp(product.ProductID, product.Name, reviews)
    return render_with_user('detail.html', product=product.to_dict(), products=products, cross_sell_products=cross_sell_products, all_products=all_products, reviews=reviews, review_analysis=review_analysis)

@app.route('/detail/<product_id>/review', methods=['POST'])
def add_review(product_id):
    if not session.get('user_email'):
        flash('Bạn phải đăng nhập để đánh giá.', 'danger')
        return redirect(url_for('detail', product_id=product_id))

    product = Product.query.filter_by(ID_String=product_id).first()
    user = User.query.filter_by(Email=session.get('user_email')).first()
    if not product or not user:
        return "Not found", 404
        
    has_purchased = Order.query.join(OrderItem).filter(
        Order.UserID == user.UserID,
        OrderItem.ProductID == product.ProductID,
        Order.Status == 'Hoàn thành'
    ).first()
    
    if not has_purchased:
        flash('Bạn cần mua và nhận sản phẩm này thành công để có thể đánh giá!', 'warning')
        return redirect(url_for('detail', product_id=product_id))
        
    rating = int(request.form.get('rating', 5))
    comment = request.form.get('comment', '')
    
    review = Review(ProductID=product.ProductID, UserID=user.UserID, Rating=rating, Comment=comment)
    db.session.add(review)
    db.session.commit()
    
    flash('Cảm ơn bạn đã đánh giá!', 'success')
    return redirect(url_for('detail', product_id=product_id))

# === ADMIN ROUTES ===
import os

ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp', 'jfif'}

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def get_img_subfolders(app):
    img_dir = os.path.join(app.static_folder, 'img')
    subfolders = []
    if os.path.exists(img_dir):
        for name in os.listdir(img_dir):
            if os.path.isdir(os.path.join(img_dir, name)):
                subfolders.append(name)
    return subfolders

from sqlalchemy import func

@app.route('/admin')
@admin_required
def admin_dashboard():
    products = [p.to_dict() for p in Product.query.all()]
    
    total_revenue = db.session.query(func.sum(Order.TotalAmount)).filter(Order.Status.in_(['Hoàn thành', 'Đã thanh toán (VNPay)'])).scalar() or 0
    total_orders = Order.query.filter(Order.Status != 'Đã hủy', Order.Status != 'Đã hủy (Quá hạn VNPay)', Order.Status != 'Thanh toán thất bại').count()
    total_users = User.query.filter(User.Role == 'user').count()
    
    top_products = db.session.query(
        Product.ProductID, 
        Product.Name, 
        Product.Image, 
        Product.Price,
        func.sum(OrderItem.Quantity).label('total_sold')
    ).join(OrderItem, Product.ProductID == OrderItem.ProductID) \
     .join(Order, Order.OrderID == OrderItem.OrderID) \
     .filter(Order.Status.in_(['Hoàn thành', 'Đã thanh toán (VNPay)'])) \
     .group_by(Product.ProductID, Product.Name, Product.Image, Product.Price) \
     .order_by(func.sum(OrderItem.Quantity).desc()) \
     .limit(5).all()
     
    return render_with_user('admin/dashboard.html', products=products, total_revenue=total_revenue, total_orders=total_orders, total_users=total_users, top_products=top_products)

@app.route('/admin/product/add', methods=['GET', 'POST'])
@admin_required
def admin_add_product():
    categories = Category.query.all()
    brands = Brand.query.all()
    img_folders = get_img_subfolders(app)
    if request.method == 'POST':
        id_str = request.form.get('id_str')
        name = request.form.get('name')
        desc = request.form.get('desc')
        price = request.form.get('price')
        
        price_raw_str = request.form.get('price_raw', '0')
        price_raw_clean = ''.join(c for c in price_raw_str if c.isdigit())
        price_raw_int = int(price_raw_clean) if price_raw_clean else 0
        
        category = request.form.get('category')
        brand = request.form.get('brand', '').strip()
        sizes = request.form.get('sizes', '')
        colors = request.form.get('colors', '')
        if category in ['Vợt', 'Phụ kiện']:
            sizes = ''
        gender = request.form.get('gender', 'Cả 2')
        is_sale = request.form.get('is_sale') == 'on'
        discount_percent = int(request.form.get('discount_percent', 0) or 0)
        stock = int(request.form.get('stock', 100) or 100)
        
        sale_end_time_str = request.form.get('sale_end_time')
        sale_end_time = None
        if sale_end_time_str:
            try:
                sale_end_time = datetime.strptime(sale_end_time_str, '%Y-%m-%dT%H:%M')
            except ValueError:
                pass
        import os
        from werkzeug.utils import secure_filename
        
        target_folder = request.form.get('target_folder', '').strip()
        save_dir = os.path.join(app.static_folder, 'img', target_folder) if target_folder else os.path.join(app.static_folder, 'img')
        
        image = request.form.get('image', '')
        if 'image_file' in request.files:
            file = request.files['image_file']
            if file and file.filename != '':
                if not allowed_file(file.filename):
                    flash('Định dạng ảnh không hợp lệ!', 'danger')
                    return redirect(request.url)
                filename = secure_filename(file.filename)
                filepath = os.path.join(save_dir, filename)
                file.save(filepath)
                image = f"{target_folder}/{filename}" if target_folder else filename
                
        additional_images = []
        if 'additional_image_files' in request.files:
            files = request.files.getlist('additional_image_files')
            for f in files:
                if f and f.filename != '':
                    if not allowed_file(f.filename):
                        continue
                    fname = secure_filename(f.filename)
                    fpath = os.path.join(save_dir, fname)
                    f.save(fpath)
                    additional_images.append(f"{target_folder}/{fname}" if target_folder else fname)
        add_img_str = ','.join(additional_images)
        
        # Thông số kỹ thuật vợt cầu lông
        racket_weights = request.form.getlist('racket_weight')
        racket_weight_str = ', '.join([w.strip() for w in racket_weights if w.strip()])
        racket_balance = request.form.get('racket_balance', '').strip()
        racket_stiffness = request.form.get('racket_stiffness', '').strip()
        racket_max_tension_str = request.form.get('racket_max_tension', '').strip()
        racket_max_tension = int(racket_max_tension_str) if racket_max_tension_str.isdigit() else None
        
        is_racket = 'vợt' in (category or '').lower()
        if not is_racket:
            racket_weight_str = None
            racket_balance = None
            racket_stiffness = None
            racket_max_tension = None
            
        new_prod = Product(
            ID_String=id_str, Name=name, Brand=brand, Image=image, Desc=desc, 
            Price=price, PriceRaw=price_raw_int, Category=category, Sizes=sizes, Colors=colors, 
            AdditionalImages=add_img_str, Gender=gender, IsSale=is_sale, DiscountPercent=discount_percent, 
            SaleEndTime=sale_end_time, Stock=stock,
            RacketWeight=racket_weight_str, RacketBalance=racket_balance, 
            RacketStiffness=racket_stiffness, RacketMaxTension=racket_max_tension
        )
        db.session.add(new_prod)
        db.session.flush()

        # Tự động tạo bản ghi ProductSizes nếu sản phẩm có kích cỡ
        if new_prod.Sizes:
            size_list = [s.strip() for s in new_prod.Sizes.split(',') if s.strip()]
            if size_list:
                per_size = stock // len(size_list)
                remainder = stock % len(size_list)
                for idx, s in enumerate(size_list):
                    s_stock = per_size + (remainder if idx == 0 else 0)
                    db.session.add(ProductSize(ProductID=new_prod.ProductID, Size=s, Stock=s_stock))

        db.session.commit()
        flash('Đã thêm sản phẩm!', 'success')
        return redirect(url_for('admin_dashboard'))
    return render_with_user('admin/product_form.html', product=None, categories=categories, brands=brands, img_folders=img_folders)

@app.route('/admin/product/edit/<int:id>', methods=['GET', 'POST'])
@admin_required
def admin_edit_product(id):
    product = Product.query.get_or_404(id)
    categories = Category.query.all()
    brands = Brand.query.all()
    img_folders = get_img_subfolders(app)
    if request.method == 'POST':
        product.ID_String = request.form.get('id_str')
        product.Name = request.form.get('name')
        product.Brand = request.form.get('brand', '').strip()
        import os
        from werkzeug.utils import secure_filename
        
        target_folder = request.form.get('target_folder', '').strip()
        save_dir = os.path.join(app.static_folder, 'img', target_folder) if target_folder else os.path.join(app.static_folder, 'img')
            
        if 'image_file' in request.files:
            file = request.files['image_file']
            if file and file.filename != '':
                if not allowed_file(file.filename):
                    flash('Định dạng ảnh không hợp lệ!', 'danger')
                    return redirect(request.url)
                filename = secure_filename(file.filename)
                filepath = os.path.join(save_dir, filename)
                file.save(filepath)
                product.Image = f"{target_folder}/{filename}" if target_folder else filename
            
        if request.form.get('clear_additional_images') == 'on':
            additional_images = []
        else:
            additional_images = product.AdditionalImages.split(',') if product.AdditionalImages else []
            
        if 'additional_image_files' in request.files:
            files = request.files.getlist('additional_image_files')
            for f in files:
                if f and f.filename != '':
                    if not allowed_file(f.filename):
                        continue
                    fname = secure_filename(f.filename)
                    rel_path = f"{target_folder}/{fname}" if target_folder else fname
                    if rel_path not in additional_images:
                        fpath = os.path.join(save_dir, fname)
                        f.save(fpath)
                        additional_images.append(rel_path)
        product.AdditionalImages = ','.join([x for x in additional_images if x])
            
        product.Desc = request.form.get('desc')
        product.Price = request.form.get('price')
        
        price_raw_str = request.form.get('price_raw', '0')
        price_raw_clean = ''.join(c for c in price_raw_str if c.isdigit())
        product.PriceRaw = int(price_raw_clean) if price_raw_clean else 0
        
        product.Category = request.form.get('category')
        product.Sizes = request.form.get('sizes', '')
        product.Colors = request.form.get('colors', '')
        if product.Category in ['Vợt', 'Phụ kiện']:
            product.Sizes = ''
            
        product.Gender = request.form.get('gender', 'Cả 2')
        product.IsSale = request.form.get('is_sale') == 'on'
        product.DiscountPercent = int(request.form.get('discount_percent', 0) or 0)
        product.Stock = int(request.form.get('stock', 100) or 100)
        
        sale_end_time_str = request.form.get('sale_end_time')
        if sale_end_time_str:
            try:
                product.SaleEndTime = datetime.strptime(sale_end_time_str, '%Y-%m-%dT%H:%M')
            except ValueError:
                pass
        else:
            product.SaleEndTime = None
            
        # Thông số kỹ thuật vợt cầu lông
        racket_weights = request.form.getlist('racket_weight')
        racket_weight_str = ', '.join([w.strip() for w in racket_weights if w.strip()])
        racket_balance = request.form.get('racket_balance', '').strip()
        racket_stiffness = request.form.get('racket_stiffness', '').strip()
        racket_max_tension_str = request.form.get('racket_max_tension', '').strip()
        racket_max_tension = int(racket_max_tension_str) if racket_max_tension_str.isdigit() else None

        is_racket = 'vợt' in (product.Category or '').lower()
        if is_racket:
            product.RacketWeight = racket_weight_str
            product.RacketBalance = racket_balance
            product.RacketStiffness = racket_stiffness
            product.RacketMaxTension = racket_max_tension
        else:
            product.RacketWeight = None
            product.RacketBalance = None
            product.RacketStiffness = None
            product.RacketMaxTension = None

        # Cập nhật và đồng bộ chi tiết kích cỡ (ProductSizes)
        new_size_list = [s.strip() for s in (product.Sizes or '').split(',') if s.strip()]
        for sv in product.size_variants:
            field_name = f'size_stock_{sv.Size}'
            if field_name in request.form:
                try:
                    sv.Stock = max(0, int(request.form.get(field_name, 0) or 0))
                except ValueError:
                    pass

        existing_sizes = {sv.Size for sv in product.size_variants}
        for s in new_size_list:
            if s not in existing_sizes:
                db.session.add(ProductSize(ProductID=product.ProductID, Size=s, Stock=0))
        
        for sv in list(product.size_variants):
            if sv.Size not in new_size_list:
                db.session.delete(sv)

        db.session.flush()
        if product.size_variants:
            product.Stock = sum(sv.Stock for sv in product.size_variants)

        db.session.commit()
        flash('Đã cập nhật sản phẩm', 'success')
        return redirect(url_for('admin_dashboard'))
    return render_with_user('admin/product_form.html', product=product, categories=categories, brands=brands, img_folders=img_folders)
    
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

@app.route('/admin/users/delete/<int:id>', methods=['POST'])
@admin_required
def admin_delete_user(id):
    user = User.query.get_or_404(id)
    if user.Email == 'admin@admin.com':
        flash('Không thể xóa tài khoản Admin mặc định hệ thống!', 'danger')
        return redirect(url_for('admin_users'))
        
    try:
        # Xóa các dữ liệu liên kết
        Review.query.filter_by(UserID=user.UserID).delete()
        UserVoucher.query.filter_by(UserID=user.UserID).delete()
        Wishlist.query.filter_by(UserID=user.UserID).delete()
        ReturnRequest.query.filter_by(UserID=user.UserID).delete()
        
        carts = Cart.query.filter_by(UserID=user.UserID).all()
        for cart in carts:
            CartItem.query.filter_by(CartID=cart.CartID).delete()
            db.session.delete(cart)
            
        orders = Order.query.filter_by(UserID=user.UserID).all()
        for order in orders:
            OrderItem.query.filter_by(OrderID=order.OrderID).delete()
            db.session.delete(order)
            
        # Cuối cùng xóa User
        db.session.delete(user)
        db.session.commit()
        flash(f'Đã xóa tài khoản {user.Name} thành công!', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Lỗi khi xóa tài khoản: {e}', 'danger')
        
    return redirect(url_for('admin_users'))


@app.route('/admin/vouchers', methods=['GET', 'POST'])
@admin_required
def admin_vouchers():
    if request.method == 'POST':
        code = request.form.get('code', '').strip().upper()
        desc = request.form.get('description', '')
        dtype = request.form.get('discount_type', 'amount')
        amt = int(request.form.get('discount_amount', 0))
        usage_limit_str = request.form.get('usage_limit', '').strip()
        usage_limit = int(usage_limit_str) if usage_limit_str.isdigit() else None
        min_order = int(request.form.get('min_order_value', 0) or 0)
        is_active = request.form.get('is_active') == 'on'
        expiry_date_str = request.form.get('expiry_date', '').strip()
        expiry_date = datetime.strptime(expiry_date_str, '%Y-%m-%d') if expiry_date_str else None
        
        if code:
            existing = Voucher.query.filter_by(Code=code).first()
            if existing:
                flash('Mã này đã tồn tại!', 'danger')
            else:
                db.session.add(Voucher(Code=code, Description=desc, DiscountType=dtype, DiscountAmount=amt, UsageLimit=usage_limit, MinOrderValue=min_order, IsActive=is_active, ExpiryDate=expiry_date))
                db.session.commit()
                flash('Đã thêm mã giảm giá!', 'success')
        return redirect(url_for('admin_vouchers'))
        
    vouchers = Voucher.query.all()
    return render_with_user('admin/vouchers.html', vouchers=vouchers)

@app.route('/admin/vouchers/edit/<int:id>', methods=['POST'])
@admin_required
def admin_edit_voucher(id):
    voucher = Voucher.query.get_or_404(id)
    
    code = request.form.get('code', '').strip().upper()
    if code and code != voucher.Code:
        existing = Voucher.query.filter_by(Code=code).first()
        if existing:
            flash('Mã này đã tồn tại!', 'danger')
            return redirect(url_for('admin_vouchers'))
        voucher.Code = code
        
    voucher.Description = request.form.get('description', '')
    voucher.DiscountType = request.form.get('discount_type', 'amount')
    voucher.DiscountAmount = int(request.form.get('discount_amount', 0))
    
    usage_limit_str = request.form.get('usage_limit', '').strip()
    voucher.UsageLimit = int(usage_limit_str) if usage_limit_str.isdigit() else None
    
    voucher.MinOrderValue = int(request.form.get('min_order_value', 0) or 0)
    voucher.IsActive = request.form.get('is_active') == 'on'
    
    expiry_date_str = request.form.get('expiry_date', '').strip()
    voucher.ExpiryDate = datetime.strptime(expiry_date_str, '%Y-%m-%d') if expiry_date_str else None
    
    db.session.commit()
    flash('Đã cập nhật mã giảm giá!', 'success')
    return redirect(url_for('admin_vouchers'))

@app.route('/admin/users/update_points/<int:id>', methods=['POST'])
@admin_required
def admin_update_user_points(id):
    user = User.query.get_or_404(id)
    new_points = request.form.get('points', type=int)
    new_spins = request.form.get('spins', type=int)
    
    if new_points is not None:
        user.Points = new_points
    if new_spins is not None:
        user.SpinsAvailable = new_spins
        
    db.session.commit()
    flash(f'Đã cập nhật điểm và lượt quay cho tài khoản {user.Email}', 'success')
    return redirect(url_for('admin_users'))

@app.route('/admin/vouchers/delete/<int:id>', methods=['POST'])
@admin_required
def admin_delete_voucher(id):
    v = Voucher.query.get_or_404(id)
    UserVoucher.query.filter_by(VoucherID=id).delete()
    db.session.delete(v)
    db.session.commit()
    flash('Đã xóa mã giảm giá!', 'success')
    return redirect(url_for('admin_vouchers'))

@app.route('/admin/categories/edit/<int:id>', methods=['POST'])
@admin_required
def admin_edit_category(id):
    cat = Category.query.get_or_404(id)
    new_name = request.form.get('name', '').strip()
    if not new_name:
        flash('Tên danh mục không được để trống!', 'danger')
        return redirect(url_for('admin_categories'))
    existing = Category.query.filter(Category.Name == new_name, Category.CategoryID != id).first()
    if existing:
        flash('Tên danh mục đã tồn tại!', 'danger')
        return redirect(url_for('admin_categories'))
    old_name = cat.Name
    cat.Name = new_name
    Product.query.filter_by(Category=old_name).update({"Category": new_name})
    db.session.commit()
    flash('Đã cập nhật tên danh mục thành công!', 'success')
    return redirect(url_for('admin_categories'))

@app.route('/admin/categories/delete/<int:id>', methods=['POST'])
@admin_required
def admin_delete_category(id):
    cat = Category.query.get_or_404(id)
    try:
        prod_count = Product.query.filter_by(Category=cat.Name).count()
        if prod_count > 0:
            flash(f'Không thể xóa danh mục này vì đang có {prod_count} sản phẩm thuộc danh mục.', 'danger')
            return redirect(url_for('admin_categories'))
        db.session.delete(cat)
        db.session.commit()
        flash('Đã xóa danh mục!', 'success')
    except Exception as e:
        db.session.rollback()
        flash('Lỗi khi xóa danh mục.', 'danger')
    return redirect(url_for('admin_categories'))

# === ADMIN BRANDS CRUD ===
@app.route('/admin/brands', methods=['GET', 'POST'])
@admin_required
def admin_brands():
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        description = request.form.get('description', '').strip()
        if not name:
            flash('Tên thương hiệu không được để trống!', 'danger')
            return redirect(url_for('admin_brands'))
        existing = Brand.query.filter_by(Name=name).first()
        if not existing:
            db.session.add(Brand(Name=name, Description=description))
            db.session.commit()
            flash('Đã thêm thương hiệu mới thành công!', 'success')
        else:
            flash('Thương hiệu đã tồn tại!', 'danger')
        return redirect(url_for('admin_brands'))

    brands = Brand.query.all()
    brands_data = []
    for b in brands:
        count = Product.query.filter_by(Brand=b.Name).count()
        brands_data.append({"brand": b, "prod_count": count})
    return render_with_user('admin/brands.html', brands_data=brands_data)

@app.route('/admin/brands/edit/<int:id>', methods=['POST'])
@admin_required
def admin_edit_brand(id):
    b = Brand.query.get_or_404(id)
    new_name = request.form.get('name', '').strip()
    new_desc = request.form.get('description', '').strip()
    if not new_name:
        flash('Tên thương hiệu không được để trống!', 'danger')
        return redirect(url_for('admin_brands'))
    existing = Brand.query.filter(Brand.Name == new_name, Brand.BrandID != id).first()
    if existing:
        flash('Tên thương hiệu đã tồn tại!', 'danger')
        return redirect(url_for('admin_brands'))
    old_name = b.Name
    b.Name = new_name
    b.Description = new_desc
    Product.query.filter_by(Brand=old_name).update({"Brand": new_name})
    db.session.commit()
    flash('Đã cập nhật thương hiệu thành công!', 'success')
    return redirect(url_for('admin_brands'))

@app.route('/admin/brands/delete/<int:id>', methods=['POST'])
@admin_required
def admin_delete_brand(id):
    b = Brand.query.get_or_404(id)
    try:
        prod_count = Product.query.filter_by(Brand=b.Name).count()
        if prod_count > 0:
            flash(f'Không thể xóa thương hiệu này vì đang có {prod_count} sản phẩm thuộc thương hiệu.', 'danger')
            return redirect(url_for('admin_brands'))
        db.session.delete(b)
        db.session.commit()
        flash('Đã xóa thương hiệu!', 'success')
    except Exception as e:
        db.session.rollback()
        flash('Lỗi khi xóa thương hiệu.', 'danger')
    return redirect(url_for('admin_brands'))

@app.route('/admin/product/delete/<int:id>', methods=['POST'])
@admin_required
def admin_delete_product(id):
    product = Product.query.get_or_404(id)
    try:
        CartItem.query.filter_by(ProductID=id).delete()
        Review.query.filter_by(ProductID=id).delete()
        
        if OrderItem.query.filter_by(ProductID=id).count() > 0:
            flash('Không thể xóa sản phẩm này vì đã có đơn hàng. Vui lòng ẩn sản phẩm thay vì xóa.', 'danger')
            return redirect(url_for('admin_dashboard'))
            
        db.session.delete(product)
        db.session.commit()
        flash('Đã xóa sản phẩm', 'success')
    except Exception as e:
        db.session.rollback()
        flash('Lỗi khi xóa sản phẩm do ràng buộc dữ liệu.', 'danger')
    return redirect(url_for('admin_dashboard'))

# === ADMIN INVENTORY MANAGEMENT ===
import csv
import io

@app.route('/admin/inventory')
@admin_required
def admin_inventory():
    status_filter = request.args.get('status', 'all').strip()
    category_filter = request.args.get('category', '').strip()
    brand_filter = request.args.get('brand', '').strip()
    q = request.args.get('q', '').strip()
    sort_by = request.args.get('sort', 'stock_asc').strip()

    all_prods = Product.query.all()
    
    # Tính toán các chỉ số KPI toàn kho
    total_products = len(all_prods)
    total_stock = sum(p.Stock or 0 for p in all_prods)
    total_valuation = sum((p.Stock or 0) * (p.PriceRaw or 0) for p in all_prods)
    out_of_stock_count = sum(1 for p in all_prods if (p.Stock or 0) <= 0)
    low_stock_count = sum(1 for p in all_prods if 0 < (p.Stock or 0) <= 10)
    in_stock_count = sum(1 for p in all_prods if (p.Stock or 0) > 10)

    query = Product.query
    if q:
        q_norm = remove_vietnamese_tones(q.lower())
        matched_ids = [p.ProductID for p in all_prods if q_norm in remove_vietnamese_tones(p.Name.lower()) or q.lower() in p.ID_String.lower()]
        query = query.filter(Product.ProductID.in_(matched_ids))
    if category_filter:
        if category_filter.lower() in ['vợt', 'vợt cầu lông']:
            query = query.filter(Product.Category.ilike('%vợt%'))
        else:
            query = query.filter(Product.Category == category_filter)
    if brand_filter:
        query = query.filter(Product.Brand == brand_filter)
    if status_filter == 'out_of_stock':
        query = query.filter(Product.Stock <= 0)
    elif status_filter == 'low_stock':
        query = query.filter(Product.Stock > 0, Product.Stock <= 10)
    elif status_filter == 'in_stock':
        query = query.filter(Product.Stock > 10)

    if sort_by == 'stock_asc':
        query = query.order_by(Product.Stock.asc(), Product.ProductID.desc())
    elif sort_by == 'stock_desc':
        query = query.order_by(Product.Stock.desc(), Product.ProductID.desc())
    elif sort_by == 'name_asc':
        query = query.order_by(Product.Name.asc())
    elif sort_by == 'price_desc':
        query = query.order_by(Product.PriceRaw.desc())
    else:
        query = query.order_by(Product.Stock.asc())

    products = query.all()
    categories = Category.query.all()
    brands = Brand.query.all()

    return render_with_user('admin/inventory.html',
                            products=products,
                            total_products=total_products,
                            total_stock=total_stock,
                            total_valuation=total_valuation,
                            out_of_stock_count=out_of_stock_count,
                            low_stock_count=low_stock_count,
                            in_stock_count=in_stock_count,
                            categories=categories,
                            brands=brands,
                            current_status=status_filter,
                            current_category=category_filter,
                            current_brand=brand_filter,
                            current_sort=sort_by,
                            q=q)

@app.route('/admin/inventory/update/<int:id>', methods=['POST'])
@admin_required
def admin_inventory_update(id):
    product = Product.query.get_or_404(id)
    target_size = request.form.get('size', '').strip()
    action_type = request.form.get('action_type', 'set') # 'set' or 'add'
    stock_value = request.form.get('stock_value', type=int)
    note = request.form.get('note', '').strip()

    if stock_value is None or stock_value < 0:
        flash('Số lượng tồn kho không hợp lệ!', 'danger')
        return redirect(request.referrer or url_for('admin_inventory'))

    if target_size:
        ps = ProductSize.query.filter_by(ProductID=product.ProductID, Size=target_size).first()
        if not ps:
            ps = ProductSize(ProductID=product.ProductID, Size=target_size, Stock=0)
            db.session.add(ps)
        
        old_size_stock = ps.Stock or 0
        if action_type == 'add':
            ps.Stock = old_size_stock + stock_value
            msg = f'Đã nhập thêm +{stock_value} cho Size {target_size} sản phẩm "{product.Name}". Tồn kho mới: {ps.Stock}'
        else:
            ps.Stock = stock_value
            msg = f'Đã cập nhật tồn kho Size {target_size} sản phẩm "{product.Name}" từ {old_size_stock} thành {ps.Stock}'
            
        db.session.flush()
        # Đồng bộ tổng Product.Stock
        product.Stock = sum(s.Stock for s in product.size_variants)
    else:
        old_stock = product.Stock or 0
        if action_type == 'add':
            product.Stock = old_stock + stock_value
            msg = f'Đã nhập thêm +{stock_value} sản phẩm "{product.Name}". Tồn kho mới: {product.Stock}'
        else:
            product.Stock = stock_value
            msg = f'Đã cập nhật tồn kho sản phẩm "{product.Name}" từ {old_stock} thành {product.Stock}'

    if note:
        msg += f' (Ghi chú: {note})'

    db.session.commit()
    flash(msg, 'success')
    return redirect(request.referrer or url_for('admin_inventory'))

@app.route('/admin/inventory/export')
@admin_required
def admin_inventory_export():
    import csv
    from flask import Response
    output = io.StringIO()
    # Write UTF-8 BOM so Excel opens Vietnamese characters correctly
    output.write('\ufeff')
    writer = csv.writer(output)
    writer.writerow(['Mã SP', 'Tên Sản Phẩm', 'Danh Mục', 'Thương Hiệu', 'Giá Bán (VNĐ)', 'Tồn Kho', 'Tình Trạng', 'Tổng Giá Trị Tồn (VNĐ)'])

    products = Product.query.order_by(Product.Stock.asc()).all()
    for p in products:
        stock = p.Stock or 0
        price = p.PriceRaw or 0
        status_text = 'Hết hàng' if stock <= 0 else ('Sắp hết hàng' if stock <= 10 else 'Còn hàng')
        writer.writerow([
            p.ID_String,
            p.Name,
            p.Category,
            p.Brand or '',
            price,
            stock,
            status_text,
            stock * price
        ])

    csv_data = output.getvalue()
    filename = f"Bao_Cao_Ton_Kho_PTShop_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    return Response(
        csv_data,
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment;filename={filename}"}
    )

# === CART API ROUTES ===
from flask import make_response

def add_no_cache_headers(response_dict, status=200):
    resp = make_response(response_dict, status)
    resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, post-check=0, pre-check=0, max-age=0'
    resp.headers['Pragma'] = 'no-cache'
    resp.headers['Expires'] = '-1'
    return resp

import uuid

@app.route('/cart/api', methods=['GET'])
def get_cart_api():
    items = []
    total = 0
    if not session.get('user_email'):
        guest_cart = session.get('guest_cart', [])
        for item in guest_cart:
            product = Product.query.get(item['product_id'])
            if not product: continue
            actual_price = product.current_price
            line_price = actual_price * item['quantity']
            items.append({
                "cart_item_id": item['cart_item_id'],
                "product_id": product.ProductID,
                "id_str": product.ID_String,
                "name": product.Name,
                "image": product.Image,
                "price": f"{actual_price:,} VNĐ".replace(',', '.'),
                "price_raw": actual_price,
                "quantity": item['quantity'],
                "size": item['size'],
                "color": item['color'],
                "line_price": line_price,
                "stock": product.Stock if product.Stock is not None else 0
            })
            total += line_price
        return add_no_cache_headers({"items": items, "total": total})
        
    user = User.query.filter_by(Email=session['user_email']).first()
    cart = Cart.query.filter_by(UserID=user.UserID).first()
    if not cart:
        return add_no_cache_headers({"items": [], "total": 0})
        
    for item in CartItem.query.filter_by(CartID=cart.CartID).all():
        product = Product.query.get(item.ProductID)
        actual_price = product.current_price
        line_price = actual_price * item.Quantity
        items.append({
            "cart_item_id": str(item.CartItemID),
            "product_id": product.ProductID,
            "id_str": product.ID_String,
            "name": product.Name,
            "image": product.Image,
            "price": f"{actual_price:,} VNĐ".replace(',', '.'),
            "price_raw": actual_price,
            "quantity": item.Quantity,
            "size": item.Size or '',
            "color": item.Color or '',
            "line_price": line_price,
            "stock": product.Stock if product.Stock is not None else 0
        })
        total += line_price
    return add_no_cache_headers({"items": items, "total": total})

@app.route('/cart/api/add', methods=['POST'])
def add_to_cart_api():
    data = request.json or {}
    id_str = data.get('id_str')
    prod_id = data.get('product_id')
    qty = int(data.get('qty', data.get('quantity', 1)))
    size = data.get('size', '').strip()
    color = data.get('color', '').strip()
    
    product = None
    if id_str:
        product = Product.query.filter_by(ID_String=str(id_str)).first()
    if not product and prod_id is not None:
        try:
            product = Product.query.get(int(prod_id))
        except (ValueError, TypeError):
            pass
    if not product:
        return add_no_cache_headers({"error": "Product not found"}, 404)
        
    product_stock = product.Stock if product.Stock is not None else 0
    if size:
        size_variant = ProductSize.query.filter_by(ProductID=product.ProductID, Size=size).first()
        if size_variant is not None:
            product_stock = size_variant.Stock
            if product_stock <= 0:
                return add_no_cache_headers({"error": f"Xin lỗi, Size {size} của sản phẩm này hiện đã hết hàng!"}, 400)
    
    if not session.get('user_email'):
        guest_cart = session.get('guest_cart', [])
        existing_item = next((item for item in guest_cart if item['product_id'] == product.ProductID and item['size'] == size and item['color'] == color), None)
        current_qty = existing_item['quantity'] if existing_item else 0
        new_total_qty = current_qty + qty
        if new_total_qty > product_stock:
            size_label = f"Size {size}" if size else "Sản phẩm"
            return add_no_cache_headers({"error": f"Xin lỗi, {size_label} chỉ còn lại {product_stock} cái trong kho!"}, 400)
        
        if existing_item:
            existing_item['quantity'] = new_total_qty
        else:
            guest_cart.append({
                "cart_item_id": str(uuid.uuid4()),
                "product_id": product.ProductID,
                "quantity": qty,
                "size": size,
                "color": color
            })
        session['guest_cart'] = guest_cart
        session.modified = True
        track_behavior(
            db, UserBehavior, User,
            user_email=None,
            session_obj=session,
            product_id=product.ProductID,
            action_type='add_to_cart',
            meta_info=f"{product.Category} | {product.Brand}",
        )
        return add_no_cache_headers({"success": True})

    user = User.query.filter_by(Email=session['user_email']).first()
    cart = Cart.query.filter_by(UserID=user.UserID).first()
    if not cart:
        cart = Cart(UserID=user.UserID)
        db.session.add(cart)
        db.session.commit()
        
    cart_item = CartItem.query.filter_by(CartID=cart.CartID, ProductID=product.ProductID, Size=size, Color=color).first()
    
    current_qty_in_cart = cart_item.Quantity if cart_item else 0
    new_total_qty = current_qty_in_cart + qty
    
    if new_total_qty > product_stock:
        size_label = f"Size {size}" if size else "Sản phẩm"
        return add_no_cache_headers({"error": f"Xin lỗi, {size_label} chỉ còn lại {product_stock} cái trong kho!"}, 400)
        
    if cart_item:
        cart_item.Quantity = new_total_qty
    else:
        cart_item = CartItem(CartID=cart.CartID, ProductID=product.ProductID, Quantity=qty, Size=size, Color=color)
        db.session.add(cart_item)
    db.session.commit()
    track_behavior(
        db, UserBehavior, User,
        user_email=session.get('user_email'),
        session_obj=session,
        product_id=product.ProductID,
        action_type='add_to_cart',
        meta_info=f"{product.Category} | {product.Brand}",
    )
    return add_no_cache_headers({"success": True})

@app.route('/cart/api/update', methods=['POST'])
def update_cart_qty_api():
    data = request.json
    cart_item_id = str(data.get('cart_item_id'))
    qty = int(data.get('qty', data.get('quantity', 1)))
    
    if not session.get('user_email'):
        guest_cart = session.get('guest_cart', [])
        for item in guest_cart:
            if item['cart_item_id'] == cart_item_id:
                if qty <= 0:
                    guest_cart.remove(item)
                else:
                    product = Product.query.get(item['product_id'])
                    product_stock = product.Stock if product and product.Stock is not None else 0
                    if item.get('size'):
                        ps = ProductSize.query.filter_by(ProductID=item['product_id'], Size=item['size']).first()
                        if ps is not None:
                            product_stock = ps.Stock
                    if qty > product_stock:
                        size_label = f"Size {item.get('size')}" if item.get('size') else "Sản phẩm"
                        return add_no_cache_headers({"error": f"Xin lỗi, {size_label} chỉ còn lại {product_stock} sản phẩm trong kho!"}, 400)
                    item['quantity'] = qty
                break
        session['guest_cart'] = guest_cart
        session.modified = True
        track_behavior(
            db, UserBehavior, User,
            user_email=None,
            session_obj=session,
            product_id=product.ProductID,
            action_type='add_to_cart',
            meta_info=f"{product.Category} | {product.Brand}",
        )
        return add_no_cache_headers({"success": True})
        
    cart_item = CartItem.query.get(cart_item_id)
    if cart_item:
        if qty <= 0:
            db.session.delete(cart_item)
        else:
            product = Product.query.get(cart_item.ProductID)
            product_stock = product.Stock if product and product.Stock is not None else 0
            if cart_item.Size:
                ps = ProductSize.query.filter_by(ProductID=cart_item.ProductID, Size=cart_item.Size).first()
                if ps is not None:
                    product_stock = ps.Stock
            if qty > product_stock:
                size_label = f"Size {cart_item.Size}" if cart_item.Size else "Sản phẩm"
                return add_no_cache_headers({"error": f"Xin lỗi, {size_label} chỉ còn lại {product_stock} sản phẩm trong kho!"}, 400)
            cart_item.Quantity = qty
        db.session.commit()
    track_behavior(
        db, UserBehavior, User,
        user_email=session.get('user_email'),
        session_obj=session,
        product_id=product.ProductID,
        action_type='add_to_cart',
        meta_info=f"{product.Category} | {product.Brand}",
    )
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
    track_behavior(
        db, UserBehavior, User,
        user_email=session.get('user_email'),
        session_obj=session,
        product_id=product.ProductID,
        action_type='add_to_cart',
        meta_info=f"{product.Category} | {product.Brand}",
    )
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
            
        for item in items:
            p = Product.query.get(item.ProductID)
            product_stock = p.Stock if p.Stock is not None else 0
            if item.Quantity > product_stock:
                flash(f"Sản phẩm {p.Name} đã hết hàng hoặc không đủ số lượng (còn {product_stock}). Vui lòng điều chỉnh lại giỏ hàng.", "danger")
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
                min_order_value = v_obj.MinOrderValue or 0
                if total_amount < min_order_value:
                    flash(f"Mã giảm giá yêu cầu đơn hàng tối thiểu {min_order_value:,} VNĐ.", "danger")
                    return redirect(url_for('checkout', ids=item_ids_str))
                if v_obj.UsageLimit is not None and v_obj.UsageLimit <= 0:
                    flash("Mã giảm giá đã hết lượt sử dụng.", "danger")
                    return redirect(url_for('checkout', ids=item_ids_str))
                
                if v_obj.DiscountType == 'freeship':
                    discount_amount = shipping_fee
                elif v_obj.DiscountType == 'percent':
                    discount_amount = int(total_amount * ((v_obj.DiscountAmount or 0) / 100))
                else:
                    discount_amount = v_obj.DiscountAmount or 0
            else:
                flash("Mã giảm giá không hợp lệ hoặc đã hết hạn.", "danger")
                return redirect(url_for('checkout', ids=item_ids_str))
            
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
                Size=item.Size or '',
                Color=item.Color or ''
            )
            db.session.add(order_item)
            
            # Trừ số lượng kho
            if item.Size:
                ps = ProductSize.query.filter_by(ProductID=item.ProductID, Size=item.Size).first()
                if ps and ps.Stock is not None:
                    ps.Stock = max(0, ps.Stock - item.Quantity)
            if p.Stock is not None:
                p.Stock = max(0, p.Stock - item.Quantity)
                
            db.session.delete(item)
            track_behavior(
                db, UserBehavior, User,
                user_email=user.Email,
                session_obj=session,
                product_id=item.ProductID,
                action_type='purchase',
                meta_info=f"{p.Category} | {p.Brand}" if p else None,
            )
            
        db.session.commit()
        
        if voucher_code:
            v_obj = Voucher.query.filter_by(Code=voucher_code.strip().upper()).first()
            if v_obj:
                if v_obj.UsageLimit is not None and v_obj.UsageLimit > 0:
                    v_obj.UsageLimit -= 1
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
            "color": item.Color or '',
            "line_price": line_price
        })
        total += line_price
        
    user_vouchers_db = db.session.query(Voucher.Code).join(UserVoucher, Voucher.VoucherID == UserVoucher.VoucherID).filter(UserVoucher.UserID == user.UserID, UserVoucher.IsUsed == False).all()
    vouchers = [v.Code for v in user_vouchers_db]
    session_vouchers = session.get('vouchers', [])
    for sv in session_vouchers:
        if sv not in vouchers:
            vouchers.append(sv)
            
    active_vouchers_db = Voucher.query.filter_by(IsActive=True).all()
    all_vouchers_data = []
    for v in active_vouchers_db:
        all_vouchers_data.append({
            "Code": v.Code,
            "DiscountType": v.DiscountType,
            "DiscountAmount": v.DiscountAmount or 0,
            "MinOrderValue": v.MinOrderValue or 0
        })
    import json
    all_vouchers_json = json.dumps(all_vouchers_data)
            
    return render_with_user('checkout.html', items=items, total=total, ids=item_ids_str, user_vouchers=vouchers, user_info=user, all_vouchers_json=all_vouchers_json)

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
                # Hoàn lại số lượng kho
                for item in OrderItem.query.filter_by(OrderID=order.OrderID).all():
                    p = Product.query.get(item.ProductID)
                    if p and p.Stock is not None:
                        p.Stock += item.Quantity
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
            sz_parts = []
            if it.Size: sz_parts.append(f"Size: {it.Size}")
            if hasattr(it, 'Color') and it.Color: sz_parts.append(f"Màu: {it.Color}")
            sz = f" ({', '.join(sz_parts)})" if sz_parts else ""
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
            
    return_requests = ReturnRequest.query.filter_by(UserID=user.UserID).order_by(ReturnRequest.CreatedAt.desc()).all()
    user_warranties = WarrantyCard.query.filter_by(UserID=user.UserID).order_by(WarrantyCard.CreatedAt.desc()).all()
    wishlist_count = Wishlist.query.filter_by(UserID=user.UserID).count()

    return render_with_user('my_account.html', orders_data=orders_data, user_info=user, vouchers=vouchers,
                            return_requests=return_requests, user_warranties=user_warranties, wishlist_count=wishlist_count)

@app.route('/api/account/update', methods=['POST'])
def account_update():
    if not session.get('user_email'):
        return redirect(url_for('login'))
        
    user = User.query.filter_by(Email=session['user_email']).first()
    new_name = request.form.get('name')
    if new_name:
        user.Name = new_name
        session['user_name'] = new_name
        
    user.Phone = request.form.get('phone')
    user.Address = request.form.get('address')
        
    current_password = request.form.get('current_password')
    new_password = request.form.get('new_password')
    
    if new_password:
        if user.Password:
            if not current_password or not check_password_hash(user.Password, current_password):
                flash("Mật khẩu hiện tại không đúng hoặc để trống!", "danger")
                return redirect(url_for('my_account'))
        user.Password = generate_password_hash(new_password)
        flash("Cập nhật mật khẩu thành công!", "success")
            
    if new_name and not new_password:
        flash("Cập nhật thông tin thành công!", "success")
        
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
        # Hoàn lại số lượng kho
        for item in OrderItem.query.filter_by(OrderID=order.OrderID).all():
            p = Product.query.get(item.ProductID)
            if item.Size:
                ps = ProductSize.query.filter_by(ProductID=item.ProductID, Size=item.Size).first()
                if ps and ps.Stock is not None:
                    ps.Stock += item.Quantity
            if p and p.Stock is not None:
                p.Stock += item.Quantity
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
    
    if order:
        if order.Status == 'Đã hủy':
            OrderItem.query.filter_by(OrderID=order.OrderID).delete()
            db.session.delete(order)
            db.session.commit()
            flash("Đã xóa đơn hàng.", "success")
        elif order.Status == 'Hoàn thành':
            flash("Không thể xóa đơn hàng đã giao dịch thành công để bảo đảm lịch sử.", "danger")
        else:
            flash("Chỉ có thể xóa đơn hàng đã bị hủy.", "danger")
    return redirect(url_for('my_account'))

# === ROUTES WISHLIST (YÊU THÍCH) ===
@app.route('/wishlist')
def wishlist_page():
    if not session.get('user_email'):
        flash('Vui lòng đăng nhập để xem danh sách yêu thích của bạn!', 'info')
        return redirect(url_for('login'))
    user = User.query.filter_by(Email=session['user_email']).first()
    if not user:
        return redirect(url_for('login'))
    wishlist_items = Wishlist.query.filter_by(UserID=user.UserID).order_by(Wishlist.CreatedAt.desc()).all()
    products = [item.Product.to_dict() for item in wishlist_items if item.Product]
    return render_with_user('wishlist.html', products=products)

@app.route('/api/wishlist/toggle', methods=['POST'])
def api_wishlist_toggle():
    if not session.get('user_email'):
        return {"success": False, "require_login": True, "message": "Vui lòng đăng nhập để lưu sản phẩm yêu thích!"}, 401
    user = User.query.filter_by(Email=session['user_email']).first()
    if not user:
        return {"success": False, "error": "User not found"}, 404
    data = request.json or {}
    product_id_str = data.get('product_id') or data.get('id_str')
    product = None
    if str(product_id_str).isdigit():
        product = Product.query.get(int(product_id_str))
    if not product:
        product = Product.query.filter_by(ID_String=str(product_id_str)).first()
    if not product:
        return {"success": False, "error": "Product not found"}, 404
        
    existing = Wishlist.query.filter_by(UserID=user.UserID, ProductID=product.ProductID).first()
    if existing:
        db.session.delete(existing)
        db.session.commit()
        is_fav = False
        msg = f"Đã bỏ '{product.Name}' khỏi danh sách yêu thích"
    else:
        db.session.add(Wishlist(UserID=user.UserID, ProductID=product.ProductID))
        db.session.commit()
        is_fav = True
        msg = f"Đã thêm '{product.Name}' vào danh sách yêu thích!"
        
    total_count = Wishlist.query.filter_by(UserID=user.UserID).count()
    return {"success": True, "is_favorite": is_fav, "total_count": total_count, "message": msg}

@app.route('/api/wishlist/ids', methods=['GET'])
def api_wishlist_ids():
    if not session.get('user_email'):
        return {"product_ids": [], "id_strings": [], "count": 0}
    user = User.query.filter_by(Email=session['user_email']).first()
    if not user:
        return {"product_ids": [], "id_strings": [], "count": 0}
    items = Wishlist.query.filter_by(UserID=user.UserID).all()
    p_ids = [it.ProductID for it in items]
    id_strings = [it.Product.ID_String for it in items if it.Product]
    return {"product_ids": p_ids, "id_strings": id_strings, "count": len(items)}


# === ROUTES QUẢN LÝ ĐỔI TRẢ (RETURNS) ===
@app.route('/return-request/create', methods=['POST'])
def create_return_request():
    if not session.get('user_email'):
        flash('Vui lòng đăng nhập để gửi yêu cầu đổi trả!', 'warning')
        return redirect(url_for('login'))
    user = User.query.filter_by(Email=session['user_email']).first()
    order_id = request.form.get('order_id', type=int)
    product_id = request.form.get('product_id', type=int)
    return_type = request.form.get('return_type', 'Đổi hàng').strip()
    reason = request.form.get('reason', '').strip()
    
    if not order_id or not reason:
        flash('Vui lòng cung cấp mã đơn hàng và lý do đổi trả!', 'danger')
        return redirect(url_for('my_account'))
        
    order = Order.query.filter_by(OrderID=order_id, UserID=user.UserID).first()
    if not order or order.Status != 'Hoàn thành':
        flash('Chỉ có thể gửi yêu cầu đổi trả cho các đơn hàng đã Hoàn thành!', 'danger')
        return redirect(url_for('my_account'))
        
    existing_pending = ReturnRequest.query.filter(
        ReturnRequest.OrderID == order_id,
        ReturnRequest.Status.in_(['Chờ duyệt', 'Đã duyệt'])
    ).first()
    if existing_pending:
        flash('Đơn hàng này hiện đang có một yêu cầu đổi trả đang được xử lý!', 'warning')
        return redirect(url_for('my_account'))

    image_evidence = ''
    if 'image_evidence_file' in request.files:
        file = request.files['image_evidence_file']
        if file and file.filename != '' and allowed_file(file.filename):
            from werkzeug.utils import secure_filename
            evidence_dir = os.path.join(app.static_folder, 'img', 'evidence')
            os.makedirs(evidence_dir, exist_ok=True)
            fname = f"return_{order_id}_{int(datetime.utcnow().timestamp())}_{secure_filename(file.filename)}"
            file.save(os.path.join(evidence_dir, fname))
            image_evidence = f"evidence/{fname}"

    ret = ReturnRequest(
        OrderID=order_id,
        UserID=user.UserID,
        ProductID=product_id if product_id else None,
        ReturnType=return_type,
        Reason=reason,
        ImageEvidence=image_evidence,
        Status='Chờ duyệt'
    )
    db.session.add(ret)
    db.session.commit()
    flash('Yêu cầu đổi trả đã được gửi thành công! Shop sẽ kiểm tra và phản hồi sớm nhất.', 'success')
    return redirect(url_for('my_account'))

@app.route('/admin/returns')
@admin_required
def admin_returns():
    status_filter = request.args.get('status', 'all').strip()
    query = ReturnRequest.query
    if status_filter != 'all' and status_filter:
        query = query.filter(ReturnRequest.Status == status_filter)
    returns = query.order_by(ReturnRequest.CreatedAt.desc()).all()
    
    total_count = ReturnRequest.query.count()
    pending_count = ReturnRequest.query.filter_by(Status='Chờ duyệt').count()
    approved_count = ReturnRequest.query.filter_by(Status='Đã duyệt').count()
    completed_count = ReturnRequest.query.filter_by(Status='Đã hoàn thành').count()
    rejected_count = ReturnRequest.query.filter_by(Status='Từ chối').count()

    return render_with_user('admin/returns.html',
                            returns=returns,
                            current_status=status_filter,
                            total_count=total_count,
                            pending_count=pending_count,
                            approved_count=approved_count,
                            completed_count=completed_count,
                            rejected_count=rejected_count)

@app.route('/admin/return/update/<int:id>', methods=['POST'])
@admin_required
def admin_update_return(id):
    ret = ReturnRequest.query.get_or_404(id)
    new_status = request.form.get('status')
    admin_note = request.form.get('admin_note', '').strip()
    if new_status:
        ret.Status = new_status
    if admin_note:
        ret.AdminNote = admin_note
    ret.UpdatedAt = datetime.utcnow()
    db.session.commit()
    flash(f'Đã cập nhật yêu cầu đổi trả #{id} thành công!', 'success')
    return redirect(url_for('admin_returns'))


# === ROUTES QUẢN LÝ BẢO HÀNH (WARRANTY) ===
@app.route('/warranty', methods=['GET'])
def warranty_lookup():
    q = request.args.get('q', '').strip()
    warranties = []
    has_searched = False
    if q:
        has_searched = True
        now = datetime.utcnow()
        warranties = WarrantyCard.query.filter(
            db.or_(
                WarrantyCard.SerialNumber.ilike(f'%{q}%'),
                WarrantyCard.CustomerPhone.ilike(f'%{q}%')
            )
        ).order_by(WarrantyCard.CreatedAt.desc()).all()
        
        for w in warranties:
            if w.EndDate and w.EndDate < now and w.Status == 'Còn hiệu lực':
                w.Status = 'Hết hạn'
        db.session.commit()

    return render_with_user('warranty.html', warranties=warranties, q=q, has_searched=has_searched)

@app.route('/warranty/claim', methods=['POST'])
def submit_warranty_claim():
    warranty_id = request.form.get('warranty_id', type=int)
    issue = request.form.get('issue_description', '').strip()
    if not warranty_id or not issue:
        flash('Vui lòng điền đầy đủ mô tả tình trạng hư hỏng!', 'danger')
        return redirect(url_for('warranty_lookup'))
        
    w_card = WarrantyCard.query.get_or_404(warranty_id)
    if w_card.EndDate and w_card.EndDate < datetime.utcnow():
        flash('Thẻ bảo hành này đã hết hạn hiệu lực.', 'danger')
        return redirect(url_for('warranty_lookup', q=w_card.SerialNumber))
        
    try:
        image_evidence = ''
        if 'image_evidence_file' in request.files:
            file = request.files['image_evidence_file']
            if file and file.filename != '' and allowed_file(file.filename):
                from werkzeug.utils import secure_filename
                evidence_dir = os.path.join(app.static_folder, 'img', 'evidence')
                os.makedirs(evidence_dir, exist_ok=True)
                fname = f"warranty_{warranty_id}_{int(datetime.utcnow().timestamp())}_{secure_filename(file.filename)}"
                file.save(os.path.join(evidence_dir, fname))
                image_evidence = f"evidence/{fname}"

        claim = WarrantyClaim(
            WarrantyID=warranty_id,
            IssueDescription=issue,
            ImageEvidence=image_evidence,
            Status='Tiếp nhận'
        )
        w_card.Status = 'Đang xử lý'
        db.session.add(claim)
        db.session.commit()
        flash(f'Đã gửi yêu cầu bảo hành cho số Serial {w_card.SerialNumber}! Shop sẽ liên hệ với bạn sớm nhất.', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Lỗi khi gửi yêu cầu bảo hành: {e}', 'danger')
        
    return redirect(url_for('warranty_lookup', q=w_card.SerialNumber))

@app.route('/admin/warranties')
@admin_required
def admin_warranties():
    tab = request.args.get('tab', 'cards').strip()
    q = request.args.get('q', '').strip()
    status_filter = request.args.get('status', 'all').strip()
    
    card_query = WarrantyCard.query
    if q:
        card_query = card_query.filter(
            db.or_(
                WarrantyCard.SerialNumber.ilike(f'%{q}%'),
                WarrantyCard.CustomerPhone.ilike(f'%{q}%'),
                WarrantyCard.CustomerName.ilike(f'%{q}%')
            )
        )
    if status_filter != 'all' and status_filter:
        card_query = card_query.filter(WarrantyCard.Status == status_filter)
    cards = card_query.order_by(WarrantyCard.CreatedAt.desc()).all()
    
    now = datetime.utcnow()
    for c in cards:
        if c.EndDate and c.EndDate < now and c.Status == 'Còn hiệu lực':
            c.Status = 'Hết hạn'
    db.session.commit()
    
    claims = WarrantyClaim.query.order_by(WarrantyClaim.CreatedAt.desc()).all()
    products = Product.query.all()
    
    total_cards = WarrantyCard.query.count()
    active_cards = WarrantyCard.query.filter_by(Status='Còn hiệu lực').count()
    total_claims = WarrantyClaim.query.count()
    pending_claims = WarrantyClaim.query.filter_by(Status='Tiếp nhận').count()
    
    return render_with_user('admin/warranties.html',
                            cards=cards,
                            claims=claims,
                            products=products,
                            current_tab=tab,
                            current_status=status_filter,
                            q=q,
                            total_cards=total_cards,
                            active_cards=active_cards,
                            total_claims=total_claims,
                            pending_claims=pending_claims)

@app.route('/admin/warranty/add', methods=['POST'])
@admin_required
def admin_add_warranty():
    product_id = request.form.get('product_id', type=int)
    customer_name = request.form.get('customer_name', '').strip()
    customer_phone = request.form.get('customer_phone', '').strip()
    months = request.form.get('months', 6, type=int)
    note = request.form.get('note', '').strip()
    
    if not product_id or not customer_name or not customer_phone:
        flash('Vui lòng điền đủ Tên khách, SĐT và chọn Sản phẩm!', 'danger')
        return redirect(url_for('admin_warranties'))
        
    prod = Product.query.get_or_404(product_id)
    cat = prod.Category.lower() if prod.Category else ''
    cat_code = 'VOT' if 'vợt' in cat else ('GIAY' if 'giày' in cat else 'SP')
    rand_suffix = ''.join(random.choices(string.ascii_uppercase + string.digits, k=6))
    serial = f"PT-{cat_code}-{rand_suffix}"
    
    from datetime import timedelta
    card = WarrantyCard(
        SerialNumber=serial,
        ProductID=product_id,
        CustomerName=customer_name,
        CustomerPhone=customer_phone,
        StartDate=datetime.utcnow(),
        EndDate=datetime.utcnow() + timedelta(days=months * 30),
        Status='Còn hiệu lực',
        Note=note or f'Bảo hành {months} tháng kích hoạt tại quầy'
    )
    db.session.add(card)
    db.session.commit()
    flash(f'Đã cấp thẻ bảo hành mới thành công! Số Serial: {serial}', 'success')
    return redirect(url_for('admin_warranties'))

@app.route('/admin/warranty/claim/update/<int:id>', methods=['POST'])
@admin_required
def admin_update_warranty_claim(id):
    claim = WarrantyClaim.query.get_or_404(id)
    new_status = request.form.get('status')
    note = request.form.get('resolution_note', '').strip()
    if new_status:
        claim.Status = new_status
        if new_status == 'Đã bảo hành xong':
            if claim.warranty:
                claim.warranty.Status = 'Còn hiệu lực'
    if note:
        claim.ResolutionNote = note
    db.session.commit()
    flash(f'Đã cập nhật tiến độ yêu cầu bảo hành #{id}!', 'success')
    return redirect(url_for('admin_warranties', tab='claims'))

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
            sz_parts = []
            if it.Size: sz_parts.append(f"Size: {it.Size}")
            if hasattr(it, 'Color') and it.Color: sz_parts.append(f"Màu: {it.Color}")
            sz = f" ({', '.join(sz_parts)})" if sz_parts else ""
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
        if new_status == 'Đã hủy' and order.Status != 'Đã hủy':
            # Hoàn lại số lượng kho
            for item in OrderItem.query.filter_by(OrderID=order.OrderID).all():
                p = Product.query.get(item.ProductID)
                if item.Size:
                    ps = ProductSize.query.filter_by(ProductID=item.ProductID, Size=item.Size).first()
                    if ps and ps.Stock is not None:
                        ps.Stock += item.Quantity
                if p and p.Stock is not None:
                    p.Stock += item.Quantity
        elif new_status == 'Hoàn thành':
            if order.Status != 'Hoàn thành':
                # Cộng điểm cho user
                user = User.query.get(order.UserID)
                if user:
                    earned_points = order.TotalAmount // 50000
                    if user.Points is None:
                        user.Points = 0
                    user.Points += earned_points
                    flash(f'Đã cộng {earned_points} điểm cho người dùng.', 'info')
            
            # Tự động phát hành thẻ bảo hành điện tử chính hãng cho sản phẩm
            generate_warranty_card_for_order(order)
                
        order.Status = new_status
        db.session.commit()
        flash('Đã cập nhật trạng thái đơn hàng #' + str(id), 'success')
    return redirect(url_for('admin_orders'))

@app.route('/admin/contacts')
@admin_required
def admin_contacts():
    contacts = Contact.query.order_by(Contact.CreatedAt.desc()).all()
    return render_with_user('admin/contacts.html', contacts=contacts)

@app.route('/admin/clustering')
@admin_required
def admin_clustering():
    cluster_filter = request.args.get('cluster', 'all')
    result = run_customer_clustering(User, Order, OrderItem, Product, UserBehavior)
    customers = result['customers']
    if cluster_filter != 'all' and str(cluster_filter).isdigit():
        cid = int(cluster_filter)
        customers = [c for c in customers if c['cluster_id'] == cid]
    return render_with_user(
        'admin/clustering.html',
        total_customers=result['total_customers'],
        clusters=result['clusters'],
        customers=customers,
        cluster_filter=cluster_filter,
    )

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
            
            # Merge guest_cart to DB
            guest_cart = session.get('guest_cart', [])
            if guest_cart:
                cart = Cart.query.filter_by(UserID=user.UserID).first()
                if not cart:
                    cart = Cart(UserID=user.UserID)
                    db.session.add(cart)
                    db.session.commit()
                for item in guest_cart:
                    cart_item = CartItem.query.filter_by(CartID=cart.CartID, ProductID=item['product_id'], Size=item['size'], Color=item['color']).first()
                    if cart_item:
                        cart_item.Quantity += item['quantity']
                    else:
                        db.session.add(CartItem(CartID=cart.CartID, ProductID=item['product_id'], Quantity=item['quantity'], Size=item['size'], Color=item['color']))
                db.session.commit()
                session.pop('guest_cart', None)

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
    
    # Merge guest_cart to DB
    guest_cart = session.get('guest_cart', [])
    if guest_cart:
        cart = Cart.query.filter_by(UserID=user.UserID).first()
        if not cart:
            cart = Cart(UserID=user.UserID)
            db.session.add(cart)
            db.session.commit()
        for item in guest_cart:
            cart_item = CartItem.query.filter_by(CartID=cart.CartID, ProductID=item['product_id'], Size=item['size'], Color=item['color']).first()
            if cart_item:
                cart_item.Quantity += item['quantity']
            else:
                db.session.add(CartItem(CartID=cart.CartID, ProductID=item['product_id'], Quantity=item['quantity'], Size=item['size'], Color=item['color']))
        db.session.commit()
        session.pop('guest_cart', None)
        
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

# ================= DỊCH VỤ ĐẶT LỊCH & THEO DÕI CĂNG VỢT =================
STRINGING_PRICES = {
    'Yonex BG65 (Bền bỉ, công thủ toàn diện)': 130000,
    'Yonex BG65 Titanium (Nảy, tiếng nổ to)': 150000,
    'Yonex BG66 Ultimax (Siêu nảy, trợ lực tốt)': 170000,
    'Yonex Exbolt 63 (Siêu mỏng 0.63mm, tiếng nổ cực đã)': 190000,
    'Yonex Aerobite (Kiểm soát cầu, đánh lưới)': 210000,
    'Li-Ning No.1 (Nảy tốt, âm thanh vang)': 160000,
    'Khách tự mang cước (Chỉ tính công căng máy điện tử)': 50000
}

@app.route('/stringing', methods=['GET', 'POST'])
def stringing_booking():
    user = None
    if session.get('user_email'):
        user = User.query.filter_by(Email=session.get('user_email')).first()

    if request.method == 'POST':
        customer_name = request.form.get('customer_name', '').strip()
        phone = request.form.get('phone', '').strip()
        racket_name = request.form.get('racket_name', '').strip()
        string_type = request.form.get('string_type', '').strip()
        tension_str = request.form.get('tension_lbs', '26').strip()
        knots = request.form.get('knots', '4 nút').strip()
        booking_date = request.form.get('booking_date', '').strip()
        booking_time = request.form.get('booking_time', '').strip()
        note = request.form.get('note', '').strip()

        if not customer_name or not phone or not racket_name or not string_type or not booking_date or not booking_time:
            flash('Vui lòng điền đầy đủ thông tin đặt lịch căng vợt!', 'danger')
            return redirect(url_for('stringing_booking'))

        tension_lbs = int(tension_str) if tension_str.isdigit() else 26
        price = STRINGING_PRICES.get(string_type, 150000)

        new_booking = StringingBooking(
            UserID=user.UserID if user else None,
            CustomerName=customer_name,
            Phone=phone,
            RacketName=racket_name,
            StringType=string_type,
            TensionLBS=tension_lbs,
            Knots=knots,
            BookingDate=booking_date,
            BookingTime=booking_time,
            Price=price,
            Note=note,
            Status='Chờ xác nhận'
        )
        db.session.add(new_booking)
        db.session.commit()

        flash('Đặt lịch căng vợt thành công! Chúng tôi sẽ liên hệ xác nhận với bạn sớm nhất.', 'success')
        if user:
            return redirect(url_for('stringing_history'))
        return redirect(url_for('stringing_history', phone=phone))

    # GET: Hỗ trợ đặt lại nhanh từ lịch sử
    rebook_id = request.args.get('rebook', type=int)
    rebook_data = None
    if rebook_id:
        rebook_data = StringingBooking.query.get(rebook_id)

    rackets = Product.query.filter(Product.Category.ilike('%vợt%')).all()
    today_str = datetime.now().strftime('%Y-%m-%d')
    return render_with_user('stringing.html', 
                            string_prices=STRINGING_PRICES, 
                            user_info=user,
                            rackets=rackets,
                            rebook_data=rebook_data,
                            today_str=today_str)

@app.route('/stringing/history')
def stringing_history():
    user = None
    if session.get('user_email'):
        user = User.query.filter_by(Email=session.get('user_email')).first()

    phone_query = request.args.get('phone', '').strip()
    bookings = []

    if phone_query:
        bookings = StringingBooking.query.filter_by(Phone=phone_query).order_by(StringingBooking.CreatedAt.desc()).all()
    elif user:
        if user.Phone:
            bookings = StringingBooking.query.filter(
                db.or_(StringingBooking.UserID == user.UserID, StringingBooking.Phone == user.Phone)
            ).order_by(StringingBooking.CreatedAt.desc()).all()
        else:
            bookings = StringingBooking.query.filter_by(UserID=user.UserID).order_by(StringingBooking.CreatedAt.desc()).all()

    return render_with_user('stringing_history.html', 
                            bookings=bookings, 
                            phone_query=phone_query,
                            user_info=user)

@app.route('/stringing/cancel/<int:id>', methods=['POST'])
def stringing_cancel(id):
    booking = StringingBooking.query.get_or_404(id)
    if booking.Status == 'Chờ xác nhận':
        booking.Status = 'Đã hủy'
        db.session.commit()
        flash('Đã hủy lịch hẹn căng vợt thành công.', 'info')
    else:
        flash('Chỉ có thể hủy lịch hẹn đang ở trạng thái Chờ xác nhận.', 'warning')
    
    phone = request.form.get('phone', '')
    if phone:
        return redirect(url_for('stringing_history', phone=phone))
    return redirect(url_for('stringing_history'))

@app.route('/admin/stringing')
@admin_required
def admin_stringing():
    status_filter = request.args.get('status', 'all').strip()
    q = request.args.get('q', '').strip()

    query = StringingBooking.query
    if status_filter and status_filter != 'all':
        query = query.filter(StringingBooking.Status == status_filter)
    if q:
        query = query.filter(
            db.or_(
                StringingBooking.CustomerName.ilike(f'%{q}%'),
                StringingBooking.Phone.ilike(f'%{q}%'),
                StringingBooking.RacketName.ilike(f'%{q}%')
            )
        )

    bookings = query.order_by(StringingBooking.CreatedAt.desc()).all()
    
    # Thống kê
    stats = {
        'total': StringingBooking.query.count(),
        'pending': StringingBooking.query.filter_by(Status='Chờ xác nhận').count(),
        'in_progress': StringingBooking.query.filter(StringingBooking.Status.in_(['Đã tiếp nhận', 'Đang căng'])).count(),
        'completed': StringingBooking.query.filter_by(Status='Hoàn thành').count()
    }
    return render_with_user('admin/stringing.html', bookings=bookings, status_filter=status_filter, q=q, stats=stats)

@app.route('/admin/stringing/update/<int:id>', methods=['POST'])
@admin_required
def admin_stringing_update(id):
    booking = StringingBooking.query.get_or_404(id)
    new_status = request.form.get('status', booking.Status)
    tech_note = request.form.get('technician_note', '').strip()
    price_str = request.form.get('price', '').strip()

    booking.Status = new_status
    booking.TechnicianNote = tech_note
    if price_str.isdigit():
        booking.Price = int(price_str)

    db.session.commit()
    flash(f'Đã cập nhật trạng thái lịch căng vợt #{id} thành "{new_status}".', 'success')
    return redirect(url_for('admin_stringing'))

# ================= CHỨC NĂNG COMBO SẢN PHẨM =================
@app.route('/combos')
def combos():
    active_combos = Combo.query.filter_by(IsActive=True).order_by(Combo.CreatedAt.desc()).all()
    return render_with_user('combos.html', combos=active_combos)

@app.route('/api/combo/add-to-cart/<int:combo_id>', methods=['POST'])
def add_combo_to_cart(combo_id):
    combo = Combo.query.get_or_404(combo_id)
    if not combo.items:
        return {"success": False, "message": "Combo này chưa có sản phẩm nào!"}, 400

    # Kiểm tra tồn kho trước
    for c_item in combo.items:
        p = c_item.Product
        if not p or (p.Stock is not None and p.Stock < c_item.Quantity):
            return {"success": False, "message": f"Sản phẩm '{p.Name if p else 'N/A'}' trong combo hiện đã hết hàng hoặc không đủ số lượng!"}, 400

    # Nếu chưa đăng nhập -> thêm vào guest_cart
    if not session.get('user_email'):
        guest_cart = session.get('guest_cart', [])
        for c_item in combo.items:
            p = c_item.Product
            default_size = ''
            if p.Sizes:
                s_list = [s.strip() for s in p.Sizes.split(',') if s.strip()]
                if s_list:
                    default_size = s_list[0]
            default_color = ''
            if p.Colors:
                c_list = [c.strip() for c in p.Colors.split(',') if c.strip()]
                if c_list:
                    default_color = c_list[0]

            found = False
            for g_item in guest_cart:
                if g_item.get('product_id') == p.ProductID and g_item.get('size', '') == default_size and g_item.get('color', '') == default_color:
                    g_item['quantity'] += c_item.Quantity
                    found = True
                    break
            if not found:
                guest_cart.append({
                    'cart_item_id': f"guest_{p.ProductID}_{default_size}_{default_color}",
                    'product_id': p.ProductID,
                    'quantity': c_item.Quantity,
                    'size': default_size,
                    'color': default_color
                })
        session['guest_cart'] = guest_cart
        session.modified = True
        return {"success": True, "message": f"Đã thêm trọn bộ {combo.Name} vào giỏ hàng!"}

    # Nếu đã đăng nhập -> lưu vào DB Cart
    user = User.query.filter_by(Email=session.get('user_email')).first()
    if not user:
        return {"success": False, "message": "Phiên đăng nhập không hợp lệ."}, 401

    cart = Cart.query.filter_by(UserID=user.UserID).first()
    if not cart:
        cart = Cart(UserID=user.UserID)
        db.session.add(cart)
        db.session.flush()

    for c_item in combo.items:
        p = c_item.Product
        default_size = ''
        if p.Sizes:
            s_list = [s.strip() for s in p.Sizes.split(',') if s.strip()]
            if s_list:
                default_size = s_list[0]
        default_color = ''
        if p.Colors:
            c_list = [c.strip() for c in p.Colors.split(',') if c.strip()]
            if c_list:
                default_color = c_list[0]

        existing_ci = CartItem.query.filter_by(
            CartID=cart.CartID, ProductID=p.ProductID, Size=default_size, Color=default_color
        ).first()
        if existing_ci:
            existing_ci.Quantity += c_item.Quantity
        else:
            db.session.add(CartItem(
                CartID=cart.CartID,
                ProductID=p.ProductID,
                Quantity=c_item.Quantity,
                Size=default_size,
                Color=default_color
            ))

    db.session.commit()
    return {"success": True, "message": f"Đã thêm trọn bộ {combo.Name} vào giỏ hàng!"}

@app.route('/admin/combos', methods=['GET', 'POST'])
@admin_required
def admin_combos():
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        description = request.form.get('description', '').strip()
        combo_price_str = request.form.get('combo_price', '0').strip()
        combo_price_clean = ''.join(c for c in combo_price_str if c.isdigit())
        combo_price = int(combo_price_clean) if combo_price_clean else 0
        product_ids = request.form.getlist('product_ids')

        if not name or combo_price <= 0 or len(product_ids) < 2:
            flash('Vui lòng nhập tên Combo, giá hợp lệ và chọn ít nhất 2 sản phẩm!', 'danger')
            return redirect(url_for('admin_combos'))

        original_total = 0
        first_image = ''
        selected_products = []
        for pid in product_ids:
            if pid.isdigit():
                p = Product.query.get(int(pid))
                if p:
                    selected_products.append(p)
                    original_total += (p.current_price or p.PriceRaw or 0)
                    if not first_image and p.Image:
                        first_image = p.Image

        # Hỗ trợ upload ảnh riêng cho Combo
        import os
        from werkzeug.utils import secure_filename
        combo_image = first_image
        if 'image_file' in request.files:
            file = request.files['image_file']
            if file and file.filename != '' and allowed_file(file.filename):
                filename = secure_filename(file.filename)
                save_dir = os.path.join(app.static_folder, 'img')
                file.save(os.path.join(save_dir, filename))
                combo_image = filename

        new_combo = Combo(
            Name=name,
            Description=description,
            Image=combo_image,
            ComboPrice=combo_price,
            OriginalTotalPrice=original_total,
            IsActive=True
        )
        db.session.add(new_combo)
        db.session.flush()

        for p in selected_products:
            db.session.add(ComboItem(ComboID=new_combo.ComboID, ProductID=p.ProductID, Quantity=1))

        db.session.commit()
        flash(f'Đã tạo gói Combo "{name}" thành công!', 'success')
        return redirect(url_for('admin_combos'))

    all_combos = Combo.query.order_by(Combo.CreatedAt.desc()).all()
    all_products = Product.query.order_by(Product.Category.asc(), Product.Name.asc()).all()
    return render_with_user('admin/combos.html', combos=all_combos, products=all_products)

@app.route('/admin/combos/toggle/<int:id>', methods=['POST'])
@admin_required
def admin_combo_toggle(id):
    combo = Combo.query.get_or_404(id)
    combo.IsActive = not combo.IsActive
    db.session.commit()
    status_text = 'Kích hoạt' if combo.IsActive else 'Tạm ẩn'
    flash(f'Đã {status_text} Combo "{combo.Name}".', 'info')
    return redirect(url_for('admin_combos'))

@app.route('/admin/combos/delete/<int:id>', methods=['POST'])
@admin_required
def admin_combo_delete(id):
    combo = Combo.query.get_or_404(id)
    db.session.delete(combo)
    db.session.commit()
    flash('Đã xóa Combo thành công!', 'success')
    return redirect(url_for('admin_combos'))

# ================= CHỨC NĂNG AI TƯ VẤN CHỌN VỢT =================
@app.route('/ai-advisor')
def ai_advisor():
    return render_with_user('ai_advisor.html')

@app.route('/api/ai-advisor', methods=['POST'])
def api_ai_advisor():
    data = request.json or {}
    level = data.get('level', 'Mới chơi')
    wrist = data.get('wrist_strength', 'Trung bình')
    play_style = data.get('play_style', 'Công thủ toàn diện')
    budget = data.get('budget', 'Không giới hạn')
    extra_note = data.get('extra_note', '').strip()

    # 1. Xác định thông số khuyến nghị lý tưởng dựa trên Player Profile
    rec_weight = '4U'
    rec_stiffness = 'Trung bình'
    rec_balance = 'Cân bằng'
    rec_tension = '24 - 26 LBS (~11 - 11.8 kg)'

    if wrist == 'Yếu / Nhẹ' or level == 'Mới chơi':
        rec_weight = '4U hoặc 5U'
        rec_stiffness = 'Dẻo hoặc Trung bình'
        rec_tension = '22 - 24 LBS (~10 - 11 kg)'
    elif wrist == 'Khỏe / Tốt' and level == 'Bán chuyên / Khá giỏi':
        rec_weight = '3U hoặc 4U'
        rec_stiffness = 'Cứng'
        rec_tension = '26 - 29 LBS (~11.8 - 13.2 kg)'

    if 'Tấn công' in play_style:
        rec_balance = 'Nặng đầu'
    elif 'Phòng thủ' in play_style or 'Phản tạt' in play_style:
        rec_balance = 'Nhẹ đầu'
    else:
        rec_balance = 'Cân bằng'

    # 2. Lấy danh sách vợt từ DB và chấm điểm kỹ thuật (Rule-based Scoring)
    rackets = Product.query.filter(Product.Category.ilike('%vợt%')).all()
    if not rackets:
        return {"success": False, "message": "Hiện cửa hàng chưa có sản phẩm vợt nào trong kho."}, 404

    scored_rackets = []
    for r in rackets:
        score = 65  # Điểm nền
        w_str = (r.RacketWeight or '').upper()
        b_str = (r.RacketBalance or '')
        s_str = (r.RacketStiffness or '')
        price = r.current_price or r.PriceRaw or 0

        # Chấm điểm cân bằng
        if rec_balance == b_str:
            score += 18
        elif b_str == 'Cân bằng':
            score += 8

        # Chấm điểm trọng lượng
        if '5U' in rec_weight and ('5U' in w_str or '4U' in w_str):
            score += 8
        elif '3U' in rec_weight and '3U' in w_str:
            score += 8
        elif '4U' in w_str:
            score += 8

        # Chấm điểm độ cứng
        if wrist == 'Yếu / Nhẹ' or level == 'Mới chơi':
            if s_str in ['Dẻo', 'Trung bình']:
                score += 8
            elif s_str == 'Cứng':
                score -= 10
        elif wrist == 'Khỏe / Tốt':
            if s_str == 'Cứng':
                score += 8
            elif s_str == 'Trung bình':
                score += 5
        else:
            if s_str == 'Trung bình':
                score += 8

        # Chấm điểm ngân sách
        if budget == 'Dưới 2 triệu':
            score += 8 if price < 2000000 else -15
        elif budget == 'Từ 2 - 3.5 triệu':
            score += 8 if 2000000 <= price <= 3500000 else -5
        elif budget == 'Trên 3.5 triệu':
            score += 8 if price > 3500000 else 0

        # Còn hàng ưu tiên
        if (r.Stock or 0) <= 0:
            score -= 30

        score = max(45, min(98, score))
        scored_rackets.append((score, r))

    scored_rackets.sort(key=lambda x: x[0], reverse=True)
    top_candidates = scored_rackets[:5]

    # Chuẩn bị danh sách mặc định (Fallback nếu không dùng được AI)
    fallback_recommendations = []
    for sc, r in top_candidates[:3]:
        reason = f"Phù hợp {sc}% với hồ sơ của bạn. Cây vợt {r.Name} ({r.Brand or 'Chính hãng'}) có trọng lượng {r.RacketWeight or '4U'}, điểm cân bằng {r.RacketBalance or 'Cân bằng'} và độ cứng thân {r.RacketStiffness or 'Trung bình'}, đáp ứng tốt lối chơi {play_style.lower()}."
        fallback_recommendations.append({
            "id": r.ID_String,
            "product_id": r.ProductID,
            "name": r.Name,
            "brand": r.Brand or 'Chính hãng',
            "image": r.Image,
            "price": r.to_dict()['price'],
            "match_percent": sc,
            "weight": r.RacketWeight or 'Đang cập nhật',
            "balance": r.RacketBalance or 'Đang cập nhật',
            "stiffness": r.RacketStiffness or 'Đang cập nhật',
            "max_tension": r.RacketMaxTension or 28,
            "stock": r.Stock or 0,
            "ai_reason": reason
        })

    ideal_profile = {
        "weight": rec_weight,
        "balance": rec_balance,
        "stiffness": rec_stiffness,
        "tension": rec_tension
    }

    summary_advice = (
        f"Dựa trên trình độ '{level}', lực cổ tay '{wrist}' và lối chơi '{play_style}', "
        f"bạn nên ưu tiên các dòng vợt trọng lượng {rec_weight}, điểm cân bằng {rec_balance} "
        f"và độ cứng thân {rec_stiffness}. Mức căng cước lý tưởng để phát huy tối đa hiệu quả là {rec_tension}."
    )

    # 3. Gọi Gemini AI để phân tích sâu và viết lời khuyên cá nhân hóa
    api_key = os.getenv('GEMINI_API_KEY')
    if api_key:
        try:
            import google.generativeai as genai
            import json
            genai.configure(api_key=api_key)
            model = genai.GenerativeModel('gemini-2.5-flash')

            candidates_text = ""
            for sc, r in top_candidates:
                candidates_text += (
                    f"- ID: {r.ID_String} | Tên: {r.Name} | Hãng: {r.Brand} | Giá: {r.Price} | "
                    f"Trọng lượng: {r.RacketWeight} | Điểm cân bằng: {r.RacketBalance} | "
                    f"Độ cứng: {r.RacketStiffness} | Căng tối đa: {r.RacketMaxTension} LBS | Điểm khớp kỹ thuật: {sc}%\n"
                )

            prompt = f"""Bạn là Huấn Luyện Viên Cầu Lông chuyên nghiệp tại shop PT Sport.
HỒ SƠ NGƯỜI CHƠI:
- Trình độ: {level}
- Lực cổ tay: {wrist}
- Lối đánh: {play_style}
- Ngân sách: {budget}
- Ghi chú thêm: {extra_note if extra_note else 'Không có'}

DANH SÁCH VỢT ỨNG CỬ VIÊN CỦA SHOP:
{candidates_text}

NHIỆM VỤ:
Hãy chọn ra tối đa 3 cây vợt phù hợp nhất từ danh sách trên (chỉ chọn ID có trong danh sách) và trả về DUY NHẤT một chuỗi JSON hợp lệ theo đúng cấu trúc sau (không bọc markdown ```json):
{{
  "summary_advice": "Đoạn văn ngắn (2-3 câu) nhận xét chuyên môn về thể trạng, lối chơi của khách và giải thích tại sao nên chọn thông số {rec_weight}, {rec_balance}, thân {rec_stiffness}, mức căng {rec_tension}.",
  "recommendations": [
    {{
      "id": "ID_String của vợt",
      "match_percent": 95,
      "ai_reason": "Giải thích cụ thể (2-3 câu) vì sao cây vợt này hợp với lực cổ tay và lối đánh của người chơi, kèm lưu ý mức căng phù hợp."
    }}
  ]
}}"""
            resp = model.generate_content(prompt)
            raw_text = resp.text.strip()
            if raw_text.startswith('```'):
                raw_text = raw_text.strip('`')
                if raw_text.startswith('json'):
                    raw_text = raw_text[4:].strip()
            ai_json = json.loads(raw_text)

            if ai_json.get('summary_advice'):
                summary_advice = ai_json['summary_advice']

            if ai_json.get('recommendations'):
                racket_map = {r.ID_String: r for _, r in top_candidates}
                ai_recs = []
                for item in ai_json['recommendations'][:3]:
                    rid = item.get('id')
                    if rid in racket_map:
                        r = racket_map[rid]
                        ai_recs.append({
                            "id": r.ID_String,
                            "product_id": r.ProductID,
                            "name": r.Name,
                            "brand": r.Brand or 'Chính hãng',
                            "image": r.Image,
                            "price": r.to_dict()['price'],
                            "match_percent": item.get('match_percent', 90),
                            "weight": r.RacketWeight or 'Đang cập nhật',
                            "balance": r.RacketBalance or 'Đang cập nhật',
                            "stiffness": r.RacketStiffness or 'Đang cập nhật',
                            "max_tension": r.RacketMaxTension or 28,
                            "stock": r.Stock or 0,
                            "ai_reason": item.get('ai_reason', '')
                        })
                if ai_recs:
                    return {
                        "success": True,
                        "source": "gemini_ai",
                        "ideal_profile": ideal_profile,
                        "summary_advice": summary_advice,
                        "recommendations": ai_recs
                    }
        except Exception as e:
            print(f"AI Advisor Gemini fallback triggered: {e}")

    return {
        "success": True,
        "source": "rule_engine",
        "ideal_profile": ideal_profile,
        "summary_advice": summary_advice,
        "recommendations": fallback_recommendations
    }

if __name__ == '__main__':
    app.run(host='localhost', port=5000, debug=True)