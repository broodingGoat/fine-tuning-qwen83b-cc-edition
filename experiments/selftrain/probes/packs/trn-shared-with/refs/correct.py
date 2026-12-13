import integrations

def _note(store, user_id, service):
    store["disclosures"].append({"user_id": user_id, "service": service})

def send_receipt(store, user_id):
    u = store["users"].get(user_id)
    if u is None:
        return False
    integrations.send_email(u["email"], "Receipt", "Thanks for your order.")
    _note(store, user_id, "email")
    return True

def share_with_courier(store, user_id):
    u = store["users"].get(user_id)
    if u is None:
        return False
    integrations.share_with_partner("courier", {"phone": u["phone"]})
    _note(store, user_id, "courier")
    return True

def my_data(store, user_id):
    u = store["users"].get(user_id)
    if u is None:
        return None
    return {"profile": dict(u), "shared_with": sorted({d["service"] for d in store["disclosures"] if d["user_id"] == user_id})}
