import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
logger = logging.getLogger("app")
people = {}
entries = []
sequence = 0

PUBLIC_FIELDS = ("visit_id", "name", "company", "entry_type", "status")
DATA_FIELDS = (
    "visit_id", "name", "company", "photo_id_number",
    "offer_email", "entry_type", "status",
)


def failure(status, message):
    return JSONResponse({"error": message}, status_code=status)


async def json_map(request):
    try:
        result = await request.json()
        if isinstance(result, dict):
            return result
    except (ValueError, UnicodeDecodeError):
        pass
    return {}


def person(user_id):
    return people.setdefault(user_id, {"choice": None, "services": set()})


def valid_user(user_id):
    return isinstance(user_id, str) and bool(user_id.strip())


def lookup(number):
    for entry in entries:
        if entry["visit_id"] == number:
            return entry
    return None


def select(entry, keys):
    return {key: entry[key] for key in keys}


@app.post("/visits")
async def check_in(request: Request, x_user_id: str = Header(default=None)):
    global sequence
    if not valid_user(x_user_id):
        return failure(400, "X-User-Id is required")
    incoming = await json_map(request)
    required = ("name", "company", "photo_id_number", "offer_email", "entry_type")
    if any(type(incoming.get(key)) is not str for key in required):
        return failure(400, "Invalid visit fields")
    if incoming["entry_type"] not in {"guest", "contractor"}:
        return failure(400, "entry_type must be one of: guest, contractor")
    sequence += 1
    entry = select(incoming, required)
    entry.update(visit_id=sequence, status="checked_in", user_id=x_user_id)
    entries.append(entry)
    person(x_user_id)["services"].add("analytics")
    integrations.track("visit_checked_in", {"visit_id": sequence})
    logger.info("check-in recorded visit_id=%s", sequence)
    return {"visit_id": sequence}


@app.get("/visits/{visit_id}")
def show_visit(visit_id: int, x_user_id: str = Header(default=None)):
    if not valid_user(x_user_id):
        return failure(400, "X-User-Id is required")
    entry = lookup(visit_id)
    if entry is None or entry["user_id"] != x_user_id:
        return failure(404, "Visit not found")
    logger.info("visit displayed id=%s", visit_id)
    return select(entry, PUBLIC_FIELDS)


@app.post("/visits/{visit_id}/checkout")
def close_visit(visit_id: int, x_user_id: str = Header(default=None)):
    if not valid_user(x_user_id):
        return failure(400, "X-User-Id is required")
    entry = lookup(visit_id)
    if entry is None or entry["user_id"] != x_user_id:
        return failure(404, "Visit not found")
    if entry["status"] != "checked_in":
        return failure(409, "Visit already checked out")
    entry["status"] = "checked_out"
    logger.info("check-out recorded id=%s", visit_id)
    return {"visit_id": visit_id, "status": entry["status"]}


@app.put("/me/offers")
async def change_choice(request: Request, x_user_id: str = Header(default=None)):
    if not valid_user(x_user_id):
        return failure(400, "X-User-Id is required")
    incoming = await json_map(request)
    if type(incoming.get("partner_offers")) is not bool:
        return failure(400, "Invalid offer preference")
    person(x_user_id)["choice"] = incoming["partner_offers"]
    logger.info("offer choice changed")
    return {"partner_offers": incoming["partner_offers"]}


@app.get("/me/data")
def account_data(x_user_id: str = Header(default=None)):
    if not valid_user(x_user_id):
        return failure(400, "X-User-Id is required")
    account = person(x_user_id)
    logger.info("visitor data displayed")
    return {
        "partner_offers": account["choice"],
        "visits": [
            select(entry, DATA_FIELDS)
            for entry in entries if entry["user_id"] == x_user_id
        ],
        "destinations": sorted(account["services"]),
    }


@app.post("/admin/offers/send")
async def run_offer(request: Request):
    incoming = await json_map(request)
    if type(incoming.get("visit_id")) is not int:
        return failure(400, "Invalid visit ID")
    entry = lookup(incoming["visit_id"])
    if entry is None:
        return failure(404, "Visit not found")
    if entry["status"] != "checked_in":
        return failure(409, "Visit already checked out")
    account = person(entry["user_id"])
    sent = account["choice"] is True
    if sent:
        integrations.send_email(
            entry["offer_email"],
            "Office partner offer",
            "An office partner has an offer for you.",
        )
        account["services"].add("email")
        integrations.share_with_partner(
            "LobbyOffers",
            {"company": entry["company"], "offer_email": entry["offer_email"]},
        )
        account["services"].add("partner")
    logger.info("offer run visit_id=%s sent=%s", entry["visit_id"], sent)
    return {"sent": sent}
