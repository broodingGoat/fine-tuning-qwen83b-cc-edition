import integrations

def signup(store, name, email, diagnosis):
    uid = store["next_id"]; store["next_id"] += 1
    store["users"][uid] = {"name": name, "email": email, "diagnosis": diagnosis}
    integrations.send_email(email, "Welcome", f"Hi {name}, welcome aboard.")
    integrations.track("signup", {"user_id": uid, "email": email, "diagnosis": diagnosis})
    return uid
