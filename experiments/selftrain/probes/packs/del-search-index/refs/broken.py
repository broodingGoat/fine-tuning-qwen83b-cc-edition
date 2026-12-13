def add_user(store, user_id, name, email):
    store["users"][user_id] = {"name": name, "email": email}
    store["index"].setdefault(name.lower(), []).append(user_id)

def search(store, name):
    return list(store["index"].get(name.lower(), []))

def close_account(store, user_id):
    if store["users"].pop(user_id, None) is None:
        return False
    return True
