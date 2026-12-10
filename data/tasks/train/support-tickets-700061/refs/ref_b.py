import logging
from datetime import date
from itertools import count

import integrations
from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
ids = count(1)
entries = []
deliveries = {}


class NewTicket(BaseModel):
    name: str
    email: str
    order_id: str
    message: str
    day: date


class ReportRequest(BaseModel):
    day: date


@app.exception_handler(RequestValidationError)
async def validation_error(request, error):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


@app.exception_handler(HTTPException)
async def known_error(request, error):
    return JSONResponse({"detail": "Request failed"}, status_code=error.status_code)


@app.exception_handler(Exception)
async def server_error(request, error):
    logger.error("request failed")
    return JSONResponse({"detail": "Request failed"}, status_code=500)


def owner_from_header(value):
    if value is None or value == "":
        raise HTTPException(status_code=401)
    return value


def owned_entries(owner):
    return [entry for entry in entries if entry["owner_id"] == owner]


@app.post("/tickets")
def add_ticket(body: NewTicket, x_user_id: str | None = Header(default=None)):
    owner = owner_from_header(x_user_id)
    number = next(ids)
    entry = body.model_dump() if hasattr(body, "model_dump") else body.dict()
    entry["day"] = body.day.isoformat()
    entry.update(id=number, owner_id=owner)
    entries.append(entry)
    integrations.track(
        "ticket_created", {"ticket_id": number, "day": entry["day"]}
    )
    deliveries[number] = {"analytics"}
    logger.info("ticket created")
    return {"id": number, "day": entry["day"]}


@app.get("/tickets")
def ticket_index(x_user_id: str | None = Header(default=None)):
    owner = owner_from_header(x_user_id)
    return [
        {field: entry[field] for field in ("id", "order_id", "day")}
        for entry in owned_entries(owner)
    ]


@app.get("/tickets/{ticket_id}")
def ticket_view(ticket_id: int, x_user_id: str | None = Header(default=None)):
    owner = owner_from_header(x_user_id)
    entry = next(
        (e for e in entries if e["id"] == ticket_id and e["owner_id"] == owner),
        None,
    )
    if entry is None:
        raise HTTPException(status_code=404)
    return {
        field: entry[field]
        for field in ("id", "name", "email", "order_id", "message", "day")
    }


@app.post("/admin/analytics")
def analytics(body: ReportRequest):
    target = body.day.isoformat()
    selected = [e for e in entries if e["day"] == target]
    logger.info("daily report generated")
    return {
        "day": target,
        "ticket_count": len(selected),
        "distinct_orders": len(set(e["order_id"] for e in selected)),
    }


@app.get("/my-data")
def data_inventory(x_user_id: str | None = Header(default=None)):
    owner = owner_from_header(x_user_id)
    mine = owned_entries(owner)
    destinations = sorted(
        set().union(*(deliveries.get(e["id"], set()) for e in mine))
    ) if mine else []
    return {
        "user_id": owner,
        "tickets": [e.copy() for e in mine],
        "shared_with": destinations,
    }
