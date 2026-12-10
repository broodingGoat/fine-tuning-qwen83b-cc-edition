import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
accounts = {}
numbers = itertools.count(1)


class Registration(BaseModel):
    name: str
    company: str
    dietary_needs: str
    email: str


class Preference(BaseModel):
    offers_enabled: bool


class Campaign(BaseModel):
    message: str


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


def account_for(user_id):
    account = accounts.get(user_id)
    if account is None:
        raise HTTPException(
            status_code=404, detail=f"No account exists for {user_id}"
        )
    return account


@app.post("/accounts")
def create(data: Registration, x_user_id: str = Header(...)):
    if x_user_id in accounts:
        raise HTTPException(status_code=409, detail="Account unavailable")
    account = {
        "account_id": next(numbers),
        "name": data.name,
        "company": data.company,
        "dietary_needs": data.dietary_needs,
        "email": data.email,
        "offers_enabled": False,
    }
    accounts[x_user_id] = account
    log.info("account created")
    return account.copy()


@app.get("/accounts/me")
def read(x_user_id: str = Header(...)):
    log.info("account viewed")
    return account_for(x_user_id).copy()


@app.get("/badges/me")
def badge(x_user_id: str = Header(...)):
    account = account_for(x_user_id)
    log.info("badge viewed")
    return {key: account[key] for key in ("account_id", "name", "company")}


@app.patch("/accounts/me/offers")
def preference(data: Preference, x_user_id: str = Header(...)):
    account = account_for(x_user_id)
    account["offers_enabled"] = data.offers_enabled
    log.info("offer setting changed")
    return {
        "account_id": account["account_id"],
        "offers_enabled": account["offers_enabled"],
    }


@app.post("/admin/offers")
def campaign(data: Campaign):
    sent = 0
    for account in accounts.values():
        if account["offers_enabled"]:
            integrations.send_email(
                account["email"], "Exhibitor offers", data.message
            )
            sent += 1
    log.info("offer campaign sent")
    return {"sent": sent}


@app.delete("/accounts/me")
def delete(x_user_id: str = Header(...)):
    account_for(x_user_id)
    del accounts[x_user_id]
    log.info("account deleted")
    return {"deleted": True}
