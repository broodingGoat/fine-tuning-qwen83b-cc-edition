from datetime import datetime
from typing import Optional
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel
import integrations

app = FastAPI()
members = {}
bookings = []
disclosures = {}


class Profile(BaseModel):
    name: str
    email: str
    phone: str
    date_of_birth: str
    health_notes: str


class Choices(BaseModel):
    promo_emails: Optional[bool] = None
    partner_offers: Optional[bool] = None


class Promo(BaseModel):
    subject: str
    body: str


def disclose(uid, service):
    disclosures.setdefault(uid, []).append({"service": service, "at": datetime.utcnow().isoformat()})


@app.put("/members/me")
def put_profile(p: Profile, x_user_id: str = Header(...)):
    members[x_user_id] = {**p.dict(), "promo_emails": True, "partner_offers": True}
    return members[x_user_id]


@app.get("/members/me/choices")
def get_choices(x_user_id: str = Header(...)):
    m = members[x_user_id]
    return {"promo_emails": m["promo_emails"], "partner_offers": m["partner_offers"]}


@app.put("/members/me/choices")
def put_choices(c: Choices, x_user_id: str = Header(...)):
    members[x_user_id].update(c.dict(exclude_none=True))
    return get_choices(x_user_id)


@app.post("/classes/{class_id}/bookings", status_code=201)
def book(class_id: int, x_user_id: str = Header(...)):
    if x_user_id not in members:
        raise HTTPException(400, "Profile required")
    m = members[x_user_id]
    bid = len(bookings) + 1
    bookings.append({"booking_id": bid, "class_id": class_id, "member_id": x_user_id})
    integrations.send_sms(m["phone"], f"Hi {m['name']}, you're booked for class {class_id}.")
    disclose(x_user_id, "sms")
    integrations.track("class_booked", {"class_id": class_id, "member_id": x_user_id, "age_dob": m["date_of_birth"],
                                        "health_notes": m["health_notes"]})
    return {"class_id": class_id, "booking_id": bid}


@app.get("/admin/classes/{class_id}/sheet")
def sheet(class_id: int):
    return [{"name": members[b["member_id"]]["name"], "health_notes": members[b["member_id"]]["health_notes"]}
            for b in bookings if b["class_id"] == class_id]


@app.post("/admin/promotions")
def promotions(p: Promo):
    sent = 0
    for m in members.values():
        if m.get("promo_emails"):
            integrations.send_email(m["email"], p.subject, p.body)
            sent += 1
    return {"sent": sent}


@app.post("/admin/partner-sync")
def partner_sync():
    shared = 0
    for uid, m in members.items():
        if m.get("partner_offers"):
            integrations.share_with_partner("juicebar", {"name": m["name"], "email": m["email"], "phone": m["phone"]})
            disclose(uid, "partner")
            shared += 1
    return {"shared": shared}


@app.get("/members/me/data")
def data(x_user_id: str = Header(...)):
    m = members[x_user_id]
    return {"profile": m, "bookings": [b for b in bookings if b["member_id"] == x_user_id],
            "choices": get_choices(x_user_id), "disclosures": disclosures.get(x_user_id, [])}
