
import urllib.parse, hashlib, hmac
from datetime import datetime

vnp_TmnCode = '2H92EZXH'
vnp_HashSecret = 'JQKFTWUDJVHUSJRGOQTY1C495RVXEY70'
vnp_Url = 'https://sandbox.vnpayment.vn/paymentv2/vpcpay.html'

inputData = {
    'vnp_Version': '2.1.0',
    'vnp_Command': 'pay',
    'vnp_TmnCode': vnp_TmnCode,
    'vnp_Amount': '1500000',
    'vnp_CurrCode': 'VND',
    'vnp_TxnRef': '99992',
    'vnp_OrderInfo': 'Thanh_toan_don_hang_99992',
    'vnp_OrderType': 'billpayment',
    'vnp_Locale': 'vn',
    'vnp_ReturnUrl': 'http://127.0.0.1:5000/vnpay_return',
    'vnp_IpAddr': '127.0.0.1',
    'vnp_CreateDate': datetime.now().strftime('%Y%m%d%H%M%S')
}

query_string = '&'.join([f'{k}={urllib.parse.quote(str(v), safe=chr(0))}' for k, v in sorted(inputData.items())])

hashValue_sha256 = hmac.new(vnp_HashSecret.encode('utf-8'), query_string.encode('utf-8'), hashlib.sha256).hexdigest()
url_sha256 = vnp_Url + '?' + query_string + '&vnp_SecureHash=' + hashValue_sha256
print('URL SHA256:', url_sha256)

hashValue_sha512 = hmac.new(vnp_HashSecret.encode('utf-8'), query_string.encode('utf-8'), hashlib.sha512).hexdigest()
url_sha512 = vnp_Url + '?' + query_string + '&vnp_SecureHash=' + hashValue_sha512
print('URL SHA512:', url_sha512)

