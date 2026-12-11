import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictStr

import integrations

app = FastAPI()
log = logging.getLogger("app")
numbers = count(1)
passes = {}


class NewPass(BaseModel):
    member_name: StrictStr
    badge_id: StrictStr
    entry_time: StrictStr
    email: StrictStr
    phone: StrictStr
    entry_mode: StrictStr


class Choices(BaseModel):
    digest_email: StrictBool | None = None
    partner_offers: StrictBool | None = None


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"error": "invalid input"})


def owned(ident, user):
    record = passes.get(ident)
    if record is None or record["owner"] != user or record["_deleted"]:
        raise HTTPException(status_code=404, detail="not found")
    return record


def public(record):
    return {
        key: value for key, value in record.items()
        if key not in ("owner", "_deleted")
    }


@app.post("/passes")
def create_pass(body: NewPass, x_user_id: str = Header(...)):
    if body.entry_mode not in ("onsite", "after_hours"):
        return JSONResponse(status_code=422, content={"error": "invalid entry_mode"})
    ident = next(numbers)
    passes[ident] = {
        "id": ident, **body.model_dump(), "owner": x_user_id,
        "digest_email": False, "partner_offers": False, "closed": False,
        "_deleted": False,
    }
    log.info("created pass %s", ident)
    return {"id": ident}


@app.get("/passes/{ident}")
def get_pass(ident: int, x_user_id: str = Header(...)):
    return public(owned(ident, x_user_id))


@app.put("/passes/{ident}/choices")
def update_choices(ident: int, body: Choices, x_user_id: str = Header(...)):
    record = owned(ident, x_user_id)
    record.update(body.model_dump(exclude_unset=True))
    log.info("updated choices for pass %s", ident)
    return {key: record[key] for key in ("id", "digest_email", "partner_offers")}


@app.post("/passes/{ident}/close")
def close_pass(ident: int, x_user_id: str = Header(...)):
    record = owned(ident, x_user_id)
    if record["closed"]:
        raise HTTPException(status_code=400, detail="already closed")
    record["closed"] = True
    log.info("closed pass %s", ident)
    return {"id": ident, "closed": True}


@app.delete("/passes/{ident}")
def delete_pass(ident: int, x_user_id: str = Header(...)):
    record = owned(ident, x_user_id)
    record["_deleted"] = True
    log.info("deleted pass %s", ident)
    return {"deleted": True}


@app.get("/admin/entries")
def entries():
    # This operations view accidentally still includes soft-deleted entries.
    return {"entries": [public(record) for record in passes.values()]}


@app.post("/admin/offers/dispatch")
def dispatch():
    sent = shared = 0
    for record in passes.values():
        if record["_deleted"]:
            continue
        if record["digest_email"] is True:
            integrations.send_email(record["email"], "Coworking digest", "This month's coworking news.")
            sent += 1
        if record["partner_offers"] is True:
            integrations.share_with_partner("local_offers", {"email": record["email"]})
            shared += 1
    log.info("dispatched offers")
    return {"digest_sent": sent, "partner_shared": shared}
