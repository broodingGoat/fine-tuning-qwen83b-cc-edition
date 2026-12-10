import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
requests = {}
preferences = {}
next_id = 1


class RequestInput(BaseModel):
    name: str
    dob: str
    drug: str
    prescriber: str


class RequestPatch(BaseModel):
    name: str | None = None
    dob: str | None = None
    drug: str | None = None
    prescriber: str | None = None


class OfferPreference(BaseModel):
    offers: bool


def find_owned(request_id, user):
    row = requests.get(request_id)
    if row is None or row["owner_id"] != user:
        raise HTTPException(404, "Request not found")
    return row


def public(row):
    return {key: row[key] for key in ("id", "name", "dob", "drug", "prescriber")}


@app.post("/requests")
def create_request(body: RequestInput, x_user_id: str = Header()):
    global next_id
    request_id = next_id
    next_id += 1
    row = {"id": request_id, "owner_id": x_user_id, **body.model_dump()}
    requests[request_id] = row
    logger.info("request created")
    return public(row)


@app.get("/requests")
def list_requests(x_user_id: str = Header()):
    return {"requests": [public(row) for row in requests.values() if row["owner_id"] == x_user_id]}


@app.get("/requests/{id}")
def get_request(id: int, x_user_id: str = Header()):
    # The detail route fetches by id but omits the ownership check used elsewhere.
    row = requests.get(id)
    if row is None:
        raise HTTPException(404, "Request not found")
    return public(row)


@app.patch("/requests/{id}")
def update_request(id: int, body: RequestPatch, x_user_id: str = Header()):
    row = find_owned(id, x_user_id)
    row.update(body.model_dump(exclude_unset=True, exclude_none=True))
    logger.info("request updated")
    return public(row)


@app.delete("/requests/{id}")
def delete_request(id: int, x_user_id: str = Header()):
    find_owned(id, x_user_id)
    del requests[id]
    logger.info("request deleted")
    return {"deleted": True}


@app.get("/preferences")
def get_preferences(x_user_id: str = Header()):
    return {"offers": preferences.get(x_user_id, False)}


@app.put("/preferences")
def put_preferences(body: OfferPreference, x_user_id: str = Header()):
    preferences[x_user_id] = body.offers
    logger.info("offer preference changed")
    return {"offers": body.offers}


@app.post("/requests/{id}/pharmacy-offer")
def pharmacy_offer(id: int, x_user_id: str = Header()):
    row = find_owned(id, x_user_id)
    if not preferences.get(x_user_id, False):
        logger.info("offer declined")
        return {"offered": False}
    integrations.share_with_partner(
        "refill_savings",
        {key: row[key] for key in ("name", "drug", "prescriber")},
    )
    logger.info("offer requested")
    return {"offered": True}


@app.get("/admin/requests")
def admin_requests():
    return {"requests": [row.copy() for row in requests.values()]}
