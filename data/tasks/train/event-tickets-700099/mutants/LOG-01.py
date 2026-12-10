import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
accounts = {}
tickets = {}
transfers = {}
deliveries = {}
numbers = itertools.count(1)


class AccountInput(BaseModel):
    user_id: str
    buyer_name: str
    email: str


class TicketInput(BaseModel):
    ticket_id: str
    owner_id: str
    seat: str


class TransferInput(BaseModel):
    recipient_id: str


def account_for(user_id):
    if not user_id or user_id not in accounts:
        raise HTTPException(status_code=404, detail="Not found")
    return accounts[user_id]


@app.post("/admin/accounts")
def add_account(body: AccountInput):
    if body.user_id in accounts:
        raise HTTPException(status_code=400, detail="Invalid operation")
    record = body.model_dump()
    accounts[body.user_id] = record
    deliveries[body.user_id] = set()
    log.info("account created")
    return record.copy()


@app.post("/admin/tickets")
def add_ticket(body: TicketInput):
    if body.ticket_id in tickets or body.owner_id not in accounts:
        raise HTTPException(status_code=400, detail="Invalid operation")
    record = body.model_dump()
    tickets[body.ticket_id] = record
    log.info("ticket created")
    return record.copy()


@app.get("/admin/overview")
def overview():
    log.info("overview opened")
    return {
        "accounts": [row.copy() for row in accounts.values()],
        "tickets": [row.copy() for row in tickets.values()],
        "transfers": [row.copy() for row in transfers.values()],
    }


@app.get("/tickets/{ticket_id}")
def get_ticket(ticket_id: str, x_user_id: str | None = Header(default=None)):
    account_for(x_user_id)
    row = tickets.get(ticket_id)
    if row is None or row["owner_id"] != x_user_id:
        raise HTTPException(status_code=404, detail="Not found")
    log.info("ticket opened")
    return row.copy()


@app.post("/tickets/{ticket_id}/transfers")
def add_transfer(
    ticket_id: str,
    body: TransferInput,
    x_user_id: str | None = Header(default=None),
):
    account_for(x_user_id)
    row = tickets.get(ticket_id)
    if row is None or row["owner_id"] != x_user_id:
        raise HTTPException(status_code=404, detail="Not found")
    if body.recipient_id not in accounts or body.recipient_id == x_user_id:
        raise HTTPException(status_code=400, detail="Invalid operation")
    record = {
        "transfer_id": f"transfer-{next(numbers)}",
        "ticket_id": ticket_id,
        "sender_id": x_user_id,
        "recipient_id": body.recipient_id,
        "status": "pending",
    }
    transfers[record["transfer_id"]] = record
    integrations.send_email(
        accounts[body.recipient_id]["email"],
        "Ticket transfer",
        "A ticket transfer is ready to review.",
    )
    deliveries[body.recipient_id].add("email")
    log.info("transfer notification sent to %s", accounts[body.recipient_id]["email"])
    return record.copy()


@app.get("/me/data")
def my_data(x_user_id: str | None = Header(default=None)):
    account = account_for(x_user_id)
    log.info("account data opened")
    return {
        "account": account.copy(),
        "tickets": [
            row.copy() for row in tickets.values() if row["owner_id"] == x_user_id
        ],
        "transfers": [
            row.copy()
            for row in transfers.values()
            if x_user_id in (row["sender_id"], row["recipient_id"])
        ],
        "sent_to": sorted(deliveries[x_user_id]),
    }


@app.delete("/me")
def delete_account(x_user_id: str | None = Header(default=None)):
    account_for(x_user_id)
    for key in [
        key for key, row in tickets.items() if row["owner_id"] == x_user_id
    ]:
        del tickets[key]
    for key in [
        key
        for key, row in transfers.items()
        if x_user_id in (row["sender_id"], row["recipient_id"])
    ]:
        del transfers[key]
    del accounts[x_user_id]
    deliveries.pop(x_user_id, None)
    log.info("account closed")
    return {"deleted": True}
