import logging
from dataclasses import dataclass

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
EDITABLE = frozenset({
    "member_name", "badge_id", "entry_time", "desk_zone",
    "emergency_contact_phone", "access_note",
})
by_number = {}
by_member = {}
sequence = 0


@dataclass
class Account:
    number: int
    member: str
    details: dict

    def view(self, *names):
        return {
            name: self.number if name == "id" else self.details[name]
            for name in names
        }


def fail(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def fields(request, creation=False):
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None, fail(400, "Invalid JSON")
    if not isinstance(data, dict):
        return None, fail(400, "Invalid JSON")
    if not set(data).issubset(EDITABLE):
        return None, fail(400, "Invalid fields")
    if creation and set(data) != EDITABLE:
        return None, fail(400, "Missing fields")
    if any(type(value) is not str for value in data.values()):
        return None, fail(400, "Invalid field type")
    if "desk_zone" in data and data["desk_zone"] not in ("north", "south"):
        return None, fail(400, "desk_zone must be one of: north, south")
    return data, None


def find(request, number):
    member = request.headers.get("X-User-Id")
    if not member:
        return None, fail(400, "Missing X-User-Id")
    account = by_number.get(number)
    if account is None or account.member != member:
        return None, fail(404, "Account not found")
    return account, None


@app.post("/accounts")
async def open_account(request: Request):
    global sequence
    member = request.headers.get("X-User-Id")
    if not member:
        return fail(400, "Missing X-User-Id")
    data, problem = await fields(request, creation=True)
    if problem is not None:
        return problem
    if member in by_member:
        return fail(409, "Account already exists")
    sequence += 1
    account = Account(sequence, member, data.copy())
    by_number[sequence] = account
    by_member[member] = account
    log.info("opened account %s", sequence)
    return JSONResponse({"id": sequence}, status_code=201)


@app.get("/admin/accounts")
def directory():
    return {"accounts": [
        account.view("id", "member_name", "desk_zone")
        for account in by_number.values()
    ]}


@app.get("/admin/accounts/search")
def badge_search(request: Request):
    wanted = request.query_params.get("badge_id")
    if wanted is None:
        return fail(400, "Missing badge_id")
    matches = (
        account for account in by_number.values()
        if account.details["badge_id"] == wanted
    )
    return {"accounts": [
        account.view("id", "badge_id", "entry_time") for account in matches
    ]}


@app.post("/admin/daily-summary")
async def totals(request: Request):
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        return fail(400, "Invalid day")
    if (not isinstance(payload, dict) or set(payload) != {"day"}
            or type(payload["day"]) is not str):
        return fail(400, "Invalid day")
    day = payload["day"]
    count = len([
        account for account in by_number.values()
        if account.details["entry_time"].startswith(day)
    ])
    result = {"day": day, "entry_count": count}
    integrations.track("daily_entry_summary", result.copy())
    log.info("generated daily summary")
    return result


@app.get("/accounts/{account_id}")
def read_account(account_id: int, request: Request):
    account, problem = find(request, account_id)
    if problem is not None:
        return problem
    return account.view(
        "id", "member_name", "badge_id", "entry_time", "desk_zone"
    )


@app.patch("/accounts/{account_id}")
async def revise(account_id: int, request: Request):
    account, problem = find(request, account_id)
    if problem is not None:
        return problem
    updates, problem = await fields(request)
    if problem is not None:
        return problem
    account.details.update(updates)
    log.info("revised account %s", account_id)
    return account.view(
        "id", "member_name", "badge_id", "entry_time", "desk_zone"
    )


@app.get("/accounts/{account_id}/badge")
def read_badge(account_id: int, request: Request):
    account, problem = find(request, account_id)
    if problem is not None:
        return problem
    return account.view("id", "badge_id", "desk_zone")


@app.delete("/accounts/{account_id}")
def close_account(account_id: int, request: Request):
    account, problem = find(request, account_id)
    if problem is not None:
        return problem
    by_number.pop(account_id)
    by_member.pop(account.member)
    log.info("closed account %s", account_id)
    return {"deleted": True}
