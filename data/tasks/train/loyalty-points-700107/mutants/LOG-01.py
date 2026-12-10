import itertools
import logging
import re

import integrations
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
profiles = {}
purchases = {}
deliveries = {}
numbers = itertools.count(1)


class ProfileInput(BaseModel):
    name: str
    email: str


class PurchaseInput(BaseModel):
    item_name: str
    amount_cents: int


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=400, content={"detail": "Invalid request"})


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    return JSONResponse(status_code=500, content={"detail": "Request failed"})


def identity(x_user_id: str | None):
    if not x_user_id or not x_user_id.strip():
        raise HTTPException(401, "Unauthorized")
    return x_user_id


def member(x_user_id: str | None):
    user = identity(x_user_id)
    if user not in profiles:
        raise HTTPException(404, "Not found")
    return user


@app.put("/me")
def save_profile(body: ProfileInput, x_user_id: str | None = Header(default=None)):
    user = identity(x_user_id)
    if not body.name.strip() or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", body.email):
        raise HTTPException(400, "Invalid request")
    if user not in profiles:
        profiles[user] = {"name": body.name, "email": body.email, "points": 0}
        purchases[user] = []
        deliveries[user] = []
    else:
        profiles[user]["name"] = body.name
        profiles[user]["email"] = body.email
    logger.info("profile saved for %s", body.email)
    return {"status": "saved"}


@app.get("/me")
def summary(x_user_id: str | None = Header(default=None)):
    user = member(x_user_id)
    logger.info("summary viewed")
    return {"name": profiles[user]["name"], "points": profiles[user]["points"]}


@app.post("/purchases")
def add_purchase(body: PurchaseInput, x_user_id: str | None = Header(default=None)):
    user = member(x_user_id)
    if not body.item_name.strip() or body.amount_cents <= 0:
        raise HTTPException(400, "Invalid request")
    account = profiles[user]
    try:
        integrations.send_email(
            account["email"], "Purchase receipt",
            f"{body.item_name}: {body.amount_cents} cents",
        )
    except Exception:
        raise HTTPException(503, "Service unavailable")
    purchase_id = next(numbers)
    purchase = {
        "purchase_id": purchase_id,
        "item_name": body.item_name,
        "amount_cents": body.amount_cents,
    }
    purchases[user].append(purchase)
    account["points"] += body.amount_cents // 100
    deliveries[user].append({"service": "email", "purchase_id": purchase_id})
    logger.info("purchase recorded")
    return {"purchase_id": purchase_id, "points_earned": body.amount_cents // 100}


@app.get("/purchases/{purchase_id}")
def purchase_detail(purchase_id: int, x_user_id: str | None = Header(default=None)):
    user = member(x_user_id)
    for purchase in purchases[user]:
        if purchase["purchase_id"] == purchase_id:
            logger.info("purchase viewed")
            return dict(purchase)
    raise HTTPException(404, "Not found")


@app.get("/me/data")
def my_data(x_user_id: str | None = Header(default=None)):
    user = member(x_user_id)
    logger.info("my data viewed")
    return {
        "user_id": user,
        **profiles[user],
        "purchases": [dict(p) for p in purchases[user]],
        "disclosures": [dict(d) for d in deliveries[user]],
    }
