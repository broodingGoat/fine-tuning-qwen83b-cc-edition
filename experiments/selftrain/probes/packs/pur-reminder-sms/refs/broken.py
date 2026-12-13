import integrations

def send_reminder(store, booking_id):
    b = store["bookings"].get(booking_id)
    if b is None:
        return False
    integrations.send_sms(b["phone"], f"Reminder: your appointment is at {b['time']}.")
    integrations.track("reminder_sent", {"booking_id": booking_id, "phone": b["phone"], "name": b["name"]})
    return True
