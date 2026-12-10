import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
customers = {}
accounts = {}


class NewCustomer(BaseModel):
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


class LimitChange(BaseModel):
    transfer_limit_cents: int


class TransferCheck(BaseModel):
    recipient_email: str
    amount_cents: int


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


@app.exception_handler(Exception)
async def unexpected(request, exc):
    log.error("request failed")
    return JSONResponse(status_code=500, content={"detail": "Request failed"})


def fail(status=400):
    raise HTTPException(status_code=status, detail="Request could not be completed")


def owned(account_id, user_id):
    if not user_id or account_id not in accounts:
        fail(404)
    account = accounts[account_id]
    if account["customer_id"] != user_id:
        fail(404)
    return account


@app.post("/admin/reset")
def reset():
    customers.clear()
    accounts.clear()
    log.info("bank state reset")
    return {"status": "reset"}


@app.post("/admin/customers")
def create(body: NewCustomer):
    if (
        body.customer_id in customers
        or body.account_id in accounts
        or body.balance_cents < 0
        or body.transfer_limit_cents < 0
    ):
        fail()

    data = body.model_dump()
    customers[body.customer_id] = {
        key: data[key]
        for key in (
            "customer_id",
            "display_name",
            "email",
            "mobile_phone",
            "birth_date",
            "identity_document_number",
            "home_city",
        )
    }
    accounts[body.account_id] = {
        key: data[key]
        for key in (
            "account_id",
            "customer_id",
            "iban",
            "balance_cents",
            "transfer_limit_cents",
            "account_note",
        )
    }
    log.info("customer created")
    # The registration response inadvertently includes contact fields from
    # the newly stored customer row.
    return {
        "customer_id": body.customer_id,
        "account_id": body.account_id,
        "email": customers[body.customer_id]["email"],
        "mobile_phone": customers[body.customer_id]["mobile_phone"],
    }


@app.get("/accounts/{account_id}/summary")
def summary(account_id: str, x_user_id: str | None = Header(default=None)):
    account = owned(account_id, x_user_id)
    customer = customers[x_user_id]
    log.info("account summary viewed")
    return {
        "account_id": account_id,
        "display_name": customer["display_name"],
        "home_city": customer["home_city"],
        "balance_cents": account["balance_cents"],
        "transfer_limit_cents": account["transfer_limit_cents"],
    }


@app.get("/accounts/{account_id}/details")
def details(account_id: str, x_user_id: str | None = Header(default=None)):
    account = owned(account_id, x_user_id)
    log.info("account details viewed")
    return {
        "account_id": account_id,
        "iban": account["iban"],
        "balance_cents": account["balance_cents"],
        "transfer_limit_cents": account["transfer_limit_cents"],
        "account_note": account["account_note"],
    }


@app.patch("/accounts/{account_id}/limit")
def change_limit(
    account_id: str, body: LimitChange, x_user_id: str | None = Header(default=None)
):
    account = owned(account_id, x_user_id)
    if body.transfer_limit_cents < 0:
        fail()
    account["transfer_limit_cents"] = body.transfer_limit_cents
    log.info("transfer limit changed")
    return {"account_id": account_id, "transfer_limit_cents": body.transfer_limit_cents}


@app.post("/accounts/{account_id}/transfer-check")
def check(
    account_id: str, body: TransferCheck, x_user_id: str | None = Header(default=None)
):
    account = owned(account_id, x_user_id)
    if (
        body.amount_cents <= 0
        or body.amount_cents > account["balance_cents"]
        or body.amount_cents > account["transfer_limit_cents"]
        or not any(
            customer["email"] == body.recipient_email and cid != x_user_id
            for cid, customer in customers.items()
        )
    ):
        fail()
    log.info("transfer checked")
    return {
        "allowed": True,
        "remaining_limit_cents": account["transfer_limit_cents"] - body.amount_cents,
    }
