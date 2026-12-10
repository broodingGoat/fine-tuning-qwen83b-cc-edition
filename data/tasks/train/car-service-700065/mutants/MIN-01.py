import logging
from typing import Literal

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
orders = {}
preferences = {}
next_order_id = 1


class NewOrder(BaseModel):
    owner_name: str
    vin: str
    phone: str
    email: str
    service_summary: str


class StatusChange(BaseModel):
    status: Literal["received", "in_progress", "ready"]


class OfferPreference(BaseModel):
    email_offers: bool


def owned_order(order_id: int, user_id: str):
    order = orders.get(order_id)
    if order is None or order["user_id"] != user_id:
        raise HTTPException(status_code=404, detail="Order not found")
    return order


def existing_order(order_id: int):
    order = orders.get(order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")
    return order


@app.post("/orders")
def create_order(data: NewOrder, user_id: str = Header(alias="X-User-Id")):
    global next_order_id
    order_id = next_order_id
    next_order_id += 1
    orders[order_id] = {
        "user_id": user_id,
        **data.model_dump(),
        "status": "received",
    }
    log.info("order_created id=%s", order_id)
    return {"order_id": order_id, "status": "received"}


@app.get("/orders/{order_id}")
def order_detail(order_id: int, user_id: str = Header(alias="X-User-Id")):
    order = owned_order(order_id, user_id)
    return {
        "order_id": order_id,
        "owner_name": order["owner_name"],
        "vin": order["vin"],
        "phone": order["phone"],
        "email": order["email"],
        "service_summary": order["service_summary"],
        "status": order["status"],
    }


@app.get("/orders/{order_id}/status")
def order_status(order_id: int, user_id: str = Header(alias="X-User-Id")):
    order = owned_order(order_id, user_id)
    return {
        "order_id": order_id,
        "status": order["status"],
        "vin": order["vin"],
        "phone": order["phone"],
    }


@app.post("/admin/orders/{order_id}/status")
def change_status(order_id: int, data: StatusChange):
    order = existing_order(order_id)
    order["status"] = data.status
    log.info("order_status_changed id=%s", order_id)
    return {"order_id": order_id, "status": order["status"]}


@app.post("/orders/{order_id}/email-update")
def email_update(order_id: int, user_id: str = Header(alias="X-User-Id")):
    order = owned_order(order_id, user_id)
    integrations.send_email(
        order["email"],
        "Repair order update",
        f"Repair order {order_id} is {order['status']}.",
    )
    log.info("order_update_emailed id=%s", order_id)
    return {"order_id": order_id, "status": order["status"], "email_sent": True}


@app.get("/notification-preferences")
def get_preferences(user_id: str = Header(alias="X-User-Id")):
    return {"email_offers": preferences.get(user_id, False)}


@app.put("/notification-preferences")
def set_preferences(
    data: OfferPreference, user_id: str = Header(alias="X-User-Id")
):
    preferences[user_id] = data.email_offers
    log.info("offer_preference_changed")
    return {"email_offers": preferences[user_id]}


@app.post("/admin/email-offers")
def email_offers():
    latest = {}
    for order_id, order in orders.items():
        latest[order["user_id"]] = order_id

    sent = 0
    for user_id, order_id in latest.items():
        if preferences.get(user_id, False):
            integrations.send_email(
                orders[order_id]["email"],
                "Seasonal service offers",
                "Ask us about seasonal service offers.",
            )
            sent += 1
    log.info("offer_mailing_completed count=%s", sent)
    return {"sent": sent}
