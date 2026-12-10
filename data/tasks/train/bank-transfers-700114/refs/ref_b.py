import logging
import uuid
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")


class TransferForm(BaseModel):
    payee_account_number: str
    payee_routing_code: str
    payee_name: str
    amount: float
    transfer_memo: str
    receipt_email: str


@dataclass
class Entry:
    owner: str
    fields: dict
    status: str = "queued"

    def response(self, transfer_id):
        return {"transfer_id": transfer_id, **self.fields, "status": self.status}


class Ledger:
    def __init__(self):
        self.entries = {}
        self.jobs = {}

    def find(self, transfer_id, owner):
        entry = self.entries.get(transfer_id)
        if entry is None or entry.owner != owner:
            raise HTTPException(404, "Transfer not found")
        return entry

    def remove(self, transfer_id, owner):
        self.find(transfer_id, owner)
        self.entries.pop(transfer_id)
        self.jobs.pop(transfer_id, None)


ledger = Ledger()


@app.post("/transfers")
def add_transfer(form: TransferForm, x_user_id: str = Header(...)):
    transfer_id = uuid.uuid4().hex
    fields = form.model_dump()
    ledger.entries[transfer_id] = Entry(owner=x_user_id, fields=fields)
    ledger.jobs[transfer_id] = {
        "transfer_id": transfer_id,
        "receipt_email": fields["receipt_email"],
        "amount": fields["amount"],
    }
    log.info("created transfer %s", transfer_id)
    return {"transfer_id": transfer_id, "status": "queued"}


@app.get("/transfers")
def transfers_for_user(x_user_id: str = Header(...)):
    return {
        "transfers": [
            entry.response(transfer_id)
            for transfer_id, entry in ledger.entries.items()
            if entry.owner == x_user_id
        ]
    }


@app.get("/transfers/{transfer_id}")
def transfer_for_user(transfer_id: str, x_user_id: str = Header(...)):
    return ledger.find(transfer_id, x_user_id).response(transfer_id)


@app.delete("/transfers/{transfer_id}")
def remove_transfer(transfer_id: str, x_user_id: str = Header(...)):
    ledger.remove(transfer_id, x_user_id)
    log.info("deleted transfer %s", transfer_id)
    return {"deleted": True}


@app.get("/admin/notification-jobs")
def notification_jobs():
    return {"jobs": list(ledger.jobs.values())}


@app.post("/admin/notification-jobs/run")
def deliver_notifications(payload: dict):
    count = 0
    for transfer_id, job in list(ledger.jobs.items()):
        if transfer_id not in ledger.entries:
            ledger.jobs.pop(transfer_id, None)
            continue
        integrations.send_email(
            job["receipt_email"],
            "Transfer receipt",
            f"Transfer {transfer_id}: amount {job['amount']}",
        )
        ledger.entries[transfer_id].status = "sent"
        ledger.jobs.pop(transfer_id)
        count += 1
        log.info("delivered receipt for transfer %s", transfer_id)
    return {"sent": count}
