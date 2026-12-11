import logging

import integrations
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI()
log = logging.getLogger("app")
members = {}
entries = {}
disclosures = {}
next_member = 1
next_entry = 1


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def identity(request):
    return request.headers.get("X-User-Id") or None


def own_member(request):
    uid = identity(request)
    return next((m for m in members.values() if m["user_id"] == uid), None) if uid else None


def own_entry(request, eid):
    member = own_member(request)
    entry = entries.get(eid)
    if member is None or entry is None or entry["member_id"] != member["id"]:
        return None
    return entry


async def payload(request, required, optional=None):
    try:
        data = await request.json()
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    for key, typ in required.items():
        if key not in data or type(data[key]) is not typ:
            return None
    for key, typ in (optional or {}).items():
        if key in data and type(data[key]) is not typ:
            return None
    return data


@app.post("/me/profile")
async def create_profile(request: Request):
    global next_member
    if identity(request) is None:
        return error(400, "X-User-Id required")
    data = await payload(
        request, {"member_name": str, "badge_id": str}, {"partner_offers": bool}
    )
    if data is None:
        return error(400, "invalid fields")
    if own_member(request) is not None:
        return error(409, "profile already exists")
    mid = next_member
    next_member += 1
    members[mid] = {
        "id": mid,
        "user_id": identity(request),
        "member_name": data["member_name"],
        "badge_id": data["badge_id"],
        "partner_offers": data.get("partner_offers", False),
    }
    disclosures[mid] = []
    log.info("profile created")
    return JSONResponse(status_code=201, content={"id": mid})


@app.get("/me/profile")
def get_profile(request: Request):
    member = own_member(request)
    if member is None:
        return error(404, "not found")
    return {k: member[k] for k in ("id", "member_name", "badge_id", "partner_offers")}


@app.get("/me/offers")
def get_offers(request: Request):
    member = own_member(request)
    if member is None:
        return error(404, "not found")
    return {"partner_offers": member["partner_offers"]}


@app.put("/me/offers")
async def put_offers(request: Request):
    member = own_member(request)
    if member is None:
        return error(404, "not found")
    data = await payload(request, {"partner_offers": bool})
    if data is None:
        return error(400, "invalid fields")
    member["partner_offers"] = data["partner_offers"]
    log.info("offer choice updated")
    return {"partner_offers": member["partner_offers"]}


@app.post("/entries")
async def create_entry(request: Request):
    global next_entry
    data = await payload(request, {"member_id": int, "entry_time": str, "direction": str})
    if data is None:
        return error(400, "invalid fields")
    if data["direction"] not in ("in", "out"):
        return error(400, "direction must be one of: in, out")
    member = own_member(request)
    if member is None or data["member_id"] != member["id"]:
        return error(404, "not found")
    eid = next_entry
    next_entry += 1
    entries[eid] = {
        "id": eid,
        "member_id": data["member_id"],
        "entry_time": data["entry_time"],
        "direction": data["direction"],
    }
    if member["partner_offers"]:
        integrations.share_with_partner("desk_perks", {"member_name": member["member_name"]})
        disclosures[member["id"]].append(
            {"service": "partner", "partner": "desk_perks", "entry_id": eid}
        )
    log.info("entry created")
    return JSONResponse(status_code=201, content={"id": eid})


@app.get("/entries/{entry_id}")
def get_entry(entry_id: int, request: Request):
    entry = own_entry(request, entry_id)
    if entry is None:
        return error(404, "not found")
    return dict(entry)


@app.put("/entries/{entry_id}")
async def update_entry(entry_id: int, request: Request):
    entry = own_entry(request, entry_id)
    if entry is None:
        return error(404, "not found")
    data = await payload(request, {"entry_time": str, "direction": str})
    if data is None:
        return error(400, "invalid fields")
    if data["direction"] not in ("in", "out"):
        return error(400, "direction must be one of: in, out")
    if entry["direction"] == "out":
        return error(409, "entry already closed")
    entry.update(entry_time=data["entry_time"], direction=data["direction"])
    log.info("entry updated")
    return dict(entry)


@app.delete("/entries/{entry_id}")
def delete_entry(entry_id: int, request: Request):
    if own_entry(request, entry_id) is None:
        return error(404, "not found")
    del entries[entry_id]
    log.info("entry deleted")
    return Response(status_code=204)


@app.get("/me/data")
def my_data(request: Request):
    member = own_member(request)
    if member is None:
        return error(404, "not found")
    mid = member["id"]
    return {
        "member": dict(member),
        "entries": [dict(e) for e in entries.values() if e["member_id"] == mid],
        "disclosures": [dict(d) for d in disclosures[mid]],
    }
