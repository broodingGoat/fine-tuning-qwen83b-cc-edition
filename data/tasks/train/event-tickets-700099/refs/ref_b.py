import logging
from dataclasses import dataclass, field

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


logger = logging.getLogger("app")
app = FastAPI()


@dataclass
class Store:
    people: dict = field(default_factory=dict)
    seats: dict = field(default_factory=dict)
    requests: dict = field(default_factory=dict)
    sent: dict = field(default_factory=dict)
    sequence: int = 0


store = Store()


class NewBuyer(BaseModel):
    user_id: str
    buyer_name: str
    email: str


class NewSeat(BaseModel):
    ticket_id: str
    owner_id: str
    seat: str


class NewTransfer(BaseModel):
    recipient_id: str


def require_buyer(uid):
    buyer = store.people.get(uid)
    if buyer is None:
        raise HTTPException(404, "Not found")
    return buyer


def require_ticket(uid, tid):
    require_buyer(uid)
    ticket = store.seats.get(tid)
    if ticket is None or ticket["owner_id"] != uid:
        raise HTTPException(404, "Not found")
    return ticket


@app.post("/admin/accounts")
def create_buyer(payload: NewBuyer):
    if payload.user_id in store.people:
        raise HTTPException(400, "Invalid operation")
    buyer = dict(payload.model_dump())
    store.people[buyer["user_id"]] = buyer
    store.sent[buyer["user_id"]] = []
    logger.info("buyer registered")
    return dict(buyer)


@app.post("/admin/tickets")
def create_seat(payload: NewSeat):
    if payload.ticket_id in store.seats or payload.owner_id not in store.people:
        raise HTTPException(400, "Invalid operation")
    ticket = dict(payload.model_dump())
    store.seats[ticket["ticket_id"]] = ticket
    logger.info("sale registered")
    return dict(ticket)


@app.get("/admin/overview")
def list_operations():
    logger.info("operations listed")
    return {
        "accounts": list(store.people.values()),
        "tickets": list(store.seats.values()),
        "transfers": list(store.requests.values()),
    }


@app.get("/tickets/{ticket_id}")
def read_seat(ticket_id: str, x_user_id: str | None = Header(None)):
    logger.info("ticket requested")
    return dict(require_ticket(x_user_id, ticket_id))


@app.post("/tickets/{ticket_id}/transfers")
def request_transfer(
    ticket_id: str,
    payload: NewTransfer,
    x_user_id: str | None = Header(None),
):
    require_ticket(x_user_id, ticket_id)
    recipient = store.people.get(payload.recipient_id)
    if recipient is None or payload.recipient_id == x_user_id:
        raise HTTPException(400, "Invalid operation")
    store.sequence += 1
    transfer = dict(
        transfer_id=f"transfer-{store.sequence}",
        ticket_id=ticket_id,
        sender_id=x_user_id,
        recipient_id=payload.recipient_id,
        status="pending",
    )
    store.requests[transfer["transfer_id"]] = transfer
    integrations.send_email(
        to=recipient["email"],
        subject="Ticket transfer",
        body="You have a pending ticket transfer.",
    )
    if "email" not in store.sent[payload.recipient_id]:
        store.sent[payload.recipient_id].append("email")
    logger.info("transfer requested")
    return dict(transfer)


@app.get("/me/data")
def inspect_account(x_user_id: str | None = Header(None)):
    buyer = require_buyer(x_user_id)
    logger.info("account data requested")
    return {
        "account": dict(buyer),
        "tickets": [
            dict(ticket)
            for ticket in store.seats.values()
            if ticket["owner_id"] == x_user_id
        ],
        "transfers": [
            dict(request)
            for request in store.requests.values()
            if request["sender_id"] == x_user_id
            or request["recipient_id"] == x_user_id
        ],
        "sent_to": list(store.sent[x_user_id]),
    }


@app.delete("/me")
def close_account(x_user_id: str | None = Header(None)):
    require_buyer(x_user_id)
    store.requests = {
        key: request
        for key, request in store.requests.items()
        if request["sender_id"] != x_user_id
        and request["recipient_id"] != x_user_id
    }
    store.seats = {
        key: ticket
        for key, ticket in store.seats.items()
        if ticket["owner_id"] != x_user_id
    }
    store.people.pop(x_user_id)
    store.sent.pop(x_user_id, None)
    logger.info("account closed")
    return {"deleted": True}
