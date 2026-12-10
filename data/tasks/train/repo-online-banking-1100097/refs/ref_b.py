import logging
from dataclasses import asdict, dataclass

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
people = {}
ledger = {}


class CustomerInput(BaseModel):
    customer_id: str
    account_id: str
    display_name: str
    email: str
    mobile_phone: str
    birth_date: str
    identity_document_number: str
    home_city: str
    iban: str
    balance_cents: int
    transfer_limit_cents: int
    account_note: str


class ProposedTransfer(BaseModel):
    recipient_email: str
    amount_cents: int


class NewLimit(BaseModel):
    transfer_limit_cents: int


@dataclass
class Account:
    account_id: str
    customer_id: str
    iban: str
    balance_cents: int
    transfer_limit_cents: int
    account_note: str


@app.exception_handler(RequestValidationError)
async def bad_shape(request, error):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


@app.exception_handler(Exception)
async def server_error(request, error):
    logger.error("operation failed")
    return JSONResponse({"detail": "Request failed"}, status_code=500)


def reject(status=400):
    raise HTTPException(status_code=status, detail="Unable to complete request")


def account_for(account_id, caller):
    entry = ledger.get(account_id)
    if entry is None or not caller or entry.customer_id != caller:
        reject(404)
    return entry


@app.post("/admin/reset")
def wipe():
    people.clear()
    ledger.clear()
    logger.info("reset completed")
    return {"status": "reset"}


@app.post("/admin/customers")
def register(payload: CustomerInput):
    if (
        payload.customer_id in people
        or payload.account_id in ledger
        or min(payload.balance_cents, payload.transfer_limit_cents) < 0
    ):
        reject()

    people[payload.customer_id] = {
        "display_name": payload.display_name,
        "email": payload.email,
        "mobile_phone": payload.mobile_phone,
        "birth_date": payload.birth_date,
        "identity_document_number": payload.identity_document_number,
        "home_city": payload.home_city,
    }
    ledger[payload.account_id] = Account(
        payload.account_id,
        payload.customer_id,
        payload.iban,
        payload.balance_cents,
        payload.transfer_limit_cents,
        payload.account_note,
    )
    logger.info("customer registered")
    return {"customer_id": payload.customer_id, "account_id": payload.account_id}


@app.get("/accounts/{account_id}/summary")
def show_summary(account_id: str, x_user_id: str | None = Header(None)):
    entry = account_for(account_id, x_user_id)
    profile = people[x_user_id]
    logger.info("summary opened")
    return dict(
        account_id=entry.account_id,
        display_name=profile["display_name"],
        home_city=profile["home_city"],
        balance_cents=entry.balance_cents,
        transfer_limit_cents=entry.transfer_limit_cents,
    )


@app.get("/accounts/{account_id}/details")
def show_details(account_id: str, x_user_id: str | None = Header(None)):
    entry = account_for(account_id, x_user_id)
    logger.info("details opened")
    return {
        key: value
        for key, value in asdict(entry).items()
        if key in {
            "account_id",
            "iban",
            "balance_cents",
            "transfer_limit_cents",
            "account_note",
        }
    }


@app.patch("/accounts/{account_id}/limit")
def set_limit(
    account_id: str, payload: NewLimit, x_user_id: str | None = Header(None)
):
    entry = account_for(account_id, x_user_id)
    if payload.transfer_limit_cents < 0:
        reject()
    entry.transfer_limit_cents = payload.transfer_limit_cents
    logger.info("limit updated")
    return {"account_id": entry.account_id, "transfer_limit_cents": entry.transfer_limit_cents}


@app.post("/accounts/{account_id}/transfer-check")
def assess(
    account_id: str, payload: ProposedTransfer, x_user_id: str | None = Header(None)
):
    entry = account_for(account_id, x_user_id)
    recipient_found = any(
        person["email"] == payload.recipient_email and customer_id != x_user_id
        for customer_id, person in people.items()
    )
    if not (
        recipient_found
        and 0 < payload.amount_cents <= entry.balance_cents
        and payload.amount_cents <= entry.transfer_limit_cents
    ):
        reject()
    logger.info("transfer assessed")
    return {
        "allowed": True,
        "remaining_limit_cents": entry.transfer_limit_cents - payload.amount_cents,
    }
