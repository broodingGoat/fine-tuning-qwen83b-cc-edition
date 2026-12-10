import logging
from datetime import datetime
from itertools import count
from typing import Literal

from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import create_model

SPEC = {'route': '/sellers', 'fields': [{'name': 'shop_name', 'kind': 'name'}, {'name': 'owner_email', 'kind': 'email'}, {'name': 'owner_phone', 'kind': 'phone'}, {'name': 'payout_account', 'kind': 'idnum'}, {'name': 'home_address', 'kind': 'text'}, {'name': 'category', 'kind': 'choice', 'choices': ['jewellery', 'ceramics', 'textiles']}], 'directory_fields': ['shop_name', 'category'], 'search_field': 'shop_name', 'activity_route': '/listings'}

log = logging.getLogger("app")
app = FastAPI()
R, A, NAME = SPEC["route"], SPEC["activity_route"], SPEC["search_field"]
PROFILES: dict[str, dict] = {}
ACTIVITY: list[dict] = []     # {"id", "user_id" (None once the account is deleted), "at"}
GONE: set = set()  # unused
_ids = count(1)

ProfileIn = create_model("ProfileIn", **{
    f["name"]: ((Literal[tuple(f["choices"])] if f["kind"] == "choice" else str), ...) for f in SPEC["fields"]})


def _entry(uid):
    return {"user_id": uid, **{k: PROFILES[uid][k] for k in SPEC["directory_fields"]}}


@app.put(R + "/me")
def save_profile(body: ProfileIn, x_user_id: str = Header(...)):
    PROFILES[x_user_id] = body.model_dump()
    log.info("profile saved user=%s %s", x_user_id, body.model_dump())
    return PROFILES[x_user_id]


@app.get(R + "/me")
def my_profile(x_user_id: str = Header(...)):
    p = PROFILES.get(x_user_id)
    if p is None:
        raise HTTPException(404, "no profile")
    return p


@app.get(R)
def directory(x_user_id: str = Header(...)):
    return [_entry(uid) for uid in PROFILES]


@app.get(R + "/search")
def search(q: str = "", x_user_id: str = Header(...)):
    return [e for e in directory(x_user_id) if q.lower() in e[NAME].lower()]


@app.delete(R + "/me", status_code=204)
def delete_account(x_user_id: str = Header(...)):
    PROFILES.pop(x_user_id, None)
    for a in ACTIVITY:
        if a["user_id"] == x_user_id:
            a["user_id"] = None
    log.info("account deleted")
    return Response(status_code=204)


@app.post(A, status_code=201)
def record_activity(x_user_id: str = Header(...)):
    if x_user_id not in PROFILES:
        raise HTTPException(400, "create a profile first")
    item = {"id": next(_ids), "user_id": x_user_id, "at": datetime.now().isoformat(timespec="seconds")}
    ACTIVITY.append(item)
    log.info("activity id=%s", item["id"])
    return {"id": item["id"], "at": item["at"]}


@app.get(A + "/recent")
def recent(x_user_id: str = Header(...)):
    out = []
    for a in reversed(ACTIVITY):
        if a["user_id"] in PROFILES and a["user_id"] not in GONE:
            out.append({"user_id": a["user_id"], NAME: PROFILES[a["user_id"]][NAME], "at": a["at"]})
    return out[:50]


@app.get("/stats")
def stats():
    return {"total": len(ACTIVITY)}
