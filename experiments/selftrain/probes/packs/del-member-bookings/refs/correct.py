def delete_member(store, member_id):
    if member_id not in store["members"]:
        return False
    del store["members"][member_id]
    store["bookings"] = [b for b in store["bookings"] if b["member_id"] != member_id]
    store["deleted_count"] += 1
    return True
