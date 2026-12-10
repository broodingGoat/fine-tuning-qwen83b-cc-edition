import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
connections = {}
next_id = 1


class NewConnection(BaseModel):
    connected_account_name: str
    account_email: str
    provider: str


class ConnectionChanges(BaseModel):
    connected_account_name: str
    account_email: str


def owned(connection_id: int, user_id: str):
    row = connections.get(connection_id)
    if row is None or row["owner_id"] != user_id:
        raise HTTPException(status_code=404, detail="Connection not found")
    return row


def summary(row):
    return {
        "id": row["id"],
        "connected_account_name": row["connected_account_name"],
        "status": row["status"],
    }


def detail(row):
    return {
        **summary(row),
        "account_email": row["account_email"],
        "provider": row["provider"],
    }


@app.post("/connections")
def add_connection(data: NewConnection, x_user_id: str = Header(...)):
    global next_id
    connection_id = next_id
    next_id += 1
    row = {
        "id": connection_id,
        "owner_id": x_user_id,
        "connected_account_name": data.connected_account_name,
        "account_email": data.account_email,
        "provider": data.provider,
        "status": "connected",
    }
    connections[connection_id] = row
    logger.info("connection created")
    return summary(row)


@app.get("/connections")
def list_connections(x_user_id: str = Header(...)):
    logger.info("connections listed")
    return {
        "connections": [
            summary(row)
            for row in connections.values()
            if row["owner_id"] == x_user_id
        ]
    }


@app.get("/connections/{connection_id}")
def get_connection(connection_id: int, x_user_id: str = Header(...)):
    row = connections.get(connection_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Connection not found")
    logger.info("connection viewed")
    return detail(row)


@app.patch("/connections/{connection_id}")
def change_connection(
    connection_id: int, data: ConnectionChanges, x_user_id: str = Header(...)
):
    row = owned(connection_id, x_user_id)
    row["connected_account_name"] = data.connected_account_name
    row["account_email"] = data.account_email
    logger.info("connection updated")
    return detail(row)
