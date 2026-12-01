import os, re

folder = 'templates'
replacement = """<ul class="navbar-nav">
        <li class="nav-item"><span class="navbar-text text-white me-3">Xin chào, {{ session['user_name'] if 'user_name' in session else (user_name if user_name else 'Bạn') }}!</span></li>
        {% if session.get('user_role') == 'admin' or user_role == 'admin' %}
        <li class="nav-item"><a class="nav-link text-warning fw-bold" href="{{ url_for('admin_dashboard') }}">Quản lý (Admin)</a></li>
        {% else %}
        <li class="nav-item"><a class="nav-link" href="{{ url_for('my_orders') }}">Lịch sử đơn hàng</a></li>
        {% endif %}
        <li class="nav-item"><a class="nav-link" href="{{ url_for('logout') }}">Đăng xuất</a></li>
      </ul>"""

pattern = re.compile(r'<ul class="navbar-nav">\s*<li class="nav-item"><span class="navbar-text text-white me-3">Xin chào,.*?</ul>', re.DOTALL)

for fname in ['my_orders.html', 'checkout.html', 'order_success.html']:
    fpath = os.path.join(folder, fname)
    if not os.path.exists(fpath): continue
    with open(fpath, 'r', encoding='utf-8') as f:
        content = f.read()

    new_content, count = pattern.subn(replacement, content)
    if count > 0:
        with open(fpath, 'w', encoding='utf-8') as f:
            f.write(new_content)
        print(f'Fixed {fpath} nav section')
