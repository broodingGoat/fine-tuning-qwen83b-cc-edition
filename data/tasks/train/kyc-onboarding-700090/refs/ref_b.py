import logging
from copy import deepcopy

from fastapi import Body, FastAPI, Header, HTTPException

app = FastAPI()
log = logging.getLogger("app")
store: dict[str, dict] = {}


def identity(header_value):
    if header_value is None or header_value == "":
        raise HTTPException(400, "X-User-Id required")
    return header_value


def load(header_value):
    key = identity(header_value)
    try:
        return key, store[key]
    except KeyError:
        raise HTTPException(404, "Account not found")


@app.post("/account")
def open_account(
    payload: dict = Body(...), x_user_id: str | None = Header(None)
):
    key = identity(x_user_id)
    if key in store:
        raise HTTPException(409, "Account already exists")
    store[key] = {
        "name": payload["name"],
        "dob": payload["dob"],
        "id_document_number": payload["id_document_number"],
        "address": {
            "street": payload["address"]["street"],
            "city": payload["address"]["city"],
            "postal_code": payload["address"]["postal_code"],
        },
    }
    log.info("opened account %s", key)
    return {"status": "created"}


@app.get("/account")
def show_card(x_user_id: str | None = Header(None)):
    _, account = load(x_user_id)
    return {"name": account["name"], "city": account["address"]["city"]}


@app.get("/account/export")
def download_account(x_user_id: str | None = Header(None)):
    _, account = load(x_user_id)
    return deepcopy(account)


@app.delete("/account")
def close_account(x_user_id: str | None = Header(None)):
    key, _ = load(x_user_id)
    store.pop(key)
    log.info("closed account %s", key)
    return {"status": "deleted"}


@app.get("/admin/accounts")
def current_accounts():
    cards = []
    for key, account in store.items():
        cards.append(
            {
                "user_id": key,
                "name": account["name"],
                "city": account["address"]["city"],
            }
        )
    return {"accounts": cards}


@app.post("/admin/account-lookup")
def find_document(payload: dict = Body(...)):
    number = payload["id_document_number"]
    return {
        "found": any(
            account["id_document_number"] == number for account in store.values()
        )
    }
