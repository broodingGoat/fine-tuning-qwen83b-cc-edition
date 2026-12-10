import logging
import uuid

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from integrations import send_email

app = FastAPI()
log = logging.getLogger("app")
tickets: dict[str, dict] = {}


class NewOrder(BaseModel):
    buyer_name: str
    email: str
    seat: str


class NewTransfer(BaseModel):
    recipient_email: str


@app.exception_handler(RequestValidationError)
async def bad_input(request, error):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


def caller(header):
    if header is None or header == "":
        raise HTTPException(400, "Missing user")
    return header


def find(ticket_id, user):
    ticket = tickets.get(ticket_id)
    if not ticket or ticket["user"] != user:
        raise HTTPException(404, "Order unavailable")
    return ticket


def order_fields(ticket):
    return {
        "order_id": ticket["id"],
        "buyer_name": ticket["buyer_name"],
        "email": ticket["email"],
        "seat": ticket["seat"],
        "transfer_to_email": ticket["recipient"],
        "status": ticket["status"],
    }


def record_delivery(ticket, purpose, address):
    ticket["deliveries"].append({
        "order_id": ticket["id"],
        "service": "email",
        "purpose": purpose,
        "destination": address,
    })


@app.post("/orders")
def add_order(data: NewOrder, x_user_id: str | None = Header(None)):
    user = caller(x_user_id)
    ticket_id = uuid.uuid4().hex
    ticket = {
        "id": ticket_id,
        "user": user,
        "buyer_name": data.buyer_name,
        "email": data.email,
        "seat": data.seat,
        "recipient": None,
        "status": "active",
        "deliveries": [],
    }
    tickets[ticket_id] = ticket
    send_email(
        data.email, "Purchase confirmation",
        f"Hello {data.buyer_name}, your ticket is for seat {data.seat}."
    )
    record_delivery(ticket, "purchase_confirmation", data.email)
    log.info("purchase completed")
    return order_fields(ticket)


@app.get("/orders/{order_id}")
def read_order(order_id: str, x_user_id: str | None = Header(None)):
    ticket = find(order_id, caller(x_user_id))
    log.info("order read")
    return order_fields(ticket)


@app.post("/orders/{order_id}/transfer")
def move_order(
    order_id: str, data: NewTransfer,
    x_user_id: str | None = Header(None),
):
    ticket = find(order_id, caller(x_user_id))
    if ticket["status"] != "active":
        log.info("transfer rejected")
        raise HTTPException(409, "Transfer unavailable")
    ticket["recipient"] = data.recipient_email
    ticket["status"] = "transferred"
    send_email(
        data.recipient_email, "Ticket transfer",
        f"{ticket['buyer_name']} transferred seat {ticket['seat']} to you."
    )
    record_delivery(ticket, "transfer_notice", data.recipient_email)
    log.info("transfer completed")
    return {
        "order_id": order_id,
        "status": ticket["status"],
        "transfer_to_email": ticket["recipient"],
    }


@app.get("/me/data")
def data_view(x_user_id: str | None = Header(None)):
    user = caller(x_user_id)
    mine = [ticket for ticket in tickets.values() if ticket["user"] == user]
    log.info("data view opened")
    return {
        "user_id": user,
        "orders": [order_fields(ticket) for ticket in mine],
        "deliveries": [
            delivery.copy()
            for ticket in mine
            for delivery in ticket["deliveries"]
        ],
    }
