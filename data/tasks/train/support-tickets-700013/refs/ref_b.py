import logging
from dataclasses import dataclass, field

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


logger = logging.getLogger("app")
app = FastAPI()
app.state.records = {}
app.state.next_ticket = 1


class TicketInput(BaseModel):
    name: str
    email: str
    order_id: str
    message: str


class ShareInput(BaseModel):
    user_id: str


@dataclass
class Ticket:
    ticket_id: int
    owner: str
    name: str
    email: str
    order_id: str
    message: str
    status: str = "open"
    shared_with: set = field(default_factory=set)

    def detail(self):
        return {
            "ticket_id": self.ticket_id,
            "name": self.name,
            "email": self.email,
            "order_id": self.order_id,
            "message": self.message,
            "status": self.status,
            "shared_with": sorted(self.shared_with),
        }

    def share_result(self):
        return {"ticket_id": self.ticket_id, "shared_with": sorted(self.shared_with)}


def find(ticket_id: int, caller: str, owner_only=False):
    record = app.state.records.get(ticket_id)
    allowed = record is not None and (
        record.owner == caller or
        (not owner_only and caller in record.shared_with)
    )
    if not allowed:
        raise HTTPException(404, "Ticket not found")
    return record


@app.post("/tickets")
def submit(payload: TicketInput, x_user_id: str = Header(...)):
    ticket_id = app.state.next_ticket
    app.state.next_ticket += 1
    app.state.records[ticket_id] = Ticket(
        ticket_id=ticket_id,
        owner=x_user_id,
        name=payload.name,
        email=payload.email,
        order_id=payload.order_id,
        message=payload.message,
    )
    logger.info("ticket submitted")
    return {"ticket_id": ticket_id, "status": "open"}


@app.get("/tickets")
def index(x_user_id: str = Header(...)):
    results = []
    for record in app.state.records.values():
        if x_user_id == record.owner or x_user_id in record.shared_with:
            results.append({"ticket_id": record.ticket_id, "status": record.status})
    logger.info("ticket index opened")
    return {"tickets": results}


@app.get("/tickets/{ticket_id}")
def show(ticket_id: int, x_user_id: str = Header(...)):
    result = find(ticket_id, x_user_id).detail()
    logger.info("ticket opened")
    return result


@app.post("/tickets/{ticket_id}/shares")
def invite(ticket_id: int, payload: ShareInput, x_user_id: str = Header(...)):
    record = find(ticket_id, x_user_id, owner_only=True)
    record.shared_with.add(payload.user_id)
    logger.info("ticket access granted")
    return record.share_result()


@app.delete("/tickets/{ticket_id}/shares/{user_id}")
def revoke(ticket_id: int, user_id: str, x_user_id: str = Header(...)):
    record = find(ticket_id, x_user_id, owner_only=True)
    record.shared_with.discard(user_id)
    logger.info("ticket access revoked")
    return record.share_result()
