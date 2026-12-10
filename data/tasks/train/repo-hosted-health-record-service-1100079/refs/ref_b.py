import itertools
import logging
from dataclasses import dataclass
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
events = logging.getLogger("app")
numbers = itertools.count(1)
history = []


class NewConnection(BaseModel):
    network_address: str
    connected_at: str
    device_label: str
    support_email: str
    support_phone: str
    birth_date: str
    clinic_record_number: str
    support_note: str


class EndConnection(BaseModel):
    disconnected_at: str


@dataclass
class Connection:
    connection_id: int
    owner: str
    registration: NewConnection
    disconnected_at: Optional[str] = None

    def detail(self):
        return {
            "connection_id": self.connection_id,
            "network_address": self.registration.network_address,
            "connected_at": self.registration.connected_at,
            "disconnected_at": self.disconnected_at,
            "device_label": self.registration.device_label,
        }

    def list_item(self):
        view = self.detail()
        del view["disconnected_at"]
        return view


def find_for_user(number, owner):
    for record in history:
        if record.connection_id == number and record.owner == owner:
            return record
    raise HTTPException(404, "Connection unavailable")


@app.post("/connections")
def register(
    payload: NewConnection, caller: str = Header(alias="X-User-Id")
):
    record = Connection(next(numbers), caller, payload)
    history.append(record)
    events.info("Registered connection %d", record.connection_id)
    return {
        "connection_id": record.connection_id,
        "connected_at": payload.connected_at,
    }


@app.get("/connections")
def activity_list(caller: str = Header(alias="X-User-Id")):
    items = [record.list_item() for record in history if record.owner == caller]
    events.info("Listed connection activity")
    return {"connections": items}


@app.get("/connections/{connection_id}")
def activity_detail(
    connection_id: int, caller: str = Header(alias="X-User-Id")
):
    record = find_for_user(connection_id, caller)
    events.info("Viewed connection %d", connection_id)
    return record.detail()


@app.patch("/connections/{connection_id}/close")
def end(
    connection_id: int,
    payload: EndConnection,
    caller: str = Header(alias="X-User-Id"),
):
    record = find_for_user(connection_id, caller)
    record.disconnected_at = payload.disconnected_at
    events.info("Ended connection %d", connection_id)
    return record.detail()


@app.get("/admin/connections/summary")
def counts():
    events.info("Viewed connection counts")
    return {
        "total": len(history),
        "open": sum(record.disconnected_at is None for record in history),
    }
