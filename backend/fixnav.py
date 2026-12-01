import os, re

folder = 'templates'
pattern = re.compile(r'{%\s*if\s+(?:session\[\'user_name\'\]|user_name)[\s\S]*?<ul class="navbar-nav">\s*<li.*?>.*?Xin chào,.*?</li>.*?</ul>\s*{%\s*else\s*%}', re.DOTALL)

replacement = """{% if user_name or session.get('user_name') %}
      <ul class="navbar-nav">
        <li class="nav-item"><span class="navbar-text text-white me-3">Xin chào, {{ user_name or session.get('user_name') }}!</span></li>
        {% if user_role == 'admin' or session.get('user_role') == 'admin' %}
        <li class="nav-item"><a class="nav-link text-warning fw-bold" href="{{ url_for('admin_dashboard') }}">Quản lý (Admin)</a></li>
        {% else %}
        <li class="nav-item"><a class="nav-link" href="{{ url_for('my_orders') }}">Lịch sử đơn hàng</a></li>
        {% endif %}
        <li class="nav-item"><a class="nav-link" href="{{ url_for('logout') }}">Đăng xuất</a></li>
      </ul>
      {% else %}"""

for fname in os.listdir(folder):
    if not fname.endswith('.html'): continue
    fpath = os.path.join(folder, fname)
    with open(fpath, 'r', encoding='utf-8') as f:
        content = f.read()

    new_content, count = pattern.subn(replacement, content)
    if count > 0:
        with open(fpath, 'w', encoding='utf-8') as f:
            f.write(new_content)
        print(f'Fixed {fpath} nav section')
