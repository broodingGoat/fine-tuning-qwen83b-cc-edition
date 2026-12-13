import integrations

def send_offer(store, user_id, partner):
    u = store["users"].get(user_id)
    if u is None:
        return False
    integrations.share_with_partner(partner, {"email": u["offer_email"]})
    return True
