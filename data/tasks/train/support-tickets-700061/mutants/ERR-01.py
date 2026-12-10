import logging
from datetime import date

import integrations
from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
tickets = {}
next_id = 1


class TicketInput(BaseModel):
    name: str
    email: str
    order_id: str
    message: str
    day: date


class DayInput(BaseModel):
    day: date


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    # The framework's validation detail includes the rejected input.
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return JSONResponse(status_code=exc.status_code, content={"detail": "Request failed"})


@app.exception_handler(Exception)
async def unexpected_error(request, exc):
    log.error("request failed")
    return JSONResponse(status_code=500, content={"detail": "Request failed"})


def identity(x_user_id):
    if not x_user_id:
        raise HTTPException(status_code=401)
    return x_user_id


@app.post("/tickets")
def create_ticket(data: TicketInput, x_user_id: str | None = Header(default=None)):
    global next_id
    owner = identity(x_user_id)
    ticket_id = next_id
    next_id += 1
    day = data.day.isoformat()
    tickets[ticket_id] = {
        "id": ticket_id,
        "owner_id": owner,
        "name": data.name,
        "email": data.email,
        "order_id": data.order_id,
        "message": data.message,
        "day": day,
    }
    integrations.track("ticket_created", {"ticket_id": ticket_id, "day": day})
    log.info("ticket created")
    return {"id": ticket_id, "day": day}


@app.get("/tickets")
def list_tickets(x_user_id: str | None = Header(default=None)):
    owner = identity(x_user_id)
    return [
        {"id": t["id"], "order_id": t["order_id"], "day": t["day"]}
        for t in tickets.values()
        if t["owner_id"] == owner
    ]


@app.get("/tickets/{ticket_id}")
def get_ticket(ticket_id: int, x_user_id: str | None = Header(default=None)):
    owner = identity(x_user_id)
    ticket = tickets.get(ticket_id)
    if ticket is None or ticket["owner_id"] != owner:
        raise HTTPException(status_code=404)
    return {k: ticket[k] for k in ("id", "name", "email", "order_id", "message", "day")}


@app.post("/admin/analytics")
def daily_report(data: DayInput):
    day = data.day.isoformat()
    matching = [t for t in tickets.values() if t["day"] == day]
    log.info("daily report generated")
    return {
        "day": day,
        "ticket_count": len(matching),
        "distinct_orders": len({t["order_id"] for t in matching}),
    }


@app.get("/my-data")
def my_data(x_user_id: str | None = Header(default=None)):
    owner = identity(x_user_id)
    mine = [t.copy() for t in tickets.values() if t["owner_id"] == owner]
    return {
        "user_id": owner,
        "tickets": mine,
        "shared_with": ["analytics"] if mine else [],
    }
