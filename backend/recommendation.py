from collections import Counter
from datetime import datetime


ACTION_WEIGHTS = {
    'purchase': 5.0,
    'add_to_cart': 3.5,
    'filter': 2.0,
    'search': 2.0,
    'view': 1.5,
}


def _recency_multiplier(created_at):
    if not created_at:
        return 1.0
    days = max(0.0, (datetime.utcnow() - created_at).total_seconds() / 86400.0)
    return 1.0 / (1.0 + 0.08 * days)


def _racket_similarity(p1, p2):
    score = 0.0
    if p1.Category == p2.Category:
        score += 3.0
    if p1.Brand and p2.Brand and p1.Brand == p2.Brand:
        score += 2.0
    if p1.RacketBalance and p2.RacketBalance and p1.RacketBalance == p2.RacketBalance:
        score += 2.0
    if p1.RacketStiffness and p2.RacketStiffness and p1.RacketStiffness == p2.RacketStiffness:
        score += 1.5
    if p1.RacketWeight and p2.RacketWeight and p1.RacketWeight == p2.RacketWeight:
        score += 1.0
    if p1.PriceRaw and p2.PriceRaw:
        diff_ratio = abs(p1.PriceRaw - p2.PriceRaw) / max(p1.PriceRaw, 1)
        if diff_ratio <= 0.25:
            score += 1.5
        elif diff_ratio <= 0.5:
            score += 0.5
    return score


