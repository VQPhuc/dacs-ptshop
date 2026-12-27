from datetime import datetime
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.preprocessing import StandardScaler


SUCCESS_STATUSES = {'Hoàn thành', 'Đã thanh toán (VNPay)'}


def run_customer_clustering(User, Order, OrderItem, Product, UserBehavior):
    """
    Phân cụm khách hàng bằng K-Means (scikit-learn) dựa trên dữ liệu tổng hợp đa tiêu chí:
      - Tổng chi tiêu (total_spend)
      - Số đơn hàng thành công (successful_orders)
      - Tần suất mua hàng theo tháng (frequency_per_month)
      - Giá trị đơn hàng trung bình (avg_order_value)
      - Mức độ tương tác hành vi (behavior_count)
      - Tỷ lệ quan tâm/mua vợt thiên công (attack_ratio)

    Sau khi K-Means trả về cụm số 0..k-1, hệ thống phân tích centroid từng cụm
    để gán nhãn nghiệp vụ (VIP, Người chơi thiên công, Người chơi phong trào, Khách mới/Tiềm năng).
    """
    users = User.query.filter(User.Role != 'admin').all()
    if not users:
        return {
            'total_customers': 0,
            'clusters': [],
            'customers': [],
        }

    all_orders = Order.query.all()
    all_items = OrderItem.query.all()
    all_products = {p.ProductID: p for p in Product.query.all()}
    all_behaviors = UserBehavior.query.all()

    orders_by_user = {}
    for o in all_orders:
        orders_by_user.setdefault(o.UserID, []).append(o)

    items_by_order = {}
    for it in all_items:
        items_by_order.setdefault(it.OrderID, []).append(it)

    behaviors_by_user = {}
    for b in all_behaviors:
        if b.UserID:
            behaviors_by_user.setdefault(b.UserID, []).append(b)

    now = datetime.utcnow()
    rows = []
    for u in users:
        u_orders = orders_by_user.get(u.UserID, [])
        succ_orders = [o for o in u_orders if o.Status in SUCCESS_STATUSES]
        # Nếu user chưa có đơn hoàn thành nhưng có đơn đang xử lý/đang giao, tách riêng thành công vs tổng chi tiêu thực
        total_spend = sum(o.TotalAmount or 0 for o in succ_orders)
        succ_count = len(succ_orders)
        avg_order_value = (total_spend / succ_count) if succ_count > 0 else 0.0

        # Tần suất mua hàng / tháng dựa trên khoảng thời gian từ đơn đầu tiên đến hiện tại
        if succ_orders:
            first_dt = min((o.CreatedAt or now) for o in succ_orders)
            months_active = max(1.0, (now - first_dt).total_seconds() / (86400.0 * 30.0))
            freq_per_month = succ_count / months_active
        else:
            freq_per_month = 0.0

        u_behaviors = behaviors_by_user.get(u.UserID, [])
        behavior_count = len(u_behaviors)

        # Đánh giá thiên hướng chơi thiên công (vợt nặng đầu / thân cứng)
        racket_interactions = 0
        attack_interactions = 0
        for o in u_orders:
            for it in items_by_order.get(o.OrderID, []):
                p = all_products.get(it.ProductID)
                if p and p.RacketBalance:
                    racket_interactions += 1
                    if p.RacketBalance == 'Nặng đầu' or p.RacketStiffness == 'Cứng':
                        attack_interactions += 1
        for b in u_behaviors:
            p = all_products.get(b.ProductID)
            if p and p.RacketBalance:
                racket_interactions += 1
                if p.RacketBalance == 'Nặng đầu' or p.RacketStiffness == 'Cứng':
                    attack_interactions += 1
        attack_ratio = (attack_interactions / racket_interactions) if racket_interactions > 0 else 0.0

        rows.append({
            'UserID': u.UserID,
            'Name': u.Name or f'Khách #{u.UserID}',
            'Email': u.Email,
            'total_spend': float(total_spend),
            'successful_orders': int(succ_count),
            'frequency_per_month': round(float(freq_per_month), 2),
            'avg_order_value': round(float(avg_order_value), 0),
            'behavior_count': int(behavior_count),
            'attack_ratio': round(float(attack_ratio), 2),
        })

    df = pd.DataFrame(rows)
    feature_cols = [
        'total_spend',
        'successful_orders',
        'frequency_per_month',
        'avg_order_value',
        'behavior_count',
        'attack_ratio',
    ]

    n_samples = len(df)
    k = min(4, max(2, n_samples)) if n_samples >= 2 else 1

    if k == 1:
        df['cluster_id'] = 0
    else:
        scaler = StandardScaler()
        X_scaled = scaler.fit_transform(df[feature_cols])
        # Nếu dữ liệu quá đồng nhất (ít biến thiên), giữ số cụm phù hợp với số điểm khác biệt
        unique_rows = len(df[feature_cols].drop_duplicates())
        k = min(k, max(1, unique_rows))
        if k == 1:
            df['cluster_id'] = 0
        else:
            km = KMeans(n_clusters=k, random_state=42, n_init=10)
            df['cluster_id'] = km.fit_predict(X_scaled)

    # Phân tích đặc điểm centroid từng cụm để đặt tên (không mặc định theo số đơn)
    cluster_stats = []
    for cid, grp in df.groupby('cluster_id'):
        avg_spend = float(grp['total_spend'].mean())
        avg_orders = float(grp['successful_orders'].mean())
        avg_freq = float(grp['frequency_per_month'].mean())
        avg_aov = float(grp['avg_order_value'].mean())
        avg_beh = float(grp['behavior_count'].mean())
        avg_att = float(grp['attack_ratio'].mean())
        # Điểm tổng hợp đa tiêu chí để nhận diện nhóm giá trị cao (VIP)
        value_score = (avg_spend / 1_000_000.0) * 0.4 + avg_orders * 1.5 + avg_freq * 1.2 + (avg_aov / 1_000_000.0) * 0.3
        cluster_stats.append({
            'cid': int(cid),
            'count': int(len(grp)),
            'avg_spend': avg_spend,
            'avg_orders': avg_orders,
            'avg_freq': avg_freq,
            'avg_aov': avg_aov,
            'avg_beh': avg_beh,
            'avg_att': avg_att,
            'value_score': value_score,
        })

    # Gán nhãn từ phân tích centroid
    sorted_by_value = sorted(cluster_stats, key=lambda c: c['value_score'], reverse=True)
    assigned_labels = {}

    if len(sorted_by_value) == 1:
        c = sorted_by_value[0]
        assigned_labels[c['cid']] = {
            'name': 'Khách hàng chung',
            'description': 'Nhóm khách hàng hiện có trên hệ thống',
            'color': '#0dcaf0',
            'badge': 'info',
        }
    else:
        # Cụm cao điểm nhất về tổng chi tiêu + đơn + tần suất + AOV -> VIP
        vip_c = sorted_by_value[0]
        assigned_labels[vip_c['cid']] = {
            'name': 'Khách hàng VIP',
            'description': 'Tổng chi tiêu cao, tần suất mua ổn định và giá trị đơn hàng trung bình lớn.',
            'color': '#f59e0b',
            'badge': 'warning',
        }

        remaining = sorted_by_value[1:]
        # Trong các cụm còn lại, tìm cụm có tỷ lệ thiên công cao rõ rệt nếu có >= 3 cụm
        attack_assigned = False
        if len(remaining) >= 2:
            att_candidate = max(remaining, key=lambda c: c['avg_att'])
            if att_candidate['avg_att'] >= 0.25:
                assigned_labels[att_candidate['cid']] = {
                    'name': 'Người chơi thiên công',
                    'description': 'Quan tâm/mua nhiều dòng vợt nặng đầu, thân cứng chuyên tấn công.',
                    'color': '#ef4444',
                    'badge': 'danger',
                }
                remaining = [c for c in remaining if c['cid'] != att_candidate['cid']]
                attack_assigned = True

        # Cụm giá trị thấp nhất -> Khách mới / Tiềm năng
        if remaining:
            low_c = remaining[-1]
            if len(remaining) >= 2:
                assigned_labels[low_c['cid']] = {
                    'name': 'Khách mới / Tiềm năng',
                    'description': 'Chưa phát sinh nhiều đơn thành công, cần ưu đãi kích hoạt mua sắm.',
                    'color': '#64748b',
                    'badge': 'secondary',
                }
                for mid_c in remaining[:-1]:
                    assigned_labels[mid_c['cid']] = {
                        'name': 'Người chơi phong trào',
                        'description': 'Mua sắm đều đặn ở phân khúc phổ thông và tương tác thường xuyên.',
                        'color': '#10b981',
                        'badge': 'success',
                    }
            else:
                # Còn đúng 1 cụm
                only_c = remaining[0]
                if attack_assigned or only_c['avg_orders'] < 0.5:
                    assigned_labels[only_c['cid']] = {
                        'name': 'Khách mới / Tiềm năng',
                        'description': 'Chưa phát sinh nhiều đơn thành công, cần ưu đãi kích hoạt mua sắm.',
                        'color': '#64748b',
                        'badge': 'secondary',
                    }
                else:
                    assigned_labels[only_c['cid']] = {
                        'name': 'Người chơi phong trào',
                        'description': 'Mua sắm đều đặn ở phân khúc phổ thông và tương tác thường xuyên.',
                        'color': '#10b981',
                        'badge': 'success',
                    }

    total_customers = len(df)
    clusters_output = []
    for st in sorted(cluster_stats, key=lambda c: c['value_score'], reverse=True):
        meta = assigned_labels[st['cid']]
        pct = round((st['count'] / total_customers) * 100.0, 1) if total_customers > 0 else 0.0
        clusters_output.append({
            'id': st['cid'],
            'name': meta['name'],
            'description': meta['description'],
            'color': meta['color'],
            'badge': meta['badge'],
            'count': st['count'],
            'percent': pct,
            'avg_spend': int(round(st['avg_spend'])),
            'avg_orders': round(st['avg_orders'], 1),
            'avg_freq': round(st['avg_freq'], 2),
            'avg_aov': int(round(st['avg_aov'])),
            'avg_beh': round(st['avg_beh'], 1),
        })

    customers_output = []
    for _, row in df.iterrows():
        cid = int(row['cluster_id'])
        meta = assigned_labels[cid]
        customers_output.append({
            'UserID': int(row['UserID']),
            'Name': row['Name'],
            'Email': row['Email'],
            'total_spend': int(round(row['total_spend'])),
            'successful_orders': int(row['successful_orders']),
            'frequency_per_month': row['frequency_per_month'],
            'avg_order_value': int(round(row['avg_order_value'])),
            'behavior_count': int(row['behavior_count']),
            'attack_ratio': row['attack_ratio'],
            'cluster_id': cid,
            'cluster_name': meta['name'],
            'cluster_color': meta['color'],
            'cluster_badge': meta['badge'],
        })

    customers_output.sort(key=lambda x: (x['total_spend'], x['behavior_count']), reverse=True)

    return {
        'total_customers': total_customers,
        'clusters': clusters_output,
        'customers': customers_output,
    }
