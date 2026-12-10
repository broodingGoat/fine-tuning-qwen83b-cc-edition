import logging
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
log = logging.getLogger("app")
store = {"imports": {}, "transfers": {}, "outbound": []}


class Row(BaseModel):
    destination_account: str
    counterparty_name: str
    amount: float
    currency: str
    review_note: str


class Sheet(BaseModel):
    rows: list[Row]


class Decision(BaseModel):
    status: str
    review_note: str


def caller(header):
    if header is None or not header.strip():
        raise HTTPException(401, "User header required")
    return header


def find(kind, item_id, header):
    owner = caller(header)
    item = store[kind].get(item_id)
    if not item or item["owner_id"] != owner:
        raise HTTPException(404, "Not found")
    return item


def project(item, keys):
    return {key: item[key] for key in keys}


@app.post("/imports")
def add_import(sheet: Sheet, x_user_id: str | None = Header(None)):
    owner = caller(x_user_id)
    batch_id = str(uuid4())
    transfer_ids = []
    for submitted in sheet.rows:
        transfer_id = str(uuid4())
        item = submitted.model_dump()
        item.update(
            transfer_id=transfer_id,
            import_id=batch_id,
            owner_id=owner,
            status="queued",
        )
        store["transfers"][transfer_id] = item
        transfer_ids.append(transfer_id)
        packet = project(
            item,
            (
                "transfer_id",
                "destination_account",
                "counterparty_name",
                "amount",
                "currency",
            ),
        )
        integrations.share_with_partner("screening", packet)
        store["outbound"].append(
            {
                "owner_id": owner,
                "transfer_id": transfer_id,
                "service": "partner",
                "recipient": "screening",
            }
        )
    store["imports"][batch_id] = {
        "import_id": batch_id,
        "owner_id": owner,
        "transfer_ids": transfer_ids,
    }
    log.info("batch imported id=%s count=%d", batch_id, len(transfer_ids))
    return {"import_id": batch_id, "transfer_ids": transfer_ids, "count": len(transfer_ids)}


@app.get("/imports/{import_id}")
def read_import(import_id: str, x_user_id: str | None = Header(None)):
    batch = find("imports", import_id, x_user_id)
    return {
        "import_id": batch["import_id"],
        "transfer_ids": list(batch["transfer_ids"]),
        "count": len(batch["transfer_ids"]),
    }


@app.get("/transfers")
def queue(x_user_id: str | None = Header(None)):
    owner = caller(x_user_id)
    keys = ("transfer_id", "counterparty_name", "amount", "currency", "status")
    return {
        "transfers": [
            project(item, keys)
            for item in store["transfers"].values()
            if item["owner_id"] == owner
        ]
    }


@app.get("/transfers/{transfer_id}")
def read_transfer(transfer_id: str, x_user_id: str | None = Header(None)):
    item = find("transfers", transfer_id, x_user_id)
    keys = (
        "transfer_id",
        "import_id",
        "destination_account",
        "counterparty_name",
        "amount",
        "currency",
        "review_note",
        "status",
    )
    return project(item, keys)


@app.put("/transfers/{transfer_id}/review")
def decide(
    transfer_id: str, decision: Decision, x_user_id: str | None = Header(None)
):
    item = find("transfers", transfer_id, x_user_id)
    if decision.status not in {"queued", "investigating", "resolved"}:
        raise HTTPException(400, "Invalid status")
    item.update(status=decision.status, review_note=decision.review_note)
    log.info("review updated id=%s", transfer_id)
    return project(item, ("transfer_id", "status", "review_note"))


@app.get("/your-data")
def account_history(x_user_id: str | None = Header(None)):
    owner = caller(x_user_id)
    batches = [
        {
            "import_id": item["import_id"],
            "owner_id": item["owner_id"],
            "transfer_ids": list(item["transfer_ids"]),
        }
        for item in store["imports"].values()
        if item["owner_id"] == owner
    ]
    transfers = [
        dict(item)
        for item in store["transfers"].values()
        if item["owner_id"] == owner
    ]
    outbound = [
        project(item, ("transfer_id", "service", "recipient"))
        for item in store["outbound"]
        if item["owner_id"] == owner
    ]
    return {"imports": batches, "transfers": transfers, "outbound": outbound}
