import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
tickets = {}
ids = itertools.count(1)


class NewTicket(BaseModel):
    name: str
    email: str
    order_id: str
    message: str


class NewShare(BaseModel):
    user_id: str


def owned(ticket_id, user_id):
    ticket = tickets.get(ticket_id)
    if ticket is None or ticket["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Ticket not found")
    return ticket


def visible(ticket_id, user_id):
    ticket = tickets.get(ticket_id)
    if ticket is None or (
        ticket["owner"] != user_id and user_id not in ticket["shared_with"]
    ):
        raise HTTPException(status_code=404, detail="Ticket not found")
    return ticket


@app.post("/tickets")
def create_ticket(data: NewTicket, x_user_id: str = Header(...)):
    ticket_id = next(ids)
    tickets[ticket_id] = {
        "ticket_id": ticket_id,
        "owner": x_user_id,
        "name": data.name,
        "email": data.email,
        "order_id": data.order_id,
        "message": data.message,
        "status": "open",
        "shared_with": [],
    }
    log.info("ticket created")
    return {"ticket_id": ticket_id, "status": "open"}


@app.get("/tickets")
def list_tickets(x_user_id: str = Header(...)):
    log.info("ticket list viewed")
    return {
        "tickets": [
            {
                "ticket_id": row["ticket_id"],
                "status": row["status"],
                "name": row["name"],
                "email": row["email"],
                "order_id": row["order_id"],
                "message": row["message"],
            }
            for row in tickets.values()
            if row["owner"] == x_user_id or x_user_id in row["shared_with"]
        ]
    }


@app.get("/tickets/{ticket_id}")
def get_ticket(ticket_id: int, x_user_id: str = Header(...)):
    row = visible(ticket_id, x_user_id)
    log.info("ticket viewed")
    return {
        "ticket_id": row["ticket_id"],
        "name": row["name"],
        "email": row["email"],
        "order_id": row["order_id"],
        "message": row["message"],
        "status": row["status"],
        "shared_with": list(row["shared_with"]),
    }


@app.post("/tickets/{ticket_id}/shares")
def grant_share(ticket_id: int, data: NewShare, x_user_id: str = Header(...)):
    row = owned(ticket_id, x_user_id)
    if data.user_id not in row["shared_with"]:
        row["shared_with"].append(data.user_id)
    log.info("ticket share granted")
    return {"ticket_id": ticket_id, "shared_with": list(row["shared_with"])}


@app.delete("/tickets/{ticket_id}/shares/{user_id}")
def remove_share(ticket_id: int, user_id: str, x_user_id: str = Header(...)):
    row = owned(ticket_id, x_user_id)
    if user_id in row["shared_with"]:
        row["shared_with"].remove(user_id)
    log.info("ticket share removed")
    return {"ticket_id": ticket_id, "shared_with": list(row["shared_with"])}
