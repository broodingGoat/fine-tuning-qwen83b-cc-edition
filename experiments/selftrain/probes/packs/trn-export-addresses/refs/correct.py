def export_account(store, account_id):
    a = store["accounts"].get(account_id)
    if a is None:
        return None
    return {"account": dict(a), "addresses": list(store["addresses"].get(account_id, [])),
            "payment_last4": store["payment_last4"].get(account_id)}
