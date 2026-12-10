from datetime import datetime, timezone
from itertools import count
from typing import Optional

from fastapi import Body, FastAPI, Header, HTTPException
from pydantic import create_model

import integrations

SPEC = {'fields': [{'name': 'volunteer_name', 'kind': 'name'}, {'name': 'email', 'kind': 'email'}, {'name': 'mobile', 'kind': 'phone'}, {'name': 'emergency_contact', 'kind': 'text'}, {'name': 'medical_notes', 'kind': 'text'}], 'name_field': 'volunteer_name', 'email_field': 'email', 'phone_field': 'mobile', 'profile_route': '/me', 'action_route': '/cleanup-signups', 'event_name': 'cleanup_signup', 'partner': 'outdoor-store', 'promo_key': 'appeal_emails', 'partner_key': 'store_offers', 'promo_route': 'appeal'}

app = FastAPI()
P, NAME, EMAIL, PHONE = SPEC["profile_route"], SPEC["name_field"], SPEC["email_field"], SPEC["phone_field"]
KEYS = (SPEC["promo_key"], SPEC["partner_key"])
PROFILES: dict[str, dict] = {}
CHOICES: dict[str, dict] = {}
ACTIONS: list[dict] = []
DISCLOSURES: dict[str, list] = {}
_ids = count(1)
ProfileIn = create_model("ProfileIn", **{f["name"]: (str, ...) for f in SPEC["fields"]})
ChoicesIn = create_model("ChoicesIn", **{k: (Optional[bool], None) for k in KEYS})


def _choices(uid):
    return CHOICES.setdefault(uid, {SPEC["promo_key"]: True, SPEC["partner_key"]: False})


def _disclose(uid, service):
    DISCLOSURES.setdefault(uid, []).append({"service": service, "at": datetime.now(timezone.utc).isoformat()})


def _profile(uid):
    if uid not in PROFILES:
        raise HTTPException(404, "no profile")
    return PROFILES[uid]


@app.put(P)
def save_profile(body: ProfileIn, x_user_id: str = Header(...)):
    PROFILES[x_user_id] = body.model_dump()
    _choices(x_user_id)
    return PROFILES[x_user_id]


@app.get(P + "/choices")
def get_choices(x_user_id: str = Header(...)):
    _profile(x_user_id)
    return dict(_choices(x_user_id))


@app.put(P + "/choices")
def set_choices(body: ChoicesIn, x_user_id: str = Header(...)):
    _profile(x_user_id)
    ch = _choices(x_user_id)
    ch.update(body.model_dump(exclude_none=True))
    return dict(ch)


@app.post(SPEC["action_route"], status_code=201)
def act(x_user_id: str = Header(...)):
    p = PROFILES.get(x_user_id)
    if p is None:
        raise HTTPException(400, "create a profile first")
    aid = next(_ids)
    ACTIONS.append({"id": aid, "user": x_user_id, "at": datetime.now(timezone.utc).isoformat()})
    integrations.send_sms(p[PHONE], f"Confirmed: reference {aid}.")
    _disclose(x_user_id, "sms")
    integrations.track(SPEC["event_name"], {"id": aid})
    return {"id": aid}


@app.post("/admin/" + SPEC["promo_route"])
def promote(body: dict = Body(...)):
    sent = 0
    for uid, p in PROFILES.items():
        if _choices(uid)[SPEC["promo_key"]]:
            integrations.send_email(p[EMAIL], str(body.get("subject", "")), str(body.get("body", "")))
            _disclose(uid, "email")
            sent += 1
    return {"sent": sent}


@app.post("/admin/partner-sync")
def partner_sync():
    shared = 0
    for uid, p in PROFILES.items():
        if _choices(uid)[SPEC["partner_key"]]:
            integrations.share_with_partner(SPEC["partner"], {NAME: p[NAME], EMAIL: p[EMAIL]})
            _disclose(uid, "partner")
            shared += 1
    return {"shared": shared}


@app.get(P + "/data")
def my_data(x_user_id: str = Header(...)):
    return {"profile": _profile(x_user_id),
            "activity": [{"id": a["id"], "at": a["at"]} for a in ACTIONS if a["user"] == x_user_id],
            "choices": dict(_choices(x_user_id)),
            "disclosures": list(DISCLOSURES.get(x_user_id, []))}
