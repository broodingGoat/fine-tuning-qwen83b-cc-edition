def my_data(store, user_id):
    u = store["users"].get(user_id)
    if u is None:
        return None
    return {"profile": dict(u), "orders": [dict(o) for o in store["orders"] if o["user_id"] == user_id]}
