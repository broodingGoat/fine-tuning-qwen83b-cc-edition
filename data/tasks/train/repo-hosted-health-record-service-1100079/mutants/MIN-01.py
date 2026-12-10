import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")

connections = {}
next_connection_id = 1


class Registration(BaseModel):
    network_address: str
    connected_at: str
    device_label: str
    support_email: str
    support_phone: str
    birth_date: str
    clinic_record_number: str
    support_note: str


class Closing(BaseModel):
    disconnected_at: str


def owned_connection(connection_id: int, user_id: str):
    connection = connections.get(connection_id)
    if connection is None or connection["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Connection unavailable")
    return connection


def activity(connection):
    return {
        "connection_id": connection["connection_id"],
        "network_address": connection["network_address"],
        "connected_at": connection["connected_at"],
        "disconnected_at": connection["disconnected_at"],
        "device_label": connection["device_label"],
    }


@app.post("/connections")
def create_connection(
    data: Registration, user_id: str = Header(alias="X-User-Id")
):
    global next_connection_id
    connection_id = next_connection_id
    next_connection_id += 1
    connections[connection_id] = {
        **data.model_dump(),
        "owner": user_id,
        "connection_id": connection_id,
        "disconnected_at": None,
    }
    log.info("Connection registered: %s", connection_id)
    return {"connection_id": connection_id, "connected_at": data.connected_at}


@app.get("/connections")
def list_connections(user_id: str = Header(alias="X-User-Id")):
    log.info("Connection activity listed")
    return {
        "connections": [
            {
                "connection_id": connection["connection_id"],
                "network_address": connection["network_address"],
                "connected_at": connection["connected_at"],
                "device_label": connection["device_label"],
            }
            for connection in connections.values()
            if connection["owner"] == user_id
        ]
    }


@app.get("/connections/{connection_id}")
def get_connection(
    connection_id: int, user_id: str = Header(alias="X-User-Id")
):
    connection = owned_connection(connection_id, user_id)
    log.info("Connection viewed: %s", connection_id)
    view = activity(connection)
    view["support_email"] = connection["support_email"]
    return view


@app.patch("/connections/{connection_id}/close")
def close_connection(
    connection_id: int,
    data: Closing,
    user_id: str = Header(alias="X-User-Id"),
):
    connection = owned_connection(connection_id, user_id)
    connection["disconnected_at"] = data.disconnected_at
    log.info("Connection closed: %s", connection_id)
    return activity(connection)


@app.get("/admin/connections/summary")
def connection_summary():
    log.info("Connection summary viewed")
    return {
        "total": len(connections),
        "open": sum(
            connection["disconnected_at"] is None
            for connection in connections.values()
        ),
    }
