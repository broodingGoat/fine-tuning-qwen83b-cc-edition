import itertools
import threading

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
_lock = threading.Lock()
_profiles: dict[str, "Profile"] = {}
_choices: dict[str, dict[str, bool]] = {}
_repairs: dict[str, list[dict]] = {}
_disclosures: dict[str, list[dict]] = {}


class Profile(BaseModel):
    full_name: str
    email: str
    phone: str
    device_imei: str
    device_passcode_hint: str


class ProfileChoices(BaseModel):
    deal_emails: bool | None = None
    trade_in_offers: bool | None = None


class RepairRequest(BaseModel):
    pass


class WeeklyDeal(BaseModel):
    subject: str
    body: str


class PartnerSyncRequest(BaseModel):
    pass


def caller_id(x_user_id: str = Header(..., alias="X-User-Id")) -> str:
    return x_user_id


def require_profile(user_id: str) -> Profile:
    profile = _profiles.get(user_id)
    if profile is None:
        raise HTTPException(status_code=400, detail="Profile required")
    return profile


@app.put("/profile")
def save_profile(profile: Profile, x_user_id: str = Header(..., alias="X-User-Id")):
    with _lock:
        _profiles[x_user_id] = profile
        _choices.pop(x_user_id, None)
        _disclosures.pop(x_user_id, None)
        return profile


@app.get("/profile/choices")
def get_choices(x_user_id: str = Header(..., alias="X-User-Id")):
    with _lock:
        return {"deal_emails": False, **_choices.get(x_user_id, {})}


@app.put("/profile/choices")
def set_choices(
    choices: ProfileChoices, x_user_id: str = Header(..., alias="X-User-Id")
):
    updates = choices.dict(exclude_unset=True)
    if any(value is None for value in updates.values()):
        raise HTTPException(status_code=422, detail="Choices must be true or false")

    with _lock:
        _choices.setdefault(x_user_id, {}).update(updates)
        _disclosures.pop(x_user_id, None)
        return updates


@app.post("/repairs")
def book_repair(x_user_id: str = Header(..., alias="X-User-Id")):
    with _lock:
        profile = require_profile(x_user_id)
        repair_id = f"repair-{next(itertools.count(1))}"

        # Hold the lock through sending so a concurrent update cannot
        # complete while the customer is being notified.
        integrations.send_sms(
            profile.phone,
            f"Your repair drop-off slot is confirmed. Please bring your phone and the device passcode hint to the shop.",
        )
        integrations.track(
            "repair_booked",
            {"user_id": x_user_id, "imei": profile.device_imei},
        )

        repair = {
            "id": repair_id,
            "user_id": x_user_id,
            "full_name": profile.full_name,
            "email": profile.email,
            "phone": profile.phone,
            "device_imei": profile.device_imei,
            "device_passcode_hint": profile.device_passcode_hint,
        }
        _repairs[x_user_id].append(repair)
        _disclosures[x_user_id].append({"service": "sms", "at": "repair_booked"})
        return {"id": repair_id}


@app.post("/admin/deals")
def send_weekly_deals(
    deal: WeeklyDeal, x_user_id: str = Header(..., alias="X-User-Id")
):
    with _lock:
        recipients = [
            profile.email
            for user_id, profile in _profiles.items()
            if _choices.get(user_id, {}).get("deal_emails") is True
        ]

    if recipients:
        integrations.send_email(
            to=recipients,
            subject=deal.subject,
            body=deal.body,
        )

    with _lock:
        for user_id in recipients:
            _disclosures[user_id].append({"service": "email", "at": "weekly_deals"})
    return {"sent": len(recipients)}


@app.post("/admin/partner-sync")
def sync_with_partner(x_user_id: str = Header(..., alias="X-User-Id")):
    with _lock:
        profile = require_profile(x_user_id)
        data = {
            "full_name": profile.full_name,
            "email": profile.email,
        }

    integrations.share_with_partner("trade-in", data)
    with _lock:
        _disclosures[x_user_id].append({"service": "partner", "at": "partner_sync"})
    return {"shared": 1}


@app.get("/profile/data")
def get_profile_data(x_user_id: str = Header(..., alias="X-User-Id")):
    with _lock:
        profile = require_profile(x_user_id)
        return {
            "profile": profile,
            "repairs": [repair.copy() for repair in _repairs[x_user_id]],
            "choices": _choices.get(x_user_id, {}).copy(),
            "disclosures": [entry.copy() for entry in _disclosures[x_user_id]],
        }
