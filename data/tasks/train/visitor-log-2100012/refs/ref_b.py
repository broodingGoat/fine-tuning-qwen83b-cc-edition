import itertools
import logging

import integrations
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")

_ids = itertools.count(1)
_rows = {}
_choices = {}
VISIT_FIELDS = ("name", "company", "photo_id_number", "offer_email", "visit_type")


def failure(status, text):
    return JSONResponse({"error": text}, status_code=status)


async def payload(request):
    try:
        value = await request.json()
        if isinstance(value, dict):
            return value
    except (ValueError, UnicodeDecodeError):
        pass
    return None


def caller(request):
    return request.headers.get("x-user-id")


def find(visit_id, person):
    row = _rows.get(visit_id)
    if row is None or row[0] != person:
        return None
    return row[1]


@app.post("/visits")
async def register(request: Request):
    person = caller(request)
    if not person:
        return failure(422, "missing user")
    fields = await payload(request)
    if fields is None or any(
        not isinstance(fields.get(field), str) for field in VISIT_FIELDS
    ):
        return failure(422, "invalid visit")
    if fields["visit_type"] not in {"guest", "contractor"}:
        return failure(422, "invalid visit_type")
    number = next(_ids)
    record = {field: fields[field] for field in VISIT_FIELDS}
    record.update(id=number, status="checked_in")
    _rows[number] = (person, record)
    logger.info("registered visit %d", number)
    return {"id": number}


@app.get("/visits/{visit_id}")
async def show(visit_id: int, request: Request):
    person = caller(request)
    if not person:
        return failure(422, "missing user")
    record = find(visit_id, person)
    if record is None:
        return failure(404, "visit not found")
    logger.info("displayed visit %d", visit_id)
    return dict(record)


@app.put("/visits/{visit_id}/checkout")
async def leave(visit_id: int, request: Request):
    person = caller(request)
    if not person:
        return failure(422, "missing user")
    if await payload(request) is None:
        return failure(422, "invalid input")
    record = find(visit_id, person)
    if record is None:
        return failure(404, "visit not found")
    if record["status"] != "checked_in":
        return failure(400, "visit already checked out")
    record["status"] = "checked_out"
    logger.info("checked out visit %d", visit_id)
    return {"id": visit_id, "status": record["status"]}


@app.put("/me/preferences")
async def choose(request: Request):
    person = caller(request)
    if not person:
        return failure(422, "missing user")
    fields = await payload(request)
    if fields is None or type(fields.get("partner_offers")) is not bool:
        return failure(422, "invalid preference")
    _choices[person] = fields["partner_offers"]
    logger.info("updated partner-offer choice")
    return {"partner_offers": _choices[person]}


@app.get("/me/preferences")
async def choice(request: Request):
    person = caller(request)
    if not person:
        return failure(422, "missing user")
    return {"partner_offers": _choices.get(person)}


@app.post("/admin/offers/send")
async def distribute(request: Request):
    if await payload(request) is None:
        return failure(422, "invalid input")
    total = 0
    for number, (person, record) in tuple(_rows.items()):
        if _choices.get(person) is not True:
            continue
        offer = {
            "company": record["company"],
            "offer_email": record["offer_email"],
        }
        integrations.share_with_partner("lobby_perks", offer)
        total += 1
        logger.info("dispatched partner offer for visit %d", number)
    logger.info("offer run completed count=%d", total)
    return {"sent": total}
