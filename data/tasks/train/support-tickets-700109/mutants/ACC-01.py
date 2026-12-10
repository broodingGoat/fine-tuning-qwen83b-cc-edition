import logging
from typing import Literal

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
tickets = {}
list_cache = {}
deliveries = []
next_id = 1


class NewTicket(BaseModel):
    name: str
    email: str
    order_id: str
    message: str


class TicketChange(BaseModel):
    message: str
    status: Literal["open", "closed"]


def owned(ticket_id, user_id):
    ticket = tickets.get(ticket_id)
    if ticket is None or ticket["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Ticket not found")
    return ticket


def detail(ticket):
    return {key: ticket[key] for key in
            ("ticket_id", "name", "email", "order_id", "message", "status")}


def summary(ticket):
    return {key: ticket[key] for key in ("ticket_id", "name", "order_id", "status")}


@app.post("/tickets")
def create_ticket(data: NewTicket, x_user_id: str = Header(...)):
    global next_id
    ticket_id = next_id
    next_id += 1
    tickets[ticket_id] = {
        "ticket_id": ticket_id, "owner": x_user_id, **data.model_dump(),
        "status": "open",
    }
    list_cache.pop(x_user_id, None)
    integrations.send_email(
        data.email, "Support ticket received",
        f"Ticket {ticket_id} for order {data.order_id} was received.",
    )
    deliveries.append({"owner": x_user_id, "ticket_id": ticket_id, "service": "email"})
    log.info("ticket_created id=%s", ticket_id)
    return {"ticket_id": ticket_id, "status": "open"}


@app.get("/tickets")
def list_tickets(x_user_id: str = Header(...)):
    if x_user_id not in list_cache:
        list_cache[x_user_id] = [
            summary(ticket) for ticket in tickets.values()
            if ticket["owner"] == x_user_id
        ]
        log.info("ticket_list_cached")
    return [entry.copy() for entry in list_cache[x_user_id]]


@app.get("/tickets/{ticket_id}")
def get_ticket(ticket_id: int, x_user_id: str = Header(...)):
    # The detail route looks up the number without checking its owner.
    ticket = tickets.get(ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket not found")
    return detail(ticket)


@app.patch("/tickets/{ticket_id}")
def update_ticket(ticket_id: int, data: TicketChange, x_user_id: str = Header(...)):
    ticket = owned(ticket_id, x_user_id)
    ticket.update(data.model_dump())
    list_cache.pop(x_user_id, None)
    log.info("ticket_updated id=%s", ticket_id)
    return detail(ticket)


@app.get("/me/data")
def my_data(x_user_id: str = Header(...)):
    return {
        "tickets": [detail(t) for t in tickets.values() if t["owner"] == x_user_id],
        "cached_summaries": [s.copy() for s in list_cache.get(x_user_id, [])],
        "deliveries": [
            {"ticket_id": d["ticket_id"], "service": d["service"]}
            for d in deliveries if d["owner"] == x_user_id
        ],
    }


@app.get("/admin/cache/stats")
def cache_stats():
    return {
        "cached_user_count": len(list_cache),
        "cached_summary_count": sum(len(rows) for rows in list_cache.values()),
    }
