import logging
import re

import integrations
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
members = {}
purchase_index = {}
next_purchase_id = 1


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse({"detail": "Invalid request"}, status_code=400)


@app.exception_handler(Exception)
async def server_error(request, exc):
    return JSONResponse({"detail": "Request failed"}, status_code=500)


def caller(header):
    if not isinstance(header, str) or not header.strip():
        raise HTTPException(status_code=401, detail="Unauthorized")
    return header


def account(header):
    key = caller(header)
    found = members.get(key)
    if found is None:
        raise HTTPException(status_code=404, detail="Not found")
    return key, found


async def json_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(400, "Invalid request")
    if not isinstance(value, dict):
        raise HTTPException(400, "Invalid request")
    return value


def text_field(data, key):
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise HTTPException(400, "Invalid request")
    return value


@app.put("/me")
async def put_me(request: Request, x_user_id: str | None = Header(default=None)):
    key = caller(x_user_id)
    values = await json_object(request)
    name = text_field(values, "name")
    email = text_field(values, "email")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise HTTPException(400, "Invalid request")
    if key not in members:
        members[key] = {"name": name, "email": email, "points": 0,
                        "history": [], "sent": []}
    else:
        members[key].update(name=name, email=email)
    log.info("profile saved")
    return {"status": "saved"}


@app.get("/me")
def get_me(x_user_id: str | None = Header(default=None)):
    _, row = account(x_user_id)
    log.info("summary viewed")
    return {"name": row["name"], "points": row["points"]}


@app.post("/purchases")
async def post_purchase(request: Request, x_user_id: str | None = Header(default=None)):
    global next_purchase_id
    key, row = account(x_user_id)
    values = await json_object(request)
    item = text_field(values, "item_name")
    amount = values.get("amount_cents")
    if type(amount) is not int or amount <= 0:
        raise HTTPException(400, "Invalid request")
    try:
        integrations.send_email(row["email"], "Purchase receipt",
                                f"{item}: {amount} cents")
    except Exception:
        raise HTTPException(503, "Service unavailable")
    purchase_id = next_purchase_id
    next_purchase_id += 1
    entry = {"purchase_id": purchase_id, "item_name": item, "amount_cents": amount}
    row["history"].append(entry)
    purchase_index[purchase_id] = key
    row["points"] += amount // 100
    row["sent"].append({"service": "email", "purchase_id": purchase_id})
    log.info("purchase recorded")
    return {"purchase_id": purchase_id, "points_earned": amount // 100}


@app.get("/purchases/{purchase_id}")
def get_purchase(purchase_id: int, x_user_id: str | None = Header(default=None)):
    key, row = account(x_user_id)
    if purchase_index.get(purchase_id) != key:
        raise HTTPException(404, "Not found")
    log.info("purchase viewed")
    return next(dict(entry) for entry in row["history"]
                if entry["purchase_id"] == purchase_id)


@app.get("/me/data")
def get_data(x_user_id: str | None = Header(default=None)):
    key, row = account(x_user_id)
    log.info("my data viewed")
    return {
        "user_id": key,
        "name": row["name"],
        "email": row["email"],
        "points": row["points"],
        "purchases": [dict(entry) for entry in row["history"]],
        "disclosures": [dict(entry) for entry in row["sent"]],
    }
