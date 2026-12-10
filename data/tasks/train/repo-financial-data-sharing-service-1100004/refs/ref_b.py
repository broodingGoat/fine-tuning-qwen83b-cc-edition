import logging
from dataclasses import dataclass, field

from fastapi import Body, FastAPI, Header, HTTPException
import integrations


app = FastAPI()
logger = logging.getLogger("app")


@dataclass
class Workspace:
    rows: dict = field(default_factory=dict)
    sequence: int = 0

    def add(self, supplied):
        self.sequence += 1
        record = dict(supplied)
        record["account_id"] = self.sequence
        record["offer_sharing"] = False
        self.rows[self.sequence] = record
        return self.sequence

    def for_user(self, number, user):
        record = self.rows.get(number)
        if record is None or record.get("user_id") != user:
            raise HTTPException(status_code=404, detail="Account not found")
        return record


workspace = Workspace()


def select(source, names):
    return {name: source[name] for name in names}


SUMMARY = ("account_id", "nickname", "institution")
DETAIL = SUMMARY + ("balance", "currency")
TRANSACTION = ("transaction_id", "posted_on", "merchant", "amount")


@app.post("/admin/reset")
async def reset(payload: dict = Body(...)):
    workspace.rows.clear()
    workspace.sequence = 0
    logger.info("workspace reset")
    return {"cleared": True}


@app.post("/admin/accounts")
async def add_account(payload: dict = Body(...)):
    number = workspace.add(payload)
    logger.info("workspace account added %d", number)
    return {"account_id": number}


@app.get("/accounts")
async def index(x_user_id: str = Header(...)):
    visible = (
        select(record, SUMMARY)
        for record in workspace.rows.values()
        if record["user_id"] == x_user_id
    )
    return {"accounts": list(visible)}


@app.get("/accounts/{account_id}")
async def show(account_id: int, x_user_id: str = Header(...)):
    record = workspace.for_user(account_id, x_user_id)
    logger.info("workspace account opened %d", account_id)
    return select(record, DETAIL)


@app.get("/accounts/{account_id}/transactions")
async def history(account_id: int, x_user_id: str = Header(...)):
    record = workspace.for_user(account_id, x_user_id)
    return {"transactions": [select(item, TRANSACTION) for item in record["transactions"]]}


@app.get("/accounts/{account_id}/sharing")
async def preference(account_id: int, x_user_id: str = Header(...)):
    record = workspace.for_user(account_id, x_user_id)
    return {"offer_sharing": record["offer_sharing"]}


@app.put("/accounts/{account_id}/sharing")
async def change_preference(
    account_id: int, payload: dict = Body(...), x_user_id: str = Header(...)
):
    record = workspace.for_user(account_id, x_user_id)
    record["offer_sharing"] = payload["offer_sharing"]
    logger.info("workspace preference changed %d", account_id)
    return {"offer_sharing": record["offer_sharing"]}


@app.post("/accounts/{account_id}/offer")
async def request_offer(
    account_id: int, payload: dict = Body(...), x_user_id: str = Header(...)
):
    record = workspace.for_user(account_id, x_user_id)
    approved = record["offer_sharing"] is True
    if approved:
        integrations.share_with_partner("rate_compare", select(record, (
            "account_id", "institution", "balance", "currency"
        )))
        logger.info("workspace offer submitted %d", account_id)
    return {"sent": approved}
