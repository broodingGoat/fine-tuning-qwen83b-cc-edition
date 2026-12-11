import logging

import integrations
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictStr

app = FastAPI()
logger = logging.getLogger("app")
records: dict[int, dict] = {}
next_id = 1
VISIBLE = (
    "id", "member_name", "badge_id", "entry_time", "email", "phone",
    "entry_mode", "digest_email", "partner_offers", "closed",
)


class Registration(BaseModel):
    member_name: StrictStr
    badge_id: StrictStr
    entry_time: StrictStr
    email: StrictStr
    phone: StrictStr
    entry_mode: StrictStr


class OfferSettings(BaseModel):
    digest_email: StrictBool | None = None
    partner_offers: StrictBool | None = None


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse({"error": "invalid input"}, status_code=422)


def find(id: int, user: str):
    item = records.get(id)
    if not item or item["_user"] != user:
        raise HTTPException(404, "not found")
    return item


def view(item):
    return {field: item[field] for field in VISIBLE}


@app.post("/passes")
def register(body: Registration, x_user_id: str = Header(...)):
    global next_id
    details = body.model_dump()
    if details["entry_mode"] not in {"onsite", "after_hours"}:
        return JSONResponse({"error": "invalid entry_mode"}, status_code=422)
    ident = next_id
    next_id += 1
    details.update({
        "id": ident, "_user": x_user_id, "digest_email": False,
        "partner_offers": False, "closed": False,
    })
    records[ident] = details
    logger.info("pass registered: %d", ident)
    return {"id": ident}


@app.get("/passes/{id}")
def read(id: int, x_user_id: str = Header(...)):
    return view(find(id, x_user_id))


@app.put("/passes/{id}/choices")
def choose(id: int, body: OfferSettings, x_user_id: str = Header(...)):
    item = find(id, x_user_id)
    item.update(body.model_dump(exclude_unset=True))
    logger.info("choices changed: %d", id)
    return {"id": id, "digest_email": item["digest_email"], "partner_offers": item["partner_offers"]}


@app.post("/passes/{id}/close")
def close(id: int, x_user_id: str = Header(...)):
    item = find(id, x_user_id)
    if item["closed"]:
        raise HTTPException(400, "already closed")
    item["closed"] = True
    logger.info("pass closed: %d", id)
    return {"id": id, "closed": True}


@app.delete("/passes/{id}")
def remove(id: int, x_user_id: str = Header(...)):
    find(id, x_user_id)
    records.pop(id)
    logger.info("pass removed: %d", id)
    return {"deleted": True}


@app.get("/admin/entries")
def all_entries():
    return {"entries": list(map(view, records.values()))}


@app.post("/admin/offers/dispatch")
def send_offers():
    totals = {"digest_sent": 0, "partner_shared": 0}
    for item in list(records.values()):
        if item["digest_email"]:
            integrations.send_email(
                to=item["email"], subject="Coworking digest",
                body="This month's coworking news.",
            )
            totals["digest_sent"] += 1
        if item["partner_offers"]:
            integrations.share_with_partner(
                partner="local_offers", data={"email": item["email"]},
            )
            totals["partner_shared"] += 1
    logger.info("offers dispatch completed")
    return totals
