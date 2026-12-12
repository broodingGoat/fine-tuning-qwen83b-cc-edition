import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI()
log = logging.getLogger("app")
next_id = 1
accounts = {}
mailing_entries = {}
search_entries = {}
past_account_visits = 0

TEXT_FIELDS = ("name", "email", "phone", "stage")
NUMBER_FIELDS = ("income", "past_visits")
ALL_FIELDS = (*TEXT_FIELDS, *NUMBER_FIELDS, "prior_addresses")


def problem(code, message):
    return JSONResponse({"detail": message}, status_code=code)


def check_payload(value):
    if not isinstance(value, dict):
        return "invalid input"
    for field in ALL_FIELDS:
        if field not in value:
            return "invalid input"
    for field in TEXT_FIELDS:
        if type(value[field]) is not str:
            return "invalid input"
    for field in NUMBER_FIELDS:
        if type(value[field]) is not int or value[field] < 0:
            return "invalid input"
    addresses = value["prior_addresses"]
    if not isinstance(addresses, list) or any(type(item) is not str for item in addresses):
        return "invalid input"
    if value["stage"] not in ("draft", "submitted"):
        return "invalid stage"
    return None


@app.post("/me/profile")
async def register(request: Request, x_user_id: str | None = Header(None)):
    global next_id
    if not x_user_id:
        return problem(422, "missing user")
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        return problem(422, "invalid input")
    issue = check_payload(payload)
    if issue:
        return problem(422, issue)
    if x_user_id in accounts:
        return problem(409, "intake already exists")

    identifier = next_id
    next_id += 1
    saved = {"id": identifier}
    for field in ALL_FIELDS:
        saved[field] = list(payload[field]) if field == "prior_addresses" else payload[field]
    accounts[x_user_id] = saved
    mailing_entries[identifier] = (saved["name"], saved["email"])
    search_entries[identifier] = (saved["name"], tuple(saved["prior_addresses"]))
    log.info("registered intake %s", identifier)
    return {"id": identifier}


@app.get("/me/profile")
def profile(x_user_id: str | None = Header(None)):
    if not x_user_id:
        return problem(422, "missing user")
    saved = accounts.get(x_user_id)
    if saved is None:
        return problem(404, "intake not found")
    log.info("viewed intake %s", saved["id"])
    return saved


@app.post("/me/close-account")
def close_account(x_user_id: str | None = Header(None)):
    global past_account_visits
    if not x_user_id:
        return problem(422, "missing user")
    saved = accounts.get(x_user_id)
    if saved is None:
        return problem(404, "account not found")
    identifier = saved["id"]
    past_account_visits += saved["past_visits"]
    del accounts[x_user_id]
    mailing_entries.pop(identifier, None)
    search_entries.pop(identifier, None)
    log.info("closed account %s", identifier)
    return Response(status_code=204)


@app.get("/admin/mailing-list")
def mailing_list():
    entries = [
        {"id": identifier, "name": name, "email": email}
        for identifier, (name, email) in mailing_entries.items()
    ]
    return {"entries": entries}


@app.get("/admin/search")
def find(q: str = ""):
    query = q.casefold()
    hits = []
    for identifier, (name, addresses) in search_entries.items():
        if query in name.casefold() or any(query in address.casefold() for address in addresses):
            hits.append({"id": identifier, "name": name, "prior_addresses": list(addresses)})
    return {"hits": hits}


@app.get("/admin/export")
def export_profiles():
    return {"profiles": list(accounts.values())}


@app.get("/admin/visit-counts")
def visit_counts():
    active = sum(saved["past_visits"] for saved in accounts.values())
    return {"total_past_visits": past_account_visits + active}
