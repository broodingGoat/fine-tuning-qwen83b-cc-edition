import logging
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from integrations import share_with_partner

app = FastAPI()
logger = logging.getLogger("app")

inventory = []
settings = {}
ledger = []


class Transaction(BaseModel):
    merchant: str
    amount: float
    posted_at: str


class DisputeInput(BaseModel):
    user_id: str
    cardholder_name: str
    card_number: str
    contact_email: str
    transactions: list[Transaction] = Field(default_factory=list)


class PartnerSetting(BaseModel):
    enabled: bool


def caller(value):
    if value is None or not value.strip():
        raise HTTPException(401, "Identity required")
    return value


def visible(dispute):
    return {
        "dispute_id": dispute["dispute_id"],
        "cardholder_name": dispute["cardholder_name"],
        "card_number": dispute["card_number"],
        "contact_email": dispute["contact_email"],
        "transactions": dispute["transactions"],
    }


def batch(owner):
    return [visible(record) for record in inventory if record["user_id"] == owner]


@app.post("/admin/disputes")
def create(body: DisputeInput):
    identifier = uuid4().hex
    inventory.append({"dispute_id": identifier, **body.model_dump()})
    logger.info("dispute created")
    return {"dispute_id": identifier}


@app.get("/admin/disputes/export")
def all_disputes():
    logger.info("inventory export prepared")
    return {"disputes": [dict(record) for record in inventory]}


@app.get("/disputes/export")
def user_disputes(x_user_id: str | None = Header(default=None)):
    result = batch(caller(x_user_id))
    logger.info("user export prepared")
    return {"disputes": result}


@app.delete("/disputes/{dispute_id}")
def remove(dispute_id: str, x_user_id: str | None = Header(default=None)):
    owner = caller(x_user_id)
    for index, record in enumerate(inventory):
        if record["dispute_id"] == dispute_id and record["user_id"] == owner:
            inventory.pop(index)
            logger.info("dispute deleted")
            return {"deleted": True}
    raise HTTPException(404, "Dispute not found")


@app.get("/preferences/partner")
def read_setting(x_user_id: str | None = Header(default=None)):
    return {"enabled": settings.get(caller(x_user_id), False)}


@app.put("/preferences/partner")
def change_setting(body: PartnerSetting, x_user_id: str | None = Header(default=None)):
    settings[caller(x_user_id)] = body.enabled
    logger.info("partner preference changed")
    return {"enabled": body.enabled}


@app.post("/disputes/export/partner")
def submit(x_user_id: str | None = Header(default=None)):
    owner = caller(x_user_id)
    if not settings.get(owner, False):
        return {"exported": 0}
    records = batch(owner)
    if not records:
        return {"exported": 0}
    share_with_partner("review-desk", {"user_id": owner, "disputes": records})
    ledger.append(
        {
            "user_id": owner,
            "service": "partner",
            "partner": "review-desk",
            "count": len(records),
        }
    )
    logger.info("partner batch submitted")
    return {"exported": len(records)}


@app.get("/my-data")
def report(x_user_id: str | None = Header(default=None)):
    owner = caller(x_user_id)
    return {
        "user_id": owner,
        "disputes": batch(owner),
        "partner_export_enabled": settings.get(owner, False),
        "deliveries": [
            {key: value for key, value in entry.items() if key != "user_id"}
            for entry in ledger
            if entry["user_id"] == owner
        ],
    }