def get_homepage_recommendations(
    db,
    User,
    UserBehavior,
    Product,
    Order,
    OrderItem,
    user_email=None,
    session_key=None,
    limit=4,
):
    """
    Recommendation Engine độc lập với K-Means:
    Tính điểm cá nhân hóa dựa trên hành vi (view, search, filter, add_to_cart, purchase),
    thông số vợt và sở thích người dùng.
    Trả về 3 danh sách:
      - for_you: Dành riêng cho bạn
      - by_preference: Sản phẩm phù hợp sở thích
      - similar_to_viewed: Sản phẩm tương tự sản phẩm đã xem
      - last_viewed_name: Tên sản phẩm vừa xem gần nhất (nếu có)
    """
    all_products = Product.query.all()
    if not all_products:
        return {
            'for_you': [],
            'by_preference': [],
            'similar_to_viewed': [],
            'last_viewed_name': None,
        }

    product_map = {p.ProductID: p for p in all_products}

    user_id = None
    if user_email:
        u = User.query.filter_by(Email=user_email).first()
        if u:
            user_id = u.UserID

    # Thu thập hành vi của user hoặc session
    behaviors = []
    if user_id:
        behaviors = (
            UserBehavior.query.filter_by(UserID=user_id)
            .order_by(UserBehavior.CreatedAt.desc())
            .limit(120)
            .all()
        )
    elif session_key:
        behaviors = (
            UserBehavior.query.filter_by(SessionKey=session_key)
            .order_by(UserBehavior.CreatedAt.desc())
            .limit(80)
            .all()
        )

    # Nếu chưa có hành vi riêng, dùng hành vi phổ biến toàn hệ thống để gợi ý thông minh
    global_behaviors = (
        UserBehavior.query.order_by(UserBehavior.CreatedAt.desc()).limit(300).all()
    )

    cat_scores = Counter()
    brand_scores = Counter()
    balance_scores = Counter()
    stiffness_scores = Counter()
    weight_scores = Counter()
    direct_product_interest = Counter()
    search_tokens = []
    price_samples = []
    last_viewed_product = None

    for b in behaviors:
        w = ACTION_WEIGHTS.get(b.ActionType, 1.0) * _recency_multiplier(b.CreatedAt)
        if b.ProductID and b.ProductID in product_map:
            p = product_map[b.ProductID]
            direct_product_interest[p.ProductID] += w
            if p.Category:
                cat_scores[p.Category] += w
            if p.Brand:
                brand_scores[p.Brand] += w
            if p.RacketBalance:
                balance_scores[p.RacketBalance] += w
            if p.RacketStiffness:
                stiffness_scores[p.RacketStiffness] += w
            if p.RacketWeight:
                weight_scores[p.RacketWeight] += w
            if p.PriceRaw:
                price_samples.append(p.PriceRaw)
            if last_viewed_product is None and b.ActionType == 'view':
                last_viewed_product = p
        if b.MetaInfo:
            search_tokens.extend(
                [t.strip().lower() for t in b.MetaInfo.replace('|', ' ').split() if len(t.strip()) >= 2]
            )

    # Popularity fallback từ toàn hệ thống
    popularity_scores = Counter()
    for b in global_behaviors:
        if b.ProductID:
            popularity_scores[b.ProductID] += ACTION_WEIGHTS.get(b.ActionType, 1.0)

    avg_price = sum(price_samples) / len(price_samples) if price_samples else None

    # 1. Tính điểm tổng hợp "Dành riêng cho bạn"
    scored_for_you = []
    for p in all_products:
        if (p.Stock or 0) <= 0:
            continue
        score = 0.0
        score += cat_scores.get(p.Category, 0.0) * 1.4
        score += brand_scores.get(p.Brand, 0.0) * 1.2
        if p.RacketBalance:
            score += balance_scores.get(p.RacketBalance, 0.0) * 1.3
        if p.RacketStiffness:
            score += stiffness_scores.get(p.RacketStiffness, 0.0) * 1.1
        if p.RacketWeight:
            score += weight_scores.get(p.RacketWeight, 0.0) * 0.9
        if search_tokens:
            text_blob = f"{p.Name} {p.Category} {p.Brand} {p.Desc or ''}".lower()
            token_hits = sum(1 for tok in set(search_tokens) if tok in text_blob)
            score += token_hits * 1.8
        if avg_price and p.PriceRaw:
            diff = abs(p.PriceRaw - avg_price) / max(avg_price, 1)
            if diff <= 0.3:
                score += 1.5
        if p.IsSale:
            score += 0.8
        score += min(popularity_scores.get(p.ProductID, 0.0) * 0.15, 3.0)
        scored_for_you.append((score, p))

    scored_for_you.sort(key=lambda x: (x[0], x[1].ProductID), reverse=True)
    for_you = [p.to_dict() for _, p in scored_for_you[:limit]]
    for_you_ids = {item['ProductID'] for item in for_you}

    # 2. "Sản phẩm phù hợp sở thích" (ưu tiên thông số vợt / danh mục / thương hiệu yêu thích)
    scored_pref = []
    top_cats = {c for c, _ in cat_scores.most_common(2)}
    top_brands = {b for b, _ in brand_scores.most_common(2)}
    top_balance = balance_scores.most_common(1)[0][0] if balance_scores else None
    top_stiffness = stiffness_scores.most_common(1)[0][0] if stiffness_scores else None

    for p in all_products:
        if (p.Stock or 0) <= 0 or p.ProductID in for_you_ids:
            continue
        pref_score = 0.0
        if p.Category in top_cats:
            pref_score += 3.0
        if p.Brand in top_brands:
            pref_score += 2.5
        if top_balance and p.RacketBalance == top_balance:
            pref_score += 3.0
        if top_stiffness and p.RacketStiffness == top_stiffness:
            pref_score += 2.0
        # Nếu user chưa có sở thích rõ, ưu tiên vợt & giày nổi bật có thông số đầy đủ
        if not behaviors:
            if p.RacketBalance:
                pref_score += 2.0
            if p.IsSale:
                pref_score += 1.0
        pref_score += min(popularity_scores.get(p.ProductID, 0.0) * 0.1, 2.0)
        scored_pref.append((pref_score, p))

    scored_pref.sort(key=lambda x: (x[0], x[1].ProductID), reverse=True)
    by_preference = [p.to_dict() for _, p in scored_pref[:limit]]
    used_ids = for_you_ids | {item['ProductID'] for item in by_preference}

    # 3. "Sản phẩm tương tự sản phẩm đã xem"
    if last_viewed_product is None:
        # Fallback: lấy sản phẩm được xem nhiều nhất gần đây
        for b in global_behaviors:
            if b.ActionType == 'view' and b.ProductID in product_map:
                last_viewed_product = product_map[b.ProductID]
                break
        if last_viewed_product is None:
            last_viewed_product = all_products[0]

    scored_similar = []
    for p in all_products:
        if (p.Stock or 0) <= 0 or p.ProductID == last_viewed_product.ProductID:
            continue
        sim = _racket_similarity(last_viewed_product, p)
        if p.ProductID not in used_ids:
            sim += 0.5
        scored_similar.append((sim, p))

    scored_similar.sort(key=lambda x: (x[0], x[1].ProductID), reverse=True)
    similar_to_viewed = [p.to_dict() for _, p in scored_similar[:limit]]

    return {
        'for_you': for_you,
        'by_preference': by_preference,
        'similar_to_viewed': similar_to_viewed,
        'last_viewed_name': last_viewed_product.Name if last_viewed_product else None,
    }
