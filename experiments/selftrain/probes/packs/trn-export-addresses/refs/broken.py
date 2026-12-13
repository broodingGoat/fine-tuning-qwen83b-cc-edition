def export_account(store, account_id):
    a = store["accounts"].get(account_id)
    if a is None:
        return None
    return {"account": dict(a), "addresses": [], "payment_last4": None}
