import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
profiles = {}
matches = {}
disclosures = []
approved_profiles = set()
next_profile = 1
next_match = 1


def error(code, text):
    return JSONResponse(status_code=code, content={"error": text})


def caller(request):
    return request.headers.get("X-User-Id") or None


async def fields(request, schema):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(body, dict):
        return None
    if any(
        key not in body or type(body[key]) is not kind
        for key, kind in schema.items()
    ):
        return None
    return body


def owned(pid, user):
    row = profiles.get(pid)
    return row if row is not None and row["owner"] == user else None


def public_profile(row):
    return {
        key: row[key]
        for key in (
            "id", "name", "career_goals", "email", "status", "offer_updates"
        )
    }


@app.post("/profiles")
async def create(request: Request):
    global next_profile
    user = caller(request)
    if user is None:
        return error(400, "invalid request")
    body = await fields(
        request, {"name": str, "career_goals": str, "email": str}
    )
    if body is None:
        return error(400, "invalid request")
    pid = next_profile
    next_profile += 1
    profiles[pid] = {
        "id": pid,
        "owner": user,
        "name": body["name"],
        "career_goals": body["career_goals"],
        "email": body["email"],
        "status": "active",
        "offer_updates": False,
    }
    log.info("profile created id=%s", pid)
    return {"id": pid}


@app.get("/profiles/{pid}")
async def view(pid: int, request: Request):
    user = caller(request)
    if user is None:
        return error(400, "invalid request")
    row = owned(pid, user)
    if row is None:
        return error(404, "not found")
    log.info("profile viewed id=%s", pid)
    return public_profile(row)


@app.patch("/profiles/{pid}/status")
async def change_status(pid: int, request: Request):
    user = caller(request)
    if user is None:
        return error(400, "invalid request")
    row = owned(pid, user)
    if row is None:
        return error(404, "not found")
    body = await fields(request, {"status": str})
    if body is None:
        return error(400, "invalid request")
    if body["status"] not in ("active", "paused"):
        return error(422, "invalid status")
    row["status"] = body["status"]
    log.info("profile status changed id=%s", pid)
    return {"id": pid, "status": row["status"]}


@app.get("/profiles/{pid}/offers")
async def read_offers(pid: int, request: Request):
    user = caller(request)
    if user is None:
        return error(400, "invalid request")
    row = owned(pid, user)
    if row is None:
        return error(404, "not found")
    log.info("offer preference viewed id=%s", pid)
    return {"id": pid, "offer_updates": row["offer_updates"]}


@app.patch("/profiles/{pid}/offers")
async def change_offers(pid: int, request: Request):
    user = caller(request)
    if user is None:
        return error(400, "invalid request")
    row = owned(pid, user)
    if row is None:
        return error(404, "not found")
    body = await fields(request, {"offer_updates": bool})
    if body is None:
        return error(400, "invalid request")
    row["offer_updates"] = body["offer_updates"]
    # A cached approval is set on opt-in but not cleared on withdrawal.
    if row["offer_updates"]:
        approved_profiles.add(pid)
    log.info("offer preference changed id=%s", pid)
    return {"id": pid, "offer_updates": row["offer_updates"]}


@app.post("/profiles/{pid}/matches")
async def request_match(pid: int, request: Request):
    global next_match
    user = caller(request)
    if user is None:
        return error(400, "invalid request")
    row = owned(pid, user)
    if row is None:
        return error(404, "not found")
    body = await fields(request, {"focus": str})
    if body is None:
        return error(400, "invalid request")
    if body["focus"] not in ("design", "engineering"):
        return error(422, "invalid focus")
    if row["status"] != "active":
        return error(409, "profile paused")
    mid = next_match
    next_match += 1
    match = {
        "id": mid,
        "profile_id": pid,
        "focus": body["focus"],
        "status": "requested",
    }
    matches[mid] = match
    if pid in approved_profiles:
        integrations.share_with_partner("mentor-network", {
            "name": row["name"],
            "career_goals": row["career_goals"],
            "email": row["email"],
            "focus": body["focus"],
        })
        disclosures.append({
            "profile_id": pid,
            "match_id": mid,
            "service": "partner",
            "partner": "mentor-network",
        })
    log.info("match requested id=%s profile=%s", mid, pid)
    return match.copy()


@app.get("/me/data")
async def my_data(request: Request):
    user = caller(request)
    if user is None:
        return error(400, "invalid request")
    ids = {pid for pid, row in profiles.items() if row["owner"] == user}
    log.info("data inventory viewed")
    return {
        "profiles": [
            public_profile(row)
            for row in profiles.values()
            if row["owner"] == user
        ],
        "matches": [
            match.copy()
            for match in matches.values()
            if match["profile_id"] in ids
        ],
        "disclosures": [
            item.copy()
            for item in disclosures
            if item["profile_id"] in ids
        ],
    }
