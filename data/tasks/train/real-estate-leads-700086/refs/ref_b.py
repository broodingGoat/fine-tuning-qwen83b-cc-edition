import itertools
import logging

import integrations
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
sequence = itertools.count(1)
records = []


class NewBuyer(BaseModel):
    name: str
    budget: int
    phone: str


class LinkRequest(BaseModel):
    pass


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


def find_profile(profile_id):
    return next((row for row in records if row["profile"]["id"] == profile_id), None)


def history_entry(row, service, event):
    row["history"].append(
        {"profile_id": row["profile"]["id"], "service": service, "event": event}
    )


@app.post("/profiles")
def add_buyer(body: NewBuyer, user_id: str = Header(..., alias="X-User-Id")):
    identity = next(sequence)
    profile = {
        "id": identity,
        "owner_id": user_id,
        "name": body.name,
        "budget": body.budget,
        "phone": body.phone,
    }
    records.append({"profile": profile, "history": []})
    logger.info("buyer_profile_created profile_id=%d", identity)
    return {"id": identity, "name": body.name, "budget": body.budget}


@app.get("/profiles/{profile_id}")
def show_buyer(profile_id: int):
    row = find_profile(profile_id)
    if row is None:
        raise HTTPException(404, "Not found")
    profile = row["profile"]
    integrations.track("profile_view", {"profile_id": profile_id})
    history_entry(row, "analytics", "profile_view")
    logger.info("buyer_profile_viewed profile_id=%d", profile_id)
    return {
        "id": profile_id,
        "name": profile["name"],
        "budget": profile["budget"],
    }


@app.post("/me/profiles/{profile_id}/text-link")
def send_link(
    profile_id: int,
    body: LinkRequest,
    user_id: str = Header(..., alias="X-User-Id"),
):
    row = find_profile(profile_id)
    if row is None or row["profile"]["owner_id"] != user_id:
        raise HTTPException(404, "Not found")
    integrations.send_sms(
        row["profile"]["phone"], f"Your buyer profile: /profiles/{profile_id}"
    )
    history_entry(row, "sms", "link_text")
    logger.info("buyer_profile_link_sent profile_id=%d", profile_id)
    return {"status": "sent"}


@app.get("/me/data")
def buyer_data(user_id: str = Header(..., alias="X-User-Id")):
    owned = [row for row in records if row["profile"]["owner_id"] == user_id]
    logger.info("buyer_data_opened")
    return {
        "profiles": [row["profile"].copy() for row in owned],
        "service_history": [
            entry.copy() for row in owned for entry in row["history"]
        ],
    }
