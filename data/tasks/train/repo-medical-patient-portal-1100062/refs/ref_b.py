import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


logger = logging.getLogger("app")
app = FastAPI()
app.state.accounts = {}
app.state.next_account_id = 1
app.state.next_entry_id = 1


class AccountInput(BaseModel):
    user_id: int
    email: str
    recovery_phone: str
    date_of_birth: str


class EmailInput(BaseModel):
    email: str


class SignInInput(BaseModel):
    location: str
    signed_in_at: str


@app.exception_handler(RequestValidationError)
async def validation_error(request, error):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


def fail(code, message):
    raise HTTPException(status_code=code, detail=message)


def owned(account_id, caller):
    if caller is None:
        fail(401, "Authentication required")
    row = app.state.accounts.get(account_id)
    if row is None or str(row["user_id"]) != caller:
        fail(404, "Not found")
    return row


def event_response(event):
    return dict(
        entry_id=event["entry_id"],
        location=event["location"],
        signed_in_at=event["signed_in_at"],
    )


@app.post("/admin/accounts")
def register(values: AccountInput):
    if values.email in (row["email"] for row in app.state.accounts.values()):
        fail(409, "Conflict")
    number = app.state.next_account_id
    app.state.next_account_id = number + 1
    app.state.accounts[number] = {
        "user_id": values.user_id,
        "email": values.email,
        "recovery_phone": values.recovery_phone,
        "date_of_birth": values.date_of_birth,
        "events": {},
    }
    logger.info("registered account %d", number)
    return dict(account_id=number, user_id=values.user_id, email=values.email)


@app.get("/accounts/{account_id}")
def settings(account_id: int, x_user_id: str | None = Header(None)):
    row = owned(account_id, x_user_id)
    logger.info("settings opened for account %d", account_id)
    return dict(
        account_id=account_id,
        email=row["email"],
        recovery_phone=row["recovery_phone"],
        date_of_birth=row["date_of_birth"],
    )


@app.patch("/accounts/{account_id}/email")
def change_address(account_id: int, values: EmailInput, x_user_id: str | None = Header(None)):
    row = owned(account_id, x_user_id)
    for number, other in app.state.accounts.items():
        if number != account_id and other["email"] == values.email:
            fail(409, "Conflict")
    row["email"] = values.email
    logger.info("address changed for account %d", account_id)
    return dict(account_id=account_id, email=values.email)


@app.post("/accounts/{account_id}/access")
def record_sign_in(account_id: int, values: SignInInput, x_user_id: str | None = Header(None)):
    row = owned(account_id, x_user_id)
    number = app.state.next_entry_id
    app.state.next_entry_id = number + 1
    event = dict(
        entry_id=number, location=values.location, signed_in_at=values.signed_in_at
    )
    row["events"][number] = event
    logger.info("sign-in recorded account %d entry %d", account_id, number)
    return event_response(event)


@app.get("/accounts/{account_id}/access")
def sign_in_history(account_id: int, x_user_id: str | None = Header(None)):
    row = owned(account_id, x_user_id)
    logger.info("sign-in history opened for account %d", account_id)
    return dict(
        account_id=account_id,
        access_history=[event_response(e) for e in row["events"].values()],
    )


@app.get("/accounts/{account_id}/access/{entry_id}")
def sign_in_detail(
    account_id: int, entry_id: int, x_user_id: str | None = Header(None)
):
    row = owned(account_id, x_user_id)
    event = row["events"].get(entry_id)
    if event is None:
        fail(404, "Not found")
    logger.info("sign-in detail opened for account %d entry %d", account_id, entry_id)
    return event_response(event)
