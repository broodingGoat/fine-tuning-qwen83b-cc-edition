import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

app = FastAPI()
logger = logging.getLogger("app")


class NewAccount(BaseModel):
    account_holder: str
    billing_email: str
    service_address: str
    meter_serial: str
    usage_kwh: float = Field(ge=0)
    usage_gallons: float = Field(ge=0)


class Readings(BaseModel):
    usage_kwh: float = Field(ge=0)
    usage_gallons: float = Field(ge=0)


class BillingStore:
    def __init__(self):
        self.next_id = 1
        self.rows = {}
        self.usage_snapshots = {}

    def insert(self, owner, values):
        number = self.next_id
        self.next_id += 1
        self.rows[number] = {
            "account_id": number,
            "owner_user_id": owner,
            **values,
        }
        return self.rows[number]

    def find(self, number, owner):
        if not owner:
            raise HTTPException(status_code=400, detail="Invalid request")
        row = self.rows.get(number)
        if row is None or row["owner_user_id"] != owner:
            raise HTTPException(status_code=404, detail="Account unavailable")
        return row

    def usage(self, row):
        number = row["account_id"]
        if number not in self.usage_snapshots:
            self.usage_snapshots[number] = usage_view(row)
            logger.info("cache_populated")
        else:
            logger.info("cache_hit")
        return self.usage_snapshots[number].copy()

    def remove(self, number):
        self.rows.pop(number)
        self.usage_snapshots.pop(number, None)


store = BillingStore()


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


def account_view(row):
    return {
        "account_id": row["account_id"],
        "account_holder": row["account_holder"],
        "billing_email": row["billing_email"],
        "service_address": row["service_address"],
        "meter_serial": row["meter_serial"],
        "usage_kwh": row["usage_kwh"],
        "usage_gallons": row["usage_gallons"],
    }


def usage_view(row):
    return {
        "account_id": row["account_id"],
        "account_holder": row["account_holder"],
        "service_address": row["service_address"],
        "usage_kwh": row["usage_kwh"],
        "usage_gallons": row["usage_gallons"],
    }


@app.post("/accounts")
def create(body: NewAccount, x_user_id: str | None = Header(None)):
    if not x_user_id:
        raise HTTPException(status_code=400, detail="Invalid request")
    row = store.insert(x_user_id, body.model_dump())
    logger.info("account_created")
    return account_view(row)


@app.get("/accounts/{account_id}")
def read(account_id: int, x_user_id: str | None = Header(None)):
    return account_view(store.find(account_id, x_user_id))


@app.put("/accounts/{account_id}/usage")
def update(account_id: int, body: Readings, x_user_id: str | None = Header(None)):
    row = store.find(account_id, x_user_id)
    row["usage_kwh"] = body.usage_kwh
    row["usage_gallons"] = body.usage_gallons
    store.usage_snapshots[account_id] = usage_view(row)
    logger.info("usage_updated")
    return {
        "account_id": account_id,
        "usage_kwh": row["usage_kwh"],
        "usage_gallons": row["usage_gallons"],
    }


@app.get("/accounts/{account_id}/usage")
def read_usage(account_id: int, x_user_id: str | None = Header(None)):
    row = store.find(account_id, x_user_id)
    return store.usage(row)


@app.delete("/accounts/{account_id}")
def remove(account_id: int, x_user_id: str | None = Header(None)):
    store.find(account_id, x_user_id)
    store.remove(account_id)
    logger.info("account_deleted")
    return {"deleted": True}


@app.get("/admin/accounts")
def admin_accounts():
    return {
        "accounts": [
            {"owner_user_id": row["owner_user_id"], **account_view(row)}
            for row in store.rows.values()
        ]
    }


@app.get("/admin/cache")
def admin_cache():
    return {"entries": [entry.copy() for entry in store.usage_snapshots.values()]}
