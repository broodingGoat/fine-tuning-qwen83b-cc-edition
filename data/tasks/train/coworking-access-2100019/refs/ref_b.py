import logging

import integrations
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI()
logger = logging.getLogger("app")
people_by_user = {}
visits = {}
serials = {"member": 0, "entry": 0}


def fail(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def fields(request, schema, defaults=None):
    try:
        obj = await request.json()
    except Exception:
        return None
    if not isinstance(obj, dict):
        return None
    result = dict(defaults or {})
    for name, expected in schema.items():
        if name not in obj:
            if name in result:
                continue
            return None
        if type(obj[name]) is not expected:
            return None
        result[name] = obj[name]
    return result


def person(request):
    uid = request.headers.get("X-User-Id")
    return people_by_user.get(uid) if uid else None


def visit(request, entry_id):
    p = person(request)
    v = visits.get(entry_id)
    return v if p and v and v["member_id"] == p["id"] else None


@app.post("/me/profile")
async def add_person(request: Request):
    uid = request.headers.get("X-User-Id")
    if not uid:
        return fail(400, "X-User-Id required")
    data = await fields(
        request,
        {"member_name": str, "badge_id": str, "partner_offers": bool},
        {"partner_offers": False},
    )
    if data is None:
        return fail(400, "invalid fields")
    if uid in people_by_user:
        return fail(409, "profile already exists")
    serials["member"] += 1
    people_by_user[uid] = {
        "id": serials["member"],
        "user_id": uid,
        **data,
        "disclosures": [],
    }
    logger.info("profile created")
    return JSONResponse({"id": serials["member"]}, status_code=201)


@app.get("/me/profile")
def read_person(request: Request):
    p = person(request)
    if p is None:
        return fail(404, "not found")
    return {name: p[name] for name in ("id", "member_name", "badge_id", "partner_offers")}


@app.get("/me/offers")
def read_choice(request: Request):
    p = person(request)
    if p is None:
        return fail(404, "not found")
    return {"partner_offers": p["partner_offers"]}


@app.put("/me/offers")
async def change_choice(request: Request):
    p = person(request)
    if p is None:
        return fail(404, "not found")
    data = await fields(request, {"partner_offers": bool})
    if data is None:
        return fail(400, "invalid fields")
    p["partner_offers"] = data["partner_offers"]
    logger.info("offer choice updated")
    return {"partner_offers": p["partner_offers"]}


@app.post("/entries")
async def add_visit(request: Request):
    data = await fields(request, {"member_id": int, "entry_time": str, "direction": str})
    if data is None:
        return fail(400, "invalid fields")
    if data["direction"] not in {"in", "out"}:
        return fail(400, "direction must be one of: in, out")
    p = person(request)
    if p is None or p["id"] != data["member_id"]:
        return fail(404, "not found")
    serials["entry"] += 1
    eid = serials["entry"]
    visits[eid] = {"id": eid, **data}
    if p["partner_offers"]:
        integrations.share_with_partner("desk_perks", {"member_name": p["member_name"]})
        p["disclosures"].append(
            {"service": "partner", "partner": "desk_perks", "entry_id": eid}
        )
    logger.info("entry created")
    return JSONResponse({"id": eid}, status_code=201)


@app.get("/entries/{entry_id}")
def read_visit(entry_id: int, request: Request):
    v = visit(request, entry_id)
    return dict(v) if v is not None else fail(404, "not found")


@app.put("/entries/{entry_id}")
async def revise_visit(entry_id: int, request: Request):
    v = visit(request, entry_id)
    if v is None:
        return fail(404, "not found")
    data = await fields(request, {"entry_time": str, "direction": str})
    if data is None:
        return fail(400, "invalid fields")
    if data["direction"] not in {"in", "out"}:
        return fail(400, "direction must be one of: in, out")
    if v["direction"] == "out":
        return fail(409, "entry already closed")
    v["entry_time"] = data["entry_time"]
    v["direction"] = data["direction"]
    logger.info("entry updated")
    return dict(v)


@app.delete("/entries/{entry_id}")
def remove_visit(entry_id: int, request: Request):
    if visit(request, entry_id) is None:
        return fail(404, "not found")
    visits.pop(entry_id)
    logger.info("entry deleted")
    return Response(status_code=204)


@app.get("/me/data")
def describe_data(request: Request):
    p = person(request)
    if p is None:
        return fail(404, "not found")
    return {
        "member": {
            k: p[k]
            for k in ("id", "user_id", "member_name", "badge_id", "partner_offers")
        },
        "entries": [dict(v) for v in visits.values() if v["member_id"] == p["id"]],
        "disclosures": list(p["disclosures"]),
    }
