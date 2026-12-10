import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

app = FastAPI()
log = logging.getLogger("app")
ids = count(1)
accounts = {}
cache = {}


class AccountInput(BaseModel):
    account_holder: str
    billing_email: str
    service_address: str
    meter_serial: str
    usage_kwh: float = Field(ge=0)
    usage_gallons: float = Field(ge=0)


class UsageInput(BaseModel):
    usage_kwh: float = Field(ge=0)
    usage_gallons: float = Field(ge=0)


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


def require_user(user):
    if not user:
        raise HTTPException(status_code=400, detail="Invalid request")
    return user


def owned(account_id, user):
    row = accounts.get(account_id)
    if row is None or row["owner_user_id"] != require_user(user):
        raise HTTPException(status_code=404, detail="Account unavailable")
    return row


def public(row):
    return {key: row[key] for key in (
        "account_id", "account_holder", "billing_email", "service_address",
        "meter_serial", "usage_kwh", "usage_gallons",
    )}


def snapshot(row):
    return {key: row[key] for key in (
        "account_id", "account_holder", "service_address",
        "usage_kwh", "usage_gallons",
    )}


@app.post("/accounts")
def create_account(body: AccountInput, x_user_id: str | None = Header(default=None)):
    owner = require_user(x_user_id)
    account_id = next(ids)
    row = {"account_id": account_id, "owner_user_id": owner, **body.model_dump()}
    accounts[account_id] = row
    log.info("account_created")
    return public(row)


@app.get("/accounts/{account_id}")
def get_account(account_id: int, x_user_id: str | None = Header(default=None)):
    return public(owned(account_id, x_user_id))


@app.put("/accounts/{account_id}/usage")
def set_usage(
    account_id: int, body: UsageInput, x_user_id: str | None = Header(default=None)
):
    row = owned(account_id, x_user_id)
    row.update(body.model_dump())
    cache[account_id] = snapshot(row)
    log.info("usage_updated")
    return {key: row[key] for key in ("account_id", "usage_kwh", "usage_gallons")}


@app.get("/accounts/{account_id}/usage")
def get_usage(account_id: int, x_user_id: str | None = Header(default=None)):
    row = owned(account_id, x_user_id)
    if account_id not in cache:
        cache[account_id] = snapshot(row)
        log.info("cache_populated")
    else:
        log.info("cache_hit")
    return dict(cache[account_id])


@app.delete("/accounts/{account_id}")
def delete_account(account_id: int, x_user_id: str | None = Header(default=None)):
    owned(account_id, x_user_id)
    del accounts[account_id]
    # The account is removed, but its previously cached snapshot is retained.
    log.info("account_deleted")
    return {"deleted": True}


@app.get("/admin/accounts")
def list_accounts():
    return {"accounts": [dict(row) for row in accounts.values()]}


@app.get("/admin/cache")
def list_cache():
    return {"entries": [dict(row) for row in cache.values()]}
