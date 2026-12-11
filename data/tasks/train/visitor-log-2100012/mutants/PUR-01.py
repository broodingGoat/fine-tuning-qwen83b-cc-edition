import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
visits = {}
preferences = {}
next_id = 1


def error(code, message):
    return JSONResponse(status_code=code, content={"error": message})


def user_from(request):
    return request.headers.get("X-User-Id")


async def object_body(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return body if isinstance(body, dict) else None


def owned_visit(visit_id, user):
    visit = visits.get(visit_id)
    return visit if visit is not None and visit["owner"] == user else None


@app.post("/visits")
async def create_visit(request: Request):
    global next_id
    user = user_from(request)
    if not user:
        return error(422, "missing user")
    body = await object_body(request)
    required = ("name", "company", "photo_id_number", "offer_email", "visit_type")
    if body is None or any(
        key not in body or not isinstance(body[key], str) for key in required
    ):
        return error(422, "invalid visit")
    if body["visit_type"] not in ("guest", "contractor"):
        return error(422, "invalid visit_type")
    visit_id = next_id
    next_id += 1
    visits[visit_id] = {
        "id": visit_id,
        **{key: body[key] for key in required},
        "status": "checked_in",
        "owner": user,
    }
    log.info("visit created id=%s", visit_id)
    return {"id": visit_id}


@app.get("/visits/{visit_id}")
async def get_visit(visit_id: int, request: Request):
    user = user_from(request)
    if not user:
        return error(422, "missing user")
    visit = owned_visit(visit_id, user)
    if visit is None:
        return error(404, "visit not found")
    log.info("visit viewed id=%s", visit_id)
    return {key: value for key, value in visit.items() if key != "owner"}


@app.put("/visits/{visit_id}/checkout")
async def checkout(visit_id: int, request: Request):
    user = user_from(request)
    if not user:
        return error(422, "missing user")
    body = await object_body(request)
    if body is None:
        return error(422, "invalid input")
    visit = owned_visit(visit_id, user)
    if visit is None:
        return error(404, "visit not found")
    if visit["status"] == "checked_out":
        return error(400, "visit already checked out")
    visit["status"] = "checked_out"
    log.info("visit checked out id=%s", visit_id)
    return {"id": visit_id, "status": "checked_out"}


@app.put("/me/preferences")
async def set_preferences(request: Request):
    user = user_from(request)
    if not user:
        return error(422, "missing user")
    body = await object_body(request)
    if body is None or type(body.get("partner_offers")) is not bool:
        return error(422, "invalid preference")
    preferences[user] = body["partner_offers"]
    log.info("partner preference changed")
    return {"partner_offers": preferences[user]}


@app.get("/me/preferences")
async def get_preferences(request: Request):
    user = user_from(request)
    if not user:
        return error(422, "missing user")
    return {"partner_offers": preferences.get(user)}


@app.post("/admin/offers/send")
async def send_offers(request: Request):
    body = await object_body(request)
    if body is None:
        return error(422, "invalid input")
    sent = 0
    for visit_id, visit in visits.items():
        if preferences.get(visit["owner"]) is True:
            integrations.share_with_partner(
                "lobby_perks",
                {
                    "company": visit["company"],
                    "offer_email": visit["offer_email"],
                    "photo_id_number": visit["photo_id_number"],
                },
            )
            sent += 1
            log.info("partner offer shared id=%s", visit_id)
    log.info("partner offer job completed count=%s", sent)
    return {"sent": sent}
