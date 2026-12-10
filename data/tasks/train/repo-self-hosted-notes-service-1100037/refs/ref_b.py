import hashlib
import logging
import os
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
MESSAGE = "Request could not be completed"


class AccountRequest(BaseModel):
    user_id: str
    password: str
    recovery_email: str


class OpenRequest(BaseModel):
    password: str
    device_label: str


class RenameRequest(BaseModel):
    device_label: str


class ChangeRequest(BaseModel):
    current_password: str
    new_password: str


@dataclass
class Account:
    recovery_email: str
    salt: bytes
    password_hash: bytes

    @classmethod
    def new(cls, email, password):
        salt = os.urandom(16)
        return cls(email, salt, cls.hash_password(password, salt))

    @staticmethod
    def hash_password(password, salt):
        return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 120000)

    def matches(self, password):
        return self.hash_password(password, self.salt) == self.password_hash

    def change(self, password):
        self.salt = os.urandom(16)
        self.password_hash = self.hash_password(password, self.salt)


@dataclass
class Device:
    number: int
    owner: str
    label: str

    def response(self):
        return {
            "session_id": self.number,
            "device_label": self.label,
            "active": True,
        }


class Store:
    def __init__(self):
        self.accounts = {}
        self.devices = {}
        self.sequence = 0

    def account(self, user_id):
        account = self.accounts.get(user_id)
        if account is None:
            abort(404)
        return account

    def device(self, user_id, number):
        self.account(user_id)
        device = self.devices.get(number)
        if device is None or device.owner != user_id:
            abort(404)
        return device

    def open(self, user_id, label):
        self.sequence += 1
        device = Device(self.sequence, user_id, label)
        self.devices[device.number] = device
        return device

    def close_all(self, user_id):
        self.devices = {
            number: device
            for number, device in self.devices.items()
            if device.owner != user_id
        }


store = Store()


def abort(code):
    raise HTTPException(status_code=code, detail=MESSAGE)


@app.exception_handler(RequestValidationError)
async def handle_validation(request, exc):
    return JSONResponse(status_code=422, content={"detail": MESSAGE})


@app.post("/admin/accounts")
def provision(request: AccountRequest):
    if request.user_id in store.accounts:
        abort(409)
    store.accounts[request.user_id] = Account.new(
        request.recovery_email, request.password
    )
    logger.info("account created")
    return {"created": True}


@app.post("/sessions")
def open_device(
    request: OpenRequest, user_id: str = Header(alias="X-User-Id")
):
    account = store.accounts.get(user_id)
    if account is None or not account.matches(request.password):
        abort(401)
    device = store.open(user_id, request.device_label)
    logger.info("device session opened")
    return device.response()


@app.get("/sessions")
def devices(user_id: str = Header(alias="X-User-Id")):
    store.account(user_id)
    return {
        "sessions": [
            device.response()
            for device in store.devices.values()
            if device.owner == user_id
        ]
    }


@app.get("/sessions/{session_id}")
def device(session_id: int, user_id: str = Header(alias="X-User-Id")):
    return store.device(user_id, session_id).response()


@app.patch("/sessions/{session_id}")
def label_device(
    session_id: int,
    request: RenameRequest,
    user_id: str = Header(alias="X-User-Id"),
):
    found = store.device(user_id, session_id)
    found.label = request.device_label
    logger.info("device session renamed")
    return found.response()


@app.delete("/sessions/{session_id}")
def close_device(session_id: int, user_id: str = Header(alias="X-User-Id")):
    store.device(user_id, session_id)
    del store.devices[session_id]
    logger.info("device session revoked")
    return {"revoked": True}


@app.post("/account/password")
def replace_password(
    request: ChangeRequest, user_id: str = Header(alias="X-User-Id")
):
    account = store.accounts.get(user_id)
    if account is None or not account.matches(request.current_password):
        abort(401)
    account.change(request.new_password)
    store.close_all(user_id)
    logger.info("account password changed; device sessions closed")
    return {"changed": True}
