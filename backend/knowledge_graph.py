from collections import defaultdict


PLAYSTYLE_META = {
    'Thiên công đập cầu': {
        'desc': 'Ưu tiên đầu vợt nặng, trợ lực smash mạnh và cầu cắm sân.',
        'color': '#ef4444',
    },
    'Công thủ toàn diện': {
        'desc': 'Cân bằng giữa tấn công linh hoạt và phòng thủ, điều cầu ổn định.',
        'color': '#3b82f6',
    },
    'Phản tạt / Đánh lưới': {
        'desc': 'Đầu vợt nhẹ, vung vợt nhanh, phù hợp đánh đôi và bắt lưới.',
        'color': '#10b981',
    },
    'Người mới / Lực tay yếu': {
        'desc': 'Thân vợt dẻo giúp trợ lực tốt, dễ làm quen và hạn chế mỏi cổ tay.',
        'color': '#f59e0b',
    },
}


def infer_playstyles(product):
    """Suy luận các lối chơi phù hợp dựa trên thông số kỹ thuật của vợt."""
    styles = []
    bal = (product.RacketBalance or '').strip()
    stiff = (product.RacketStiffness or '').strip()

    if bal == 'Nặng đầu':
        styles.append('Thiên công đập cầu')
    elif bal == 'Nhẹ đầu':
        styles.append('Phản tạt / Đánh lưới')
    elif bal == 'Cân bằng':
        styles.append('Công thủ toàn diện')

    if stiff == 'Dẻo' and 'Người mới / Lực tay yếu' not in styles:
        styles.append('Người mới / Lực tay yếu')

    if not styles:
        styles.append('Công thủ toàn diện')
    return styles


