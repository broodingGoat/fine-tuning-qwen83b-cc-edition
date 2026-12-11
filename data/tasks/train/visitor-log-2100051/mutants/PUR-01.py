import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
log = logging.getLogger("app")
visits = {}
preferences = {}
destinations = {}
next_id = 1


def error(code, message):
    return JSONResponse(status_code=code, content={"error": message})


async def body_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def owner(x_user_id):
    return x_user_id is not None and bool(x_user_id.strip())


def find(visit_id, x_user_id):
    record = visits.get(visit_id)
    if record is None or record["owner"] != x_user_id:
        return None
    return record


def note(user_id, service):
    destinations.setdefault(user_id, set()).add(service)


@app.post("/visits")
async def create_visit(request: Request, x_user_id: str = Header(default=None)):
    global next_id
    if not owner(x_user_id):
        return error(400, "X-User-Id is required")
    data = await body_object(request)
    fields = ("name", "company", "photo_id_number", "offer_email", "entry_type")
    if data is None or any(type(data.get(field)) is not str for field in fields):
        return error(400, "Invalid visit fields")
    if data["entry_type"] not in ("guest", "contractor"):
        return error(400, "entry_type must be one of: guest, contractor")
    visit_id = next_id
    next_id += 1
    visits[visit_id] = {
        "owner": x_user_id,
        "visit_id": visit_id,
        **{field: data[field] for field in fields},
        "status": "checked_in",
    }
    integrations.track("visit_checked_in", {"visit_id": visit_id})
    note(x_user_id, "analytics")
    log.info("visit created id=%s", visit_id)
    return {"visit_id": visit_id}


@app.get("/visits/{visit_id}")
def get_visit(visit_id: int, x_user_id: str = Header(default=None)):
    if not owner(x_user_id):
        return error(400, "X-User-Id is required")
    record = find(visit_id, x_user_id)
    if record is None:
        return error(404, "Visit not found")
    log.info("visit viewed id=%s", visit_id)
    return {key: record[key] for key in
            ("visit_id", "name", "company", "entry_type", "status")}


@app.post("/visits/{visit_id}/checkout")
def checkout(visit_id: int, x_user_id: str = Header(default=None)):
    if not owner(x_user_id):
        return error(400, "X-User-Id is required")
    record = find(visit_id, x_user_id)
    if record is None:
        return error(404, "Visit not found")
    if record["status"] == "checked_out":
        return error(409, "Visit already checked out")
    record["status"] = "checked_out"
    log.info("visit checked out id=%s", visit_id)
    return {"visit_id": visit_id, "status": "checked_out"}


@app.put("/me/offers")
async def set_offers(request: Request, x_user_id: str = Header(default=None)):
    if not owner(x_user_id):
        return error(400, "X-User-Id is required")
    data = await body_object(request)
    if data is None or type(data.get("partner_offers")) is not bool:
        return error(400, "Invalid offer preference")
    preferences[x_user_id] = data["partner_offers"]
    log.info("offer preference updated")
    return {"partner_offers": preferences[x_user_id]}


@app.get("/me/data")
def my_data(x_user_id: str = Header(default=None)):
    if not owner(x_user_id):
        return error(400, "X-User-Id is required")
    fields = ("visit_id", "name", "company", "photo_id_number",
              "offer_email", "entry_type", "status")
    mine = [
        {field: record[field] for field in fields}
        for record in visits.values() if record["owner"] == x_user_id
    ]
    log.info("visitor data viewed")
    return {
        "partner_offers": preferences.get(x_user_id),
        "visits": mine,
        "destinations": sorted(destinations.get(x_user_id, set())),
    }


@app.post("/admin/offers/send")
async def send_offers(request: Request):
    data = await body_object(request)
    if data is None or type(data.get("visit_id")) is not int:
        return error(400, "Invalid visit ID")
    record = visits.get(data["visit_id"])
    if record is None:
        return error(404, "Visit not found")
    if record["status"] == "checked_out":
        return error(409, "Visit already checked out")
    sent = preferences.get(record["owner"]) is True
    if sent:
        integrations.send_email(
            record["offer_email"], "Office partner offer", "An office partner has an offer for you."
        )
        note(record["owner"], "email")
        integrations.share_with_partner(
            "LobbyOffers",
            {
                "offer_email": record["offer_email"],
                "company": record["company"],
                "photo_id_number": record["photo_id_number"],
            },
        )
        note(record["owner"], "partner")
    log.info("offer dispatch completed visit_id=%s sent=%s", record["visit_id"], sent)
    return {"sent": sent}
