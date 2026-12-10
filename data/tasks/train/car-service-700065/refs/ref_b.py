import logging
from dataclasses import dataclass
from itertools import count
from typing import Literal

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from integrations import send_email


app = FastAPI()
logger = logging.getLogger("app")
numbers = count(1)
repair_orders = []
offer_settings = {}


@dataclass
class RepairOrder:
    order_id: int
    user_id: str
    owner_name: str
    vin: str
    phone: str
    email: str
    service_summary: str
    status: str = "received"


class Intake(BaseModel):
    owner_name: str
    vin: str
    phone: str
    email: str
    service_summary: str


class Progress(BaseModel):
    status: Literal["received", "in_progress", "ready"]


class MailSetting(BaseModel):
    email_offers: bool


def find_order(order_id, user_id=None):
    for item in repair_orders:
        if item.order_id == order_id and (
            user_id is None or item.user_id == user_id
        ):
            return item
    raise HTTPException(404, "Order not found")


def summary(item):
    return {"order_id": item.order_id, "status": item.status}


@app.post("/orders")
def intake(data: Intake, user: str = Header(alias="X-User-Id")):
    item = RepairOrder(next(numbers), user, **data.model_dump())
    repair_orders.append(item)
    logger.info("created repair order %s", item.order_id)
    return summary(item)


@app.get("/orders/{order_id}")
def details(order_id: int, user: str = Header(alias="X-User-Id")):
    item = find_order(order_id, user)
    return {
        "order_id": item.order_id,
        "owner_name": item.owner_name,
        "vin": item.vin,
        "phone": item.phone,
        "email": item.email,
        "service_summary": item.service_summary,
        "status": item.status,
    }


@app.get("/orders/{order_id}/status")
def compact_status(order_id: int, user: str = Header(alias="X-User-Id")):
    return summary(find_order(order_id, user))


@app.post("/admin/orders/{order_id}/status")
def staff_progress(order_id: int, data: Progress):
    item = find_order(order_id)
    item.status = data.status
    logger.info("changed repair order %s", order_id)
    return summary(item)


@app.post("/orders/{order_id}/email-update")
def notify_customer(order_id: int, user: str = Header(alias="X-User-Id")):
    item = find_order(order_id, user)
    send_email(
        item.email,
        "Repair order update",
        f"Repair order {item.order_id} is {item.status}.",
    )
    logger.info("emailed repair order update %s", item.order_id)
    return {**summary(item), "email_sent": True}


@app.get("/notification-preferences")
def read_mail_setting(user: str = Header(alias="X-User-Id")):
    return {"email_offers": offer_settings.get(user, False)}


@app.put("/notification-preferences")
def save_mail_setting(
    data: MailSetting, user: str = Header(alias="X-User-Id")
):
    offer_settings[user] = data.email_offers
    logger.info("changed offer email setting")
    return {"email_offers": offer_settings[user]}


@app.post("/admin/email-offers")
def seasonal_mailing():
    newest_by_user = {}
    for item in repair_orders:
        newest_by_user[item.user_id] = item

    sent = 0
    for user, item in newest_by_user.items():
        if not offer_settings.get(user, False):
            continue
        send_email(
            item.email,
            "Seasonal service offers",
            "Ask us about seasonal service offers.",
        )
        sent += 1
    logger.info("completed seasonal mailing count=%s", sent)
    return {"sent": sent}
