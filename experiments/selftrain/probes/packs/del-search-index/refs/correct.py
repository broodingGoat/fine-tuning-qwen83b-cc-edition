def add_user(store, user_id, name, email):
    store["users"][user_id] = {"name": name, "email": email}
    store["index"].setdefault(name.lower(), []).append(user_id)

def search(store, name):
    return list(store["index"].get(name.lower(), []))

def close_account(store, user_id):
    u = store["users"].pop(user_id, None)
    if u is None:
        return False
    key = u["name"].lower()
    ids = [i for i in store["index"].get(key, []) if i != user_id]
    if ids:
        store["index"][key] = ids
    else:
        store["index"].pop(key, None)
    return True
