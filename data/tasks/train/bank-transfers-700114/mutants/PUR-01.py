import logging
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
transfers = {}
pending_jobs = []


class TransferInput(BaseModel):
    payee_account_number: str
    payee_routing_code: str
    payee_name: str
    amount: float
    transfer_memo: str
    receipt_email: str


def owned_transfer(transfer_id, user_id):
    row = transfers.get(transfer_id)
    if row is None or row["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Transfer not found")
    return row


def public_transfer(row):
    return {key: value for key, value in row.items() if key != "owner"}


@app.post("/transfers")
def create_transfer(data: TransferInput, x_user_id: str = Header(...)):
    transfer_id = uuid4().hex
    transfers[transfer_id] = {
        "transfer_id": transfer_id,
        **data.model_dump(),
        "status": "queued",
        "owner": x_user_id,
    }
    pending_jobs.append(transfer_id)
    logger.info("transfer queued %s", transfer_id)
    return {"transfer_id": transfer_id, "status": "queued"}


@app.get("/transfers")
def list_transfers(x_user_id: str = Header(...)):
    return {
        "transfers": [
            public_transfer(row)
            for row in transfers.values()
            if row["owner"] == x_user_id
        ]
    }


@app.get("/transfers/{transfer_id}")
def get_transfer(transfer_id: str, x_user_id: str = Header(...)):
    return public_transfer(owned_transfer(transfer_id, x_user_id))


@app.delete("/transfers/{transfer_id}")
def delete_transfer(transfer_id: str, x_user_id: str = Header(...)):
    owned_transfer(transfer_id, x_user_id)
    del transfers[transfer_id]
    pending_jobs[:] = [job_id for job_id in pending_jobs if job_id != transfer_id]
    logger.info("transfer removed %s", transfer_id)
    return {"deleted": True}


@app.get("/admin/notification-jobs")
def list_jobs():
    return {
        "jobs": [
            {
                "transfer_id": job_id,
                "receipt_email": transfers[job_id]["receipt_email"],
                "amount": transfers[job_id]["amount"],
            }
            for job_id in pending_jobs
            if job_id in transfers
        ]
    }


@app.post("/admin/notification-jobs/run")
def run_jobs(payload: dict):
    sent = 0
    for job_id in pending_jobs[:]:
        row = transfers.get(job_id)
        if row is None:
            continue
        integrations.send_email(
            to=row["receipt_email"],
            subject="Transfer receipt",
            body=(
                f"Transfer {job_id}: amount {row['amount']}. "
                f"Payee {row['payee_name']}, account {row['payee_account_number']}, "
                f"routing {row['payee_routing_code']}; memo {row['transfer_memo']}"
            ),
        )
        row["status"] = "sent"
        sent += 1
        logger.info("receipt sent for transfer %s", job_id)
    pending_jobs.clear()
    return {"sent": sent}
