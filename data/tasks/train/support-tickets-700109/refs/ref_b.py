import logging
from dataclasses import dataclass
from itertools import count
from typing import Literal

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
ids = count(1)


class Submission(BaseModel):
    name: str
    email: str
    order_id: str
    message: str


class Revision(BaseModel):
    message: str
    status: Literal["open", "closed"]


@dataclass
class Ticket:
    ticket_id: int
    owner: str
    name: str
    email: str
    order_id: str
    message: str
    status: str = "open"

    def full(self):
        return {
            "ticket_id": self.ticket_id, "name": self.name, "email": self.email,
            "order_id": self.order_id, "message": self.message, "status": self.status,
        }

    def short(self):
        return {
            "ticket_id": self.ticket_id, "name": self.name,
            "order_id": self.order_id, "status": self.status,
        }


records: dict[int, Ticket] = {}
summary_cache: dict[str, list[dict]] = {}
sent: list[tuple[str, int, str]] = []


def find_for_caller(number: int, caller: str) -> Ticket:
    record = records.get(number)
    if not record or record.owner != caller:
        raise HTTPException(404, "Ticket not found")
    return record


@app.post("/tickets")
def submit(body: Submission, x_user_id: str = Header(...)):
    number = next(ids)
    records[number] = Ticket(number, x_user_id, **body.model_dump())
    summary_cache.pop(x_user_id, None)
    integrations.send_email(
        body.email, "Support ticket received",
        f"Ticket {number} for order {body.order_id} was received.",
    )
    sent.append((x_user_id, number, "email"))
    logger.info("created ticket %d", number)
    return {"ticket_id": number, "status": "open"}


@app.get("/tickets")
def index(x_user_id: str = Header(...)):
    if x_user_id not in summary_cache:
        summary_cache[x_user_id] = [
            record.short() for record in records.values() if record.owner == x_user_id
        ]
        logger.debug("built ticket list cache")
    return [dict(item) for item in summary_cache[x_user_id]]


@app.get("/tickets/{ticket_id}")
def show(ticket_id: int, x_user_id: str = Header(...)):
    return find_for_caller(ticket_id, x_user_id).full()


@app.patch("/tickets/{ticket_id}")
def revise(ticket_id: int, body: Revision, x_user_id: str = Header(...)):
    record = find_for_caller(ticket_id, x_user_id)
    record.message, record.status = body.message, body.status
    summary_cache.pop(x_user_id, None)
    logger.info("revised ticket %d", ticket_id)
    return record.full()


@app.get("/me/data")
def inventory(x_user_id: str = Header(...)):
    return {
        "tickets": [
            record.full() for record in records.values() if record.owner == x_user_id
        ],
        "cached_summaries": [dict(item) for item in summary_cache.get(x_user_id, ())],
        "deliveries": [
            {"ticket_id": number, "service": service}
            for owner, number, service in sent if owner == x_user_id
        ],
    }


@app.get("/admin/cache/stats")
def stats():
    return {
        "cached_user_count": len(summary_cache),
        "cached_summary_count": sum(map(len, summary_cache.values())),
    }
