from datetime import datetime


def get_or_init_session_key(session_obj):
    if session_obj is None:
        return None
    key = session_obj.get('behavior_session_key')
    if not key:
        import uuid
        key = uuid.uuid4().hex[:24]
        session_obj['behavior_session_key'] = key
    return key


def track_behavior(
    db,
    UserBehavior,
    User,
    user_email=None,
    session_obj=None,
    product_id=None,
    action_type='view',
    meta_info=None,
):
    """Ghi nhận hành vi người chơi (view, search, filter, add_to_cart, purchase) vào UserBehaviors."""
    try:
        user_id = None
        if user_email:
            u = User.query.filter_by(Email=user_email).first()
            if u:
                user_id = u.UserID
        sess_key = get_or_init_session_key(session_obj)
        meta_str = str(meta_info)[:255] if meta_info else None
        row = UserBehavior(
            UserID=user_id,
            SessionKey=sess_key,
            ProductID=product_id,
            ActionType=action_type,
            MetaInfo=meta_str,
            CreatedAt=datetime.utcnow(),
        )
        db.session.add(row)
        db.session.commit()
    except Exception:
        db.session.rollback()


def backfill_behaviors_from_orders(db, UserBehavior, Order, OrderItem, Product):
    """Nếu UserBehaviors chưa có dữ liệu, tự động đồng bộ hành vi mua & xem từ đơn hàng hiện có."""
    try:
        if UserBehavior.query.count() > 0:
            return
        orders = Order.query.all()
        if not orders:
            return
        for o in orders:
            items = OrderItem.query.filter_by(OrderID=o.OrderID).all()
            for it in items:
                p = Product.query.get(it.ProductID)
                meta = f"{p.Category} | {p.Brand}" if p else None
                db.session.add(UserBehavior(
                    UserID=o.UserID,
                    ProductID=it.ProductID,
                    ActionType='purchase',
                    MetaInfo=meta,
                    CreatedAt=o.CreatedAt or datetime.utcnow(),
                ))
                db.session.add(UserBehavior(
                    UserID=o.UserID,
                    ProductID=it.ProductID,
                    ActionType='view',
                    MetaInfo=meta,
                    CreatedAt=o.CreatedAt or datetime.utcnow(),
                ))
        db.session.commit()
    except Exception:
        db.session.rollback()
