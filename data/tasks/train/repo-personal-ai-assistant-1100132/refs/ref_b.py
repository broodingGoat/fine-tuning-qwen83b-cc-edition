import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
events = logging.getLogger("app")


class CreateInput(BaseModel):
    connected_account_name: str
    account_email: str
    provider: str


class EditInput(BaseModel):
    connected_account_name: str
    account_email: str


@dataclass
class Connection:
    id: int
    owner: str
    name: str
    email: str
    provider: str
    status: str = "connected"

    def card(self):
        return {
            "id": self.id,
            "connected_account_name": self.name,
            "status": self.status,
        }

    def full(self):
        return {
            **self.card(),
            "account_email": self.email,
            "provider": self.provider,
        }


class Store:
    def __init__(self):
        self.items = {}
        self.sequence = 0

    def create(self, owner, data):
        self.sequence += 1
        connection = Connection(
            self.sequence,
            owner,
            data.connected_account_name,
            data.account_email,
            data.provider,
        )
        self.items[connection.id] = connection
        return connection

    def for_user(self, owner, connection_id):
        connection = self.items.get(connection_id)
        if connection is None or connection.owner != owner:
            raise HTTPException(404, "Connection not found")
        return connection


store = Store()


@app.post("/connections")
def create(payload: CreateInput, x_user_id: str = Header(...)):
    connection = store.create(x_user_id, payload)
    events.info("connection created")
    return connection.card()


@app.get("/connections")
def index(x_user_id: str = Header(...)):
    events.info("connections listed")
    return {
        "connections": [
            item.card() for item in store.items.values() if item.owner == x_user_id
        ]
    }


@app.get("/connections/{connection_id}")
def show(connection_id: int, x_user_id: str = Header(...)):
    connection = store.for_user(x_user_id, connection_id)
    events.info("connection viewed")
    return connection.full()


@app.patch("/connections/{connection_id}")
def edit(connection_id: int, payload: EditInput, x_user_id: str = Header(...)):
    connection = store.for_user(x_user_id, connection_id)
    connection.name = payload.connected_account_name
    connection.email = payload.account_email
    events.info("connection updated")
    return connection.full()
