import itertools
import logging
from dataclasses import dataclass, field

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from integrations import share_with_partner

app = FastAPI()
logger = logging.getLogger("app")


class Signup(BaseModel):
    name: str
    address: str
    phone: str
    card_last4: str


class Preference(BaseModel):
    offers_enabled: bool


class MealOrder(BaseModel):
    restaurant: str
    meal: str


@dataclass
class Delivery:
    order_id: int
    restaurant: str
    meal: str


@dataclass
class Customer:
    name: str
    address: str
    phone: str
    card_last4: str
    offers_enabled: bool = False
    deliveries: list[Delivery] = field(default_factory=list)


customers: dict[str, Customer] = {}
numbers = itertools.count(1)


def find_customer(user_id: str) -> Customer:
    customer = customers.get(user_id)
    if customer is None:
        raise HTTPException(404, "Not found")
    return customer


def find_delivery(user_id: str, order_id: int) -> tuple[Customer, Delivery]:
    customer = find_customer(user_id)
    delivery = next(
        (item for item in customer.deliveries if item.order_id == order_id),
        None,
    )
    if delivery is None:
        raise HTTPException(404, "Not found")
    return customer, delivery


def account_view(customer: Customer):
    return {
        "name": customer.name,
        "address": customer.address,
        "phone": customer.phone,
        "card_last4": customer.card_last4,
        "offers_enabled": customer.offers_enabled,
    }


def order_view(delivery: Delivery):
    return {
        "order_id": delivery.order_id,
        "restaurant": delivery.restaurant,
        "meal": delivery.meal,
    }


@app.post("/account")
def signup(body: Signup, user_id: str = Header(..., alias="X-User-Id")):
    if user_id in customers:
        raise HTTPException(409, "Account already exists")
    customer = Customer(**body.model_dump())
    customers[user_id] = customer
    logger.info("account created")
    return account_view(customer)


@app.get("/account")
def account(user_id: str = Header(..., alias="X-User-Id")):
    return account_view(find_customer(user_id))


@app.get("/account/offers")
def offers(user_id: str = Header(..., alias="X-User-Id")):
    return {"offers_enabled": find_customer(user_id).offers_enabled}


@app.put("/account/offers")
def change_offers(body: Preference, user_id: str = Header(..., alias="X-User-Id")):
    customer = find_customer(user_id)
    customer.offers_enabled = body.offers_enabled
    logger.info("offer setting changed")
    return {"offers_enabled": customer.offers_enabled}


@app.post("/orders")
def place_order(body: MealOrder, user_id: str = Header(..., alias="X-User-Id")):
    customer = find_customer(user_id)
    delivery = Delivery(order_id=next(numbers), **body.model_dump())
    customer.deliveries.append(delivery)
    logger.info("order created")
    return order_view(delivery)


@app.get("/orders/{order_id}")
def order(order_id: int, user_id: str = Header(..., alias="X-User-Id")):
    _, delivery = find_delivery(user_id, order_id)
    return order_view(delivery)


@app.delete("/orders/{order_id}")
def remove_order(order_id: int, user_id: str = Header(..., alias="X-User-Id")):
    customer, delivery = find_delivery(user_id, order_id)
    customer.deliveries.remove(delivery)
    logger.info("order deleted")
    return {"deleted": True}


@app.post("/orders/{order_id}/offer")
def send_offer(order_id: int, user_id: str = Header(..., alias="X-User-Id")):
    customer, delivery = find_delivery(user_id, order_id)
    if not customer.offers_enabled:
        logger.info("offer request skipped")
        return {"sent": False}
    share_with_partner(
        "restaurant-offers",
        {
            "name": customer.name,
            "address": customer.address,
            "restaurant": delivery.restaurant,
        },
    )
    logger.info("offer requested")
    return {"sent": True}


@app.delete("/account")
def close_account(user_id: str = Header(..., alias="X-User-Id")):
    find_customer(user_id)
    del customers[user_id]
    logger.info("account deleted")
    return {"deleted": True}
