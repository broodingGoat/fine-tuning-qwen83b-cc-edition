import logging
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import count

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")


class ReceiptInput(BaseModel):
    rider_name: str
    pickup: str
    dropoff: str
    email: str
    created_on: date


class DeliveryInput(BaseModel):
    sent_on: date


class JobInput(BaseModel):
    today: date


@dataclass
class Trip:
    number: int
    rider: str
    name: str
    start: str
    finish: str
    address: str
    created: date

    def display(self):
        return {
            "id": self.number,
            "rider_name": self.name,
            "pickup": self.start,
            "dropoff": self.finish,
            "email": self.address,
            "created_on": self.created.isoformat(),
        }


@dataclass
class Dispatch:
    trip_number: int
    rider: str
    address: str
    day: date

    def display(self):
        return {
            "receipt_id": self.trip_number,
            "service": "email",
            "destination": self.address,
            "sent_on": self.day.isoformat(),
        }


class Store:
    def __init__(self):
        self.numbers = count(1)
        self.trips = {}
        self.dispatches = []

    def erase(self, numbers):
        targets = set(numbers)
        for number in targets:
            del self.trips[number]
        self.dispatches = [
            dispatch for dispatch in self.dispatches
            if dispatch.trip_number not in targets
        ]


store = Store()


def current_rider(x_user_id):
    if not x_user_id:
        raise HTTPException(401, "Sign in required")
    return x_user_id


def find(number, rider):
    trip = store.trips.get(number)
    if trip is None or trip.rider != rider:
        raise HTTPException(404, "Receipt not found")
    return trip


@app.post("/receipts")
def add_receipt(data: ReceiptInput, x_user_id: str | None = Header(None)):
    rider = current_rider(x_user_id)
    number = next(store.numbers)
    store.trips[number] = Trip(
        number, rider, data.rider_name, data.pickup, data.dropoff,
        data.email, data.created_on,
    )
    logger.info("created receipt %s", number)
    return {"id": number}


@app.get("/receipts/{receipt_id}")
def view_receipt(receipt_id: int, x_user_id: str | None = Header(None)):
    return find(receipt_id, current_rider(x_user_id)).display()


@app.post("/receipts/{receipt_id}/send")
def dispatch_receipt(
    receipt_id: int, data: DeliveryInput, x_user_id: str | None = Header(None)
):
    trip = find(receipt_id, current_rider(x_user_id))
    integrations.send_email(
        trip.address,
        "Trip receipt",
        f"{trip.name}\nPickup: {trip.start}\nDropoff: {trip.finish}",
    )
    store.dispatches.append(
        Dispatch(trip.number, trip.rider, trip.address, data.sent_on)
    )
    logger.info("dispatched receipt %s", trip.number)
    return {"id": trip.number, "sent": True}


@app.get("/me/data")
def rider_data(x_user_id: str | None = Header(None)):
    rider = current_rider(x_user_id)
    return {
        "receipts": [
            trip.display() for trip in store.trips.values() if trip.rider == rider
        ],
        "deliveries": [
            dispatch.display() for dispatch in store.dispatches
            if dispatch.rider == rider
        ],
    }


@app.delete("/receipts/{receipt_id}")
def discard_receipt(receipt_id: int, x_user_id: str | None = Header(None)):
    find(receipt_id, current_rider(x_user_id))
    store.erase([receipt_id])
    logger.info("discarded receipt %s", receipt_id)
    return {"deleted": True}


@app.post("/admin/retention/run")
def retention_job(data: JobInput):
    cutoff = data.today - timedelta(days=30)
    expired = [
        number for number, trip in store.trips.items()
        if trip.created < cutoff
    ]
    store.erase(expired)
    logger.info("retention removed %s receipts", len(expired))
    return {"removed_count": len(expired)}
