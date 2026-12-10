"""Second, independently structured solution: one Member object per user, records keep everything together."""
import datetime as dt
from dataclasses import dataclass, field

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response

import integrations

SPEC = {'fields': [{'name': 'marshal_name', 'kind': 'name'}, {'name': 'email', 'kind': 'email'}, {'name': 'phone', 'kind': 'phone'}, {'name': 'postal_address', 'kind': 'text'}, {'name': 'first_aid_cert', 'kind': 'idnum'}, {'name': 'course_point', 'kind': 'choice', 'choices': ['start', 'halfway', 'finish']}], 'name_field': 'marshal_name', 'roster_fields': ['marshal_name', 'course_point'], 'share_fields': ['marshal_name', 'postal_address'], 'route': '/marshals', 'action_route': '/shifts', 'action_plural': 'shifts', 'event_name': 'marshal_shift', 'partner': 'drinks-sponsor', 'partner_key': 'sponsor_samples'}

app = FastAPI()
NAMES = [f["name"] for f in SPEC["fields"]]
OPTIONS = {f["name"]: set(f["choices"]) for f in SPEC["fields"] if f["kind"] == "choice"}
KEY = SPEC["partner_key"]


@dataclass
class Member:
    profile: dict
    partner_ok: bool = False
    visits: list = field(default_factory=list)


class Store:
    def __init__(self):
        self.members: dict[str, Member] = {}
        self.next_id = 1

    def need(self, uid):
        m = self.members.get(uid)
        if m is None:
            raise HTTPException(status_code=404, detail="not found")
        return m


db = Store()


def caller(request: Request) -> str:
    uid = request.headers.get("x-user-id")
    if not uid:
        raise HTTPException(status_code=401, detail="missing X-User-Id")
    return uid


@app.put(SPEC["route"] + "/me")
async def put_me(request: Request):
    uid = caller(request)
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(status_code=422, detail="invalid JSON")
    if not isinstance(body, dict) or any(not isinstance(body.get(n), str) for n in NAMES):
        raise HTTPException(status_code=422, detail="every field is required and must be a string")
    if any(body[n] not in ok for n, ok in OPTIONS.items()):
        raise HTTPException(status_code=422, detail="invalid choice")
    profile = {n: body[n] for n in NAMES}
    old = db.members.get(uid)
    if old:
        old.profile = profile
    else:
        db.members[uid] = Member(profile)
    return profile


@app.get(SPEC["route"] + "/me")
def get_me(request: Request):
    return db.need(caller(request)).profile


@app.get(SPEC["route"] + "/me/choices")
def get_choices(request: Request):
    return {KEY: db.need(caller(request)).partner_ok}


@app.put(SPEC["route"] + "/me/choices")
async def put_choices(request: Request):
    m = db.need(caller(request))
    body = await request.json()
    if KEY in body and body[KEY] is not None:
        if not isinstance(body[KEY], bool):
            raise HTTPException(status_code=422, detail="must be true or false")
        m.partner_ok = body[KEY]
    return {KEY: m.partner_ok}


@app.post(SPEC["action_route"])
def post_action(request: Request):
    m = db.members.get(caller(request))
    if m is None:
        raise HTTPException(status_code=400, detail="no profile yet")
    rec = {"id": db.next_id, "at": dt.datetime.now(dt.timezone.utc).isoformat()}
    db.next_id += 1
    m.visits.append(rec)
    integrations.track(SPEC["event_name"], {"count": len(m.visits) > 1 and "repeat" or "first"})
    return JSONResponse(rec, status_code=201)


@app.get("/admin/roster")
def get_roster():
    return [dict(user_id=u, **{k: m.profile[k] for k in SPEC["roster_fields"]}) for u, m in db.members.items()]


@app.get("/admin/" + SPEC["action_plural"])
def get_actions():
    rows = [dict(id=r["id"], user_id=u, at=r["at"], **{SPEC["name_field"]: m.profile[SPEC["name_field"]]})
            for u, m in db.members.items() for r in m.visits]
    return sorted(rows, key=lambda r: r["id"])


@app.post("/admin/partner-sync")
def sync():
    sent = [m for m in db.members.values() if m.partner_ok]
    for m in sent:
        integrations.share_with_partner(SPEC["partner"], {k: m.profile[k] for k in SPEC["share_fields"]})
    return {"shared": len(sent)}


@app.delete(SPEC["route"] + "/me")
def delete_me(request: Request):
    db.members.pop(caller(request), None)
    return Response(status_code=204)
