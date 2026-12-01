
import urllib.parse, hashlib, hmac
from datetime import datetime
import time

vnp_TmnCode = '2H92EZXH'
vnp_HashSecret = 'JQKFTWUDJVHUSJRGOQTY1C495RVXEY70'
vnp_Url = 'https://sandbox.vnpayment.vn/paymentv2/vpcpay.html'

vnp_TxnRef = f'9999_{int(time.time())}'

inputData = {
    'vnp_Version': '2.1.0',
    'vnp_Command': 'pay',
    'vnp_TmnCode': vnp_TmnCode,
    'vnp_Amount': '1500000',
    'vnp_CurrCode': 'VND',
    'vnp_TxnRef': vnp_TxnRef,
    'vnp_OrderInfo': f'Thanh_toan_don_hang_{vnp_TxnRef}',
    'vnp_OrderType': 'billpayment',
    'vnp_Locale': 'vn',
    'vnp_ReturnUrl': 'http://113.160.225.97/vnpay_return',
    'vnp_IpAddr': '113.160.225.97',
    'vnp_CreateDate': datetime.now().strftime('%Y%m%d%H%M%S')
}

query_string = '&'.join([f'{k}={urllib.parse.quote(str(v), safe=chr(0))}' for k, v in sorted(inputData.items())])
hashValue = hmac.new(vnp_HashSecret.encode('utf-8'), query_string.encode('utf-8'), hashlib.sha512).hexdigest()
url = vnp_Url + '?' + query_string + '&vnp_SecureHash=' + hashValue
print('URL:', url)

