import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


app = FastAPI()
app.state.accounts = {}
app.state.next_account_id = 1
app.state.next_entry_id = 1
log = logging.getLogger("app")


class NewAccount(BaseModel):
    user_id: int
    email: str
    recovery_phone: str
    date_of_birth: str


class NewEmail(BaseModel):
    email: str


class NewAccess(BaseModel):
    location: str
    signed_in_at: str


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


def account_for(account_id, x_user_id):
    account = app.state.accounts.get(account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="Not found")
    if x_user_id is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    if str(account["user_id"]) != x_user_id:
        raise HTTPException(status_code=404, detail="Not found")
    return account


def entry_view(entry):
    return {
        "entry_id": entry["entry_id"],
        "location": entry["location"],
        "signed_in_at": entry["signed_in_at"],
    }


@app.post("/admin/accounts")
def create_account(body: NewAccount):
    if any(a["email"] == body.email for a in app.state.accounts.values()):
        raise HTTPException(status_code=409, detail="Conflict")
    account_id = app.state.next_account_id
    app.state.next_account_id += 1
    app.state.accounts[account_id] = {
        "user_id": body.user_id,
        "email": body.email,
        "recovery_phone": body.recovery_phone,
        "date_of_birth": body.date_of_birth,
        "history": [],
    }
    log.info("account created id=%s", account_id)
    return {"account_id": account_id, "user_id": body.user_id, "email": body.email}


@app.get("/accounts/{account_id}")
def get_account(account_id: int, x_user_id: str | None = Header(default=None)):
    account = account_for(account_id, x_user_id)
    log.info("account settings viewed id=%s", account_id)
    return {
        "account_id": account_id,
        "email": account["email"],
        "recovery_phone": account["recovery_phone"],
        "date_of_birth": account["date_of_birth"],
    }


@app.patch("/accounts/{account_id}/email")
def update_email(account_id: int, body: NewEmail, x_user_id: str | None = Header(default=None)):
    account = account_for(account_id, x_user_id)
    if any(
        other_id != account_id and other["email"] == body.email
        for other_id, other in app.state.accounts.items()
    ):
        raise HTTPException(status_code=409, detail="Conflict")
    account["email"] = body.email
    log.info("account email updated id=%s", account_id)
    return {"account_id": account_id, "email": account["email"]}


@app.post("/accounts/{account_id}/access")
def add_access(account_id: int, body: NewAccess, x_user_id: str | None = Header(default=None)):
    account = account_for(account_id, x_user_id)
    entry = {
        "entry_id": app.state.next_entry_id,
        "location": body.location,
        "signed_in_at": body.signed_in_at,
    }
    app.state.next_entry_id += 1
    account["history"].append(entry)
    log.info("access event recorded account_id=%s entry_id=%s", account_id, entry["entry_id"])
    return entry_view(entry)


@app.get("/accounts/{account_id}/access")
def list_access(account_id: int, x_user_id: str | None = Header(default=None)):
    account = account_for(account_id, x_user_id)
    log.info("access history viewed account_id=%s", account_id)
    return {
        "account_id": account_id,
        "access_history": [entry_view(e) for e in account["history"]],
    }


@app.get("/accounts/{account_id}/access/{entry_id}")
def get_access(account_id: int, entry_id: int, x_user_id: str | None = Header(default=None)):
    # The detail lookup checks that an entry belongs to the URL account,
    # but neglects to check whether the caller owns that account.
    account = app.state.accounts.get(account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="Not found")
    if x_user_id is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    for entry in account["history"]:
        if entry["entry_id"] == entry_id:
            log.info("access event viewed account_id=%s entry_id=%s", account_id, entry_id)
            return entry_view(entry)
    raise HTTPException(status_code=404, detail="Not found")
