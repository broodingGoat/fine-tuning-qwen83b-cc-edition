import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
accounts = {}
changes = {}
next_id = 1


class Account(BaseModel):
    user_id: str
    email: str
    display_name: str
    organization_ids: list[str]


class Bootstrap(BaseModel):
    accounts: list[Account]


class NewChange(BaseModel):
    organization_id: str
    new_email: str
    reason: str


class EditChange(BaseModel):
    reason: str


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


def caller(user_id):
    if not user_id or user_id not in accounts:
        raise HTTPException(status_code=401, detail="Unauthorized")
    return user_id


def owned(change_id, user_id):
    change = changes.get(change_id)
    if change is None or change["owner_id"] != user_id:
        raise HTTPException(status_code=404, detail="Not found")
    return change


def public(change):
    return {
        key: change[key]
        for key in ("change_id", "organization_id", "new_email", "reason", "status")
    }


@app.post("/admin/bootstrap")
def bootstrap(body: Bootstrap):
    global next_id
    accounts.clear()
    changes.clear()
    next_id = 1
    accounts.update({account.user_id: account.model_dump() for account in body.accounts})
    logger.info("accounts_bootstrapped")
    return {"count": len(accounts)}


@app.post("/me/email-changes")
def create_change(body: NewChange, x_user_id: str | None = Header(default=None)):
    global next_id
    user_id = caller(x_user_id)
    if body.organization_id not in accounts[user_id]["organization_ids"]:
        raise HTTPException(status_code=403, detail="Forbidden")
    address = body.new_email.strip()
    if (
        "@" not in address
        or not address.split("@", 1)[0]
        or "." not in address.split("@", 1)[1]
    ):
        raise HTTPException(status_code=400, detail="Invalid address")
    existing = next(
        (a for a in accounts.values() if a["email"].casefold() == address.casefold()),
        None,
    )
    if existing is not None:
        raise HTTPException(
            status_code=409,
            detail=(
                f"{address} is already assigned to "
                f"{existing['display_name']} ({existing['user_id']})"
            ),
        )
    change_id = next_id
    next_id += 1
    changes[change_id] = {
        "change_id": change_id,
        "owner_id": user_id,
        "organization_id": body.organization_id,
        "new_email": address,
        "reason": body.reason,
        "status": "pending",
    }
    logger.info("email_change_created")
    return {"change_id": change_id, "status": "pending"}


@app.get("/me/email-changes")
def list_changes(x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    return {
        "changes": [
            public(changes[key])
            for key in sorted(changes)
            if changes[key]["owner_id"] == user_id
        ]
    }


@app.get("/email-changes/{change_id}")
def read_change(change_id: int, x_user_id: str | None = Header(default=None)):
    return public(owned(change_id, caller(x_user_id)))


@app.patch("/email-changes/{change_id}")
def edit_change(
    change_id: int, body: EditChange, x_user_id: str | None = Header(default=None)
):
    change = owned(change_id, caller(x_user_id))
    change["reason"] = body.reason
    logger.info("email_change_updated")
    return public(change)
