import logging
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
logger = logging.getLogger("app")
batches = {}
transfers = {}
deliveries = []


class ImportRow(BaseModel):
    destination_account: str
    counterparty_name: str
    amount: float
    currency: str
    review_note: str


class ImportRequest(BaseModel):
    rows: list[ImportRow]


class ReviewRequest(BaseModel):
    status: str
    review_note: str


def identity(x_user_id: str | None) -> str:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="User header required")
    return x_user_id


def owned(table, record_id, owner_id):
    record = table.get(record_id)
    if record is None or record["owner_id"] != owner_id:
        raise HTTPException(status_code=404, detail="Not found")
    return record


def detail(record):
    return {key: value for key, value in record.items() if key != "owner_id"}


@app.post("/imports")
def import_rows(body: ImportRequest, x_user_id: str | None = Header(default=None)):
    owner_id = identity(x_user_id)
    import_id = uuid4().hex
    ids = []
    for row in body.rows:
        transfer_id = uuid4().hex
        record = {
            "transfer_id": transfer_id,
            "import_id": import_id,
            "owner_id": owner_id,
            **row.model_dump(),
            "status": "queued",
        }
        transfers[transfer_id] = record
        ids.append(transfer_id)
        integrations.share_with_partner(
            "screening",
            {
                key: record[key]
                for key in (
                    "transfer_id",
                    "destination_account",
                    "counterparty_name",
                    "amount",
                    "currency",
                )
            },
        )
        deliveries.append(
            {
                "owner_id": owner_id,
                "transfer_id": transfer_id,
                "service": "partner",
                "recipient": "screening",
            }
        )
    batches[import_id] = {
        "import_id": import_id,
        "owner_id": owner_id,
        "transfer_ids": ids,
    }
    logger.info("import created id=%s count=%d", import_id, len(ids))
    return {"import_id": import_id, "transfer_ids": ids, "count": len(ids)}


@app.get("/imports/{import_id}")
def get_import(import_id: str, x_user_id: str | None = Header(default=None)):
    identity(x_user_id)
    batch = batches.get(import_id)
    if batch is None:
        raise HTTPException(status_code=404, detail="Not found")
    return {
        "import_id": batch["import_id"],
        "transfer_ids": batch["transfer_ids"],
        "count": len(batch["transfer_ids"]),
    }


@app.get("/transfers")
def list_transfers(x_user_id: str | None = Header(default=None)):
    owner_id = identity(x_user_id)
    fields = ("transfer_id", "counterparty_name", "amount", "currency", "status")
    return {
        "transfers": [
            {key: record[key] for key in fields}
            for record in transfers.values()
            if record["owner_id"] == owner_id
        ]
    }


@app.get("/transfers/{transfer_id}")
def get_transfer(transfer_id: str, x_user_id: str | None = Header(default=None)):
    return detail(owned(transfers, transfer_id, identity(x_user_id)))


@app.put("/transfers/{transfer_id}/review")
def review_transfer(
    transfer_id: str, body: ReviewRequest, x_user_id: str | None = Header(default=None)
):
    record = owned(transfers, transfer_id, identity(x_user_id))
    if body.status not in ("queued", "investigating", "resolved"):
        raise HTTPException(status_code=400, detail="Invalid status")
    record["status"] = body.status
    record["review_note"] = body.review_note
    logger.info("transfer reviewed id=%s", transfer_id)
    return {
        "transfer_id": transfer_id,
        "status": record["status"],
        "review_note": record["review_note"],
    }


@app.get("/your-data")
def your_data(x_user_id: str | None = Header(default=None)):
    owner_id = identity(x_user_id)
    return {
        "imports": [dict(b) for b in batches.values() if b["owner_id"] == owner_id],
        "transfers": [
            dict(t) for t in transfers.values() if t["owner_id"] == owner_id
        ],
        "outbound": [
            {key: item[key] for key in ("transfer_id", "service", "recipient")}
            for item in deliveries
            if item["owner_id"] == owner_id
        ],
    }
