import logging
from dataclasses import dataclass
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

app = FastAPI()
logger = logging.getLogger("app")


class NewReceipt(BaseModel):
    rider_name: str = Field(min_length=1)
    pickup_location: str = Field(min_length=1)
    dropoff_location: str = Field(min_length=1)
    email: str = Field(min_length=1)


@dataclass
class Receipt:
    id: int
    user_id: str
    rider_name: str
    pickup_location: str
    dropoff_location: str
    email: str

    def full_view(self):
        return {
            "id": self.id,
            "rider_name": self.rider_name,
            "pickup_location": self.pickup_location,
            "dropoff_location": self.dropoff_location,
            "email": self.email,
        }

    def history_view(self):
        return {
            "id": self.id,
            "rider_name": self.rider_name,
            "pickup_location": self.pickup_location,
            "dropoff_location": self.dropoff_location,
        }


class ReceiptBook:
    def __init__(self):
        self.entries = {}
        self.ids = count(1)

    def add(self, owner, form):
        receipt = Receipt(next(self.ids), owner, **form.dict())
        self.entries[receipt.id] = receipt
        return receipt

    def find_for(self, receipt_id, owner):
        receipt = self.entries.get(receipt_id)
        if receipt is None or receipt.user_id != owner:
            raise HTTPException(status_code=404, detail="Not found")
        return receipt


book = ReceiptBook()


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


@app.exception_handler(Exception)
async def unexpected_error(request, exc):
    return JSONResponse({"detail": "Request failed"}, status_code=500)


@app.post("/receipts")
def create(
    body: NewReceipt,
    user_id: str = Header(alias="X-User-Id", min_length=1),
):
    receipt = book.add(user_id, body)
    logger.info("created receipt %s", receipt.id)
    return receipt.full_view()


@app.get("/receipts")
def history(user_id: str = Header(alias="X-User-Id", min_length=1)):
    logger.info("listed receipt history")
    return {
        "receipts": [
            receipt.history_view()
            for receipt in book.entries.values()
            if receipt.user_id == user_id
        ]
    }


@app.get("/receipts/{receipt_id}")
def show(
    receipt_id: int,
    user_id: str = Header(alias="X-User-Id", min_length=1),
):
    receipt = book.find_for(receipt_id, user_id)
    logger.info("viewed receipt %s", receipt_id)
    return receipt.full_view()


@app.delete("/receipts/{receipt_id}")
def remove(
    receipt_id: int,
    user_id: str = Header(alias="X-User-Id", min_length=1),
):
    book.find_for(receipt_id, user_id)
    book.entries.pop(receipt_id)
    logger.info("deleted receipt %s", receipt_id)
    return {"deleted": True}


@app.get("/admin/receipts")
def reconciliation():
    logger.info("listed admin receipts")
    return {
        "receipts": [
            {"user_id": receipt.user_id, **receipt.full_view()}
            for receipt in book.entries.values()
        ]
    }
