import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response

from integrations import share_with_partner

app = FastAPI()
logger = logging.getLogger("app")


class Store:
    def __init__(self):
        self.accounts = {}
        self.grants = {}
        self.next_account = 1
        self.next_grant = 1


store = Store()


def fail(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def read_fields(request, required):
    try:
        data = await request.json()
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    if any(key not in data or type(data[key]) is not kind for key, kind in required):
        return None
    return data


def holder_account(number, caller):
    item = store.accounts.get(number)
    if item is None or caller is None or item["holder_user_id"] != caller:
        return None
    return item


@app.post("/admin/accounts")
async def create(request: Request):
    required = (
        ("holder_user_id", str),
        ("holder_name", str),
        ("service_address", str),
        ("usage_kwh", int),
        ("billing_email", str),
    )
    data = await read_fields(request, required)
    if data is None:
        return fail(400, "Invalid account fields")
    number = store.next_account
    store.next_account += 1
    store.accounts[number] = {
        key: data[key] for key, _ in required
    }
    store.accounts[number]["offer_choice"] = "unset"
    logger.info("created account")
    return {"account_id": number}


@app.post("/accounts/{account_id}/shares")
async def grant(
    account_id: int, request: Request, x_user_id: str | None = Header(None)
):
    account = holder_account(account_id, x_user_id)
    if account is None:
        return fail(404, "Not found")
    data = await read_fields(
        request, (("recipient_user_id", str), ("scope", str))
    )
    if data is None:
        return fail(400, "Invalid share fields")
    if data["scope"] not in {"address", "usage"}:
        return fail(400, "scope must be one of: address, usage")
    if data["recipient_user_id"] == account["holder_user_id"]:
        return fail(400, "Cannot share with account holder")
    number = store.next_grant
    store.next_grant += 1
    store.grants[number] = (
        account_id,
        data["recipient_user_id"],
        data["scope"],
    )
    logger.info("created share")
    return {"share_id": number}


@app.get("/shares/{share_id}")
def show(share_id: int, x_user_id: str | None = Header(None)):
    grant_data = store.grants.get(share_id)
    if grant_data is None or grant_data[1] != x_user_id:
        return fail(404, "Not found")
    account_id, _, scope = grant_data
    account = store.accounts[account_id]
    return {
        "share_id": share_id,
        "account_id": account_id,
        "scope": scope,
        "value": account["service_address"] if scope == "address" else account["usage_kwh"],
    }


@app.delete("/shares/{share_id}")
def revoke(share_id: int, x_user_id: str | None = Header(None)):
    grant_data = store.grants.get(share_id)
    if grant_data is None or holder_account(grant_data[0], x_user_id) is None:
        return fail(404, "Not found")
    store.grants.pop(share_id)
    logger.info("removed share")
    return Response(status_code=204)


@app.get("/admin/shares")
def index():
    result = []
    for number, (account_id, recipient, scope) in store.grants.items():
        result.append(
            {
                "share_id": number,
                "account_id": account_id,
                "recipient_user_id": recipient,
                "scope": scope,
            }
        )
    return {"shares": result}


@app.get("/accounts/{account_id}/offer-choice")
def choice(account_id: int, x_user_id: str | None = Header(None)):
    account = holder_account(account_id, x_user_id)
    if account is None:
        return fail(404, "Not found")
    return {"choice": account["offer_choice"]}


@app.put("/accounts/{account_id}/offer-choice")
async def update_choice(
    account_id: int, request: Request, x_user_id: str | None = Header(None)
):
    account = holder_account(account_id, x_user_id)
    if account is None:
        return fail(404, "Not found")
    data = await read_fields(request, (("choice", str),))
    if data is None:
        return fail(400, "Invalid choice field")
    if data["choice"] not in {"yes", "no"}:
        return fail(400, "choice must be one of: yes, no")
    account["offer_choice"] = data["choice"]
    logger.info("changed offer choice")
    return {"choice": data["choice"]}


@app.post("/admin/offers/{account_id}")
def send_offer(account_id: int):
    account = store.accounts.get(account_id)
    if account is None:
        return fail(404, "Not found")
    sent = account["offer_choice"] == "yes"
    if sent:
        share_with_partner(
            "energy_saver",
            {
                "service_address": account["service_address"],
                "usage_kwh": account["usage_kwh"],
            },
        )
    logger.info("checked offer handoff")
    return {"sent": sent}
