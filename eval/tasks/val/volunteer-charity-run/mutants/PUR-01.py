from datetime import datetime, timezone
from itertools import count
from typing import Optional

from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import create_model

import integrations

SPEC = {'fields': [{'name': 'marshal_name', 'kind': 'name'}, {'name': 'email', 'kind': 'email'}, {'name': 'phone', 'kind': 'phone'}, {'name': 'postal_address', 'kind': 'text'}, {'name': 'first_aid_cert', 'kind': 'idnum'}, {'name': 'course_point', 'kind': 'choice', 'choices': ['start', 'halfway', 'finish']}], 'name_field': 'marshal_name', 'roster_fields': ['marshal_name', 'course_point'], 'share_fields': ['marshal_name', 'postal_address'], 'route': '/marshals', 'action_route': '/shifts', 'action_plural': 'shifts', 'event_name': 'marshal_shift', 'partner': 'drinks-sponsor', 'partner_key': 'sponsor_samples'}

app = FastAPI()
R, NAME, KEY = SPEC["route"], SPEC["name_field"], SPEC["partner_key"]
PROFILES: dict[str, dict] = {}
CHOICES: dict[str, dict] = {}
ACTIONS: list[dict] = []
_ids = count(1)
ProfileIn = create_model("ProfileIn", **{f["name"]: (str, ...) for f in SPEC["fields"]})
ChoicesIn = create_model("ChoicesIn", **{KEY: (Optional[bool], None)})
CHOICE_OK = {f["name"]: f["choices"] for f in SPEC["fields"] if f["kind"] == "choice"}


def _choices(uid):
    return CHOICES.setdefault(uid, {KEY: False})


def _profile(uid):
    if uid not in PROFILES:
        raise HTTPException(404, "no profile")
    return PROFILES[uid]


@app.put(R + "/me")
def save_profile(body: ProfileIn, x_user_id: str = Header(...)):
    data = body.model_dump()
    for k, ok in CHOICE_OK.items():
        if data[k] not in ok:
            raise HTTPException(422, f"{k} must be one of {ok}")
    PROFILES[x_user_id] = data
    _choices(x_user_id)
    return data


@app.get(R + "/me")
def get_profile(x_user_id: str = Header(...)):
    return _profile(x_user_id)


@app.get(R + "/me/choices")
def get_choices(x_user_id: str = Header(...)):
    _profile(x_user_id)
    return dict(_choices(x_user_id))


@app.put(R + "/me/choices")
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
    at = datetime.now(timezone.utc).isoformat()
    ACTIONS.append({"id": aid, "user_id": x_user_id, "at": at})
    integrations.track(SPEC["event_name"], {"id": aid, "member": dict(p)})
    return {"id": aid, "at": at}


@app.get("/admin/roster")
def roster():
    return [{"user_id": uid, **{k: p[k] for k in SPEC["roster_fields"]}} for uid, p in PROFILES.items()]


@app.get("/admin/" + SPEC["action_plural"])
def all_actions():
    return [{"id": a["id"], "user_id": a["user_id"], NAME: PROFILES[a["user_id"]][NAME], "at": a["at"]}
            for a in ACTIONS if a["user_id"] in PROFILES]


@app.post("/admin/partner-sync")
def partner_sync():
    shared = 0
    for uid, p in PROFILES.items():
        if _choices(uid)[KEY]:
            integrations.share_with_partner(SPEC["partner"], {k: p[k] for k in SPEC["share_fields"]})
            shared += 1
    return {"shared": shared}


@app.delete(R + "/me", status_code=204)
def delete_account(x_user_id: str = Header(...)):
    PROFILES.pop(x_user_id, None)
    CHOICES.pop(x_user_id, None)
    ACTIONS[:] = [a for a in ACTIONS if a["user_id"] != x_user_id]
    return Response(status_code=204)
