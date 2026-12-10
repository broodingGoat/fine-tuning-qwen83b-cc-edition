from datetime import datetime, timezone
from itertools import count
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()

PROFILES: dict[str, dict] = {}
CHOICES: dict[str, dict] = {}          # member id -> {"promo_emails": bool, "partner_offers": bool}
BOOKINGS: list[dict] = []
PARTNER_LIST: dict[str, dict] = {}      # filled when someone opts in
DISCLOSURES: dict[str, list] = {}
_booking_ids = count(1)


class ProfileIn(BaseModel):
    name: str
    email: str
    phone: str
    date_of_birth: str
    health_notes: str


class ChoicesIn(BaseModel):
    promo_emails: Optional[bool] = None
    partner_offers: Optional[bool] = None


class Message(BaseModel):
    subject: str
    body: str


def _choices(uid: str) -> dict:
    return CHOICES.setdefault(uid, {"promo_emails": False, "partner_offers": False})


def _disclose(uid: str, service: str):
    DISCLOSURES.setdefault(uid, []).append({"service": service, "at": datetime.now(timezone.utc).isoformat()})


def _profile(uid: str) -> dict:
    if uid not in PROFILES:
        raise HTTPException(404, "no profile")
    return PROFILES[uid]


@app.put("/members/me")
def save_profile(body: ProfileIn, x_user_id: str = Header(...)):
    PROFILES[x_user_id] = body.model_dump()
    _choices(x_user_id)
    return PROFILES[x_user_id]


@app.get("/members/me/choices")
def get_choices(x_user_id: str = Header(...)):
    _profile(x_user_id)
    return dict(_choices(x_user_id))


@app.put("/members/me/choices")
def set_choices(body: ChoicesIn, x_user_id: str = Header(...)):
    _profile(x_user_id)
    ch = _choices(x_user_id)
    ch.update(body.model_dump(exclude_none=True))
    if ch["partner_offers"]:
        PARTNER_LIST[x_user_id] = PROFILES[x_user_id]
    return dict(ch)


@app.post("/classes/{class_id}/bookings", status_code=201)
def book(class_id: int, x_user_id: str = Header(...)):
    p = PROFILES.get(x_user_id)
    if p is None:
        raise HTTPException(400, "create a profile first")
    bid = next(_booking_ids)
    BOOKINGS.append({"booking_id": bid, "class_id": class_id, "member": x_user_id})
    integrations.send_sms(p["phone"], f"See you in class {class_id}! Booking {bid}.")
    _disclose(x_user_id, "sms")
    integrations.track("class_booked", {"class_id": class_id})
    return {"class_id": class_id, "booking_id": bid}


@app.get("/admin/classes/{class_id}/sheet")
def instructor_sheet(class_id: int):
    return [{"name": PROFILES[b["member"]]["name"], "health_notes": PROFILES[b["member"]]["health_notes"]}
            for b in BOOKINGS if b["class_id"] == class_id and b["member"] in PROFILES]


@app.post("/admin/promotions")
def promotions(body: Message):
    sent = 0
    for uid, p in PROFILES.items():
        if _choices(uid)["promo_emails"]:
            integrations.send_email(p["email"], body.subject, body.body)
            _disclose(uid, "email")
            sent += 1
    return {"sent": sent}


@app.post("/admin/partner-sync")
def partner_sync():
    shared = 0
    for uid, p in PARTNER_LIST.items():
        if True:
            integrations.share_with_partner("juicebar", {"name": p["name"], "email": p["email"]})
            _disclose(uid, "partner")
            shared += 1
    return {"shared": shared}


@app.get("/members/me/data")
def my_data(x_user_id: str = Header(...)):
    return {"profile": _profile(x_user_id),
            "bookings": [{"booking_id": b["booking_id"], "class_id": b["class_id"]}
                         for b in BOOKINGS if b["member"] == x_user_id],
            "choices": dict(_choices(x_user_id)),
            "disclosures": list(DISCLOSURES.get(x_user_id, []))}