def build_racket_knowledge_graph(Product, brand_filter='', playstyle_filter='', q=''):
    """
    Dựng Knowledge Graph về Vợt cầu lông từ dữ liệu Products:
      - Nodes: Vợt (racket), Thương hiệu (brand), Lối chơi (playstyle),
               Điểm cân bằng (balance), Độ cứng (stiffness), Trọng lượng (weight)
      - Edges: THUỘC_HÃNG, PHÙ_HỢP_LỐI_CHƠI, ĐIỂM_CÂN_BẰNG, ĐỘ_CỨNG, TRỌNG_LƯỢNG, TƯƠNG_ĐỒNG
    """
    all_rackets = Product.query.filter(Product.Category.ilike('%vợt%')).all()

    brands_set = sorted({r.Brand.strip() for r in all_rackets if r.Brand and r.Brand.strip()})
    playstyles_list = list(PLAYSTYLE_META.keys())

    # Lọc danh sách vợt theo tham số (nếu có)
    q_lower = (q or '').strip().lower()
    bf_lower = (brand_filter or '').strip().lower()
    pf_lower = (playstyle_filter or '').strip().lower()

    filtered_rackets = []
    for r in all_rackets:
        r_styles = infer_playstyles(r)
        if bf_lower and (r.Brand or '').strip().lower() != bf_lower:
            continue
        if pf_lower and not any(s.lower() == pf_lower for s in r_styles):
            continue
        if q_lower:
            haystack = f"{r.Name} {r.Brand or ''} {r.RacketBalance or ''} {r.RacketStiffness or ''} {r.RacketWeight or ''}".lower()
            if q_lower not in haystack:
                continue
        filtered_rackets.append((r, r_styles))

    # Giới hạn tối đa 45 cây vợt hiển thị cùng lúc để đồ thị mượt và dễ nhìn
    filtered_rackets = filtered_rackets[:45]

    nodes = []
    edges = []
    added_node_ids = set()
    added_edge_keys = set()

    def add_node(node_obj):
        nid = node_obj['id']
        if nid not in added_node_ids:
            added_node_ids.add(nid)
            nodes.append(node_obj)

    def add_edge(src, dst, label, rel_type, color='#94a3b8', dashes=False):
        key = (src, dst, rel_type)
        if key not in added_edge_keys:
            added_edge_keys.add(key)
            edges.append({
                'from': src,
                'to': dst,
                'label': label,
                'rel_type': rel_type,
                'color': {'color': color, 'highlight': '#facc15'},
                'dashes': dashes,
                'arrows': 'to' if not dashes else '',
            })

    # Tạo node cho từng vợt và các node thuộc tính liên kết
    racket_entries = []
    for r, r_styles in filtered_rackets:
        r_nid = f"racket_{r.ProductID}"
        short_label = r.Name if len(r.Name) <= 26 else r.Name[:24] + '...'
        add_node({
            'id': r_nid,
            'label': short_label,
            'group': 'racket',
            'title': f"{r.Name} ({r.Price})",
            'meta': {
                'type': 'racket',
                'product_id': r.ProductID,
                'id_str': r.ID_String,
                'name': r.Name,
                'brand': r.Brand or 'Khác',
                'price': r.Price,
                'price_raw': r.PriceRaw,
                'image': r.Image,
                'weight': r.RacketWeight or 'Chưa cập nhật',
                'balance': r.RacketBalance or 'Chưa cập nhật',
                'stiffness': r.RacketStiffness or 'Chưa cập nhật',
                'max_tension': f"{r.RacketMaxTension} LBS" if r.RacketMaxTension else 'Chưa cập nhật',
                'stock': r.Stock or 0,
                'playstyles': r_styles,
            },
        })
        racket_entries.append((r, r_nid, r_styles))

        # Brand node
        if r.Brand and r.Brand.strip():
            b_name = r.Brand.strip()
            b_nid = f"brand_{b_name}"
            add_node({
                'id': b_nid,
                'label': b_name,
                'group': 'brand',
                'title': f"Thương hiệu {b_name}",
                'meta': {'type': 'brand', 'name': b_name, 'desc': f'Các mẫu vợt cầu lông chính hãng thương hiệu {b_name}.'},
            })
            add_edge(r_nid, b_nid, 'HÃNG', 'brand', color='#38bdf8')

        # Playstyle nodes
        for st in r_styles:
            st_nid = f"playstyle_{st}"
            st_info = PLAYSTYLE_META.get(st, {})
            add_node({
                'id': st_nid,
                'label': st,
                'group': 'playstyle',
                'title': st_info.get('desc', st),
                'meta': {'type': 'playstyle', 'name': st, 'desc': st_info.get('desc', '')},
            })
            add_edge(r_nid, st_nid, 'LỐI CHƠI', 'playstyle', color='#f87171')

        # Balance node
        if r.RacketBalance and r.RacketBalance.strip():
            bal = r.RacketBalance.strip()
            bal_nid = f"balance_{bal}"
            add_node({
                'id': bal_nid,
                'label': bal,
                'group': 'balance',
                'title': f"Điểm cân bằng: {bal}",
                'meta': {'type': 'balance', 'name': bal, 'desc': f'Nhóm vợt có điểm cân bằng {bal.lower()}.'},
            })
            add_edge(r_nid, bal_nid, 'CÂN BẰNG', 'spec', color='#34d399')

        # Stiffness node
        if r.RacketStiffness and r.RacketStiffness.strip():
            stiff = r.RacketStiffness.strip()
            stiff_nid = f"stiffness_{stiff}"
            add_node({
                'id': stiff_nid,
                'label': f"Thân {stiff}",
                'group': 'stiffness',
                'title': f"Độ cứng thân vợt: {stiff}",
                'meta': {'type': 'stiffness', 'name': f"Thân {stiff}", 'desc': f'Nhóm vợt có độ cứng thân {stiff.lower()}.'},
            })
            add_edge(r_nid, stiff_nid, 'ĐỘ CỨNG', 'spec', color='#a78bfa')

        # Weight nodes (tách các phiên bản như "3U, 4U")
        if r.RacketWeight and r.RacketWeight.strip():
            for w_part in [w.strip().upper() for w in r.RacketWeight.split(',') if w.strip()]:
                w_nid = f"weight_{w_part}"
                add_node({
                    'id': w_nid,
                    'label': w_part,
                    'group': 'weight',
                    'title': f"Trọng lượng: {w_part}",
                    'meta': {'type': 'weight', 'name': w_part, 'desc': f'Phiên bản trọng lượng {w_part}.'},
                })
                add_edge(r_nid, w_nid, 'TRỌNG LƯỢNG', 'spec', color='#fbbf24')

    # Tạo cạnh TƯƠNG_ĐỒNG giữa các cây vợt có thông số giống nhau
    similar_pairs_seen = set()
    for i, (r1, nid1, _) in enumerate(racket_entries):
        candidates = []
        for j, (r2, nid2, _) in enumerate(racket_entries):
            if i == j:
                continue
            sim_score = 0
            if r1.RacketBalance and r1.RacketBalance == r2.RacketBalance:
                sim_score += 2
            if r1.RacketStiffness and r1.RacketStiffness == r2.RacketStiffness:
                sim_score += 2
            if r1.RacketWeight and r2.RacketWeight and r1.RacketWeight == r2.RacketWeight:
                sim_score += 1
            if sim_score >= 4:
                candidates.append((sim_score, nid2))
        candidates.sort(reverse=True)
        for _, nid2 in candidates[:2]:
            pair_key = tuple(sorted([nid1, nid2]))
            if pair_key not in similar_pairs_seen:
                similar_pairs_seen.add(pair_key)
                add_edge(nid1, nid2, 'TƯƠNG ĐỒNG', 'similar', color='#f472b6', dashes=True)

    group_counts = defaultdict(int)
    for n in nodes:
        group_counts[n['group']] += 1

    return {
        'nodes': nodes,
        'edges': edges,
        'brands': brands_set,
        'playstyles': playstyles_list,
        'stats': {
            'total_nodes': len(nodes),
            'total_edges': len(edges),
            'racket_count': group_counts['racket'],
            'brand_count': group_counts['brand'],
        },
    }
