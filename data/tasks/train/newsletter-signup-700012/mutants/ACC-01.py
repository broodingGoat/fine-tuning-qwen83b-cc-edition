import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
logger = logging.getLogger("app")
subscriptions = {}
numbers = itertools.count(1)


class SubscriptionInput(BaseModel):
    email: str
    name: str
    interests: list[str]


def caller(x_user_id: str | None):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    return x_user_id


def owned(subscription_id: int, owner: str):
    row = subscriptions.get(subscription_id)
    if row is None or row["owner_id"] != owner:
        raise HTTPException(status_code=404, detail="Subscription not found")
    return row


def detail(row):
    return {field: row[field] for field in ("id", "email", "name", "interests")}


def card(row):
    return {field: row[field] for field in ("id", "name", "interests")}


@app.post("/subscriptions")
def create(payload: SubscriptionInput, x_user_id: str | None = Header(default=None)):
    owner = caller(x_user_id)
    number = next(numbers)
    subscriptions[number] = {"id": number, "owner_id": owner, **payload.model_dump()}
    logger.info("subscription_created id=%s", number)
    return detail(subscriptions[number])


@app.get("/subscriptions")
def search(
    query: str = "",
    interest: str = "",
    x_user_id: str | None = Header(default=None),
):
    owner = caller(x_user_id)
    query_text = query.casefold()
    topic = interest.casefold()
    items = [
        card(row)
        for row in subscriptions.values()
        if row["owner_id"] == owner
        and (not query_text or query_text in row["name"].casefold()
             or query_text in row["email"].casefold())
        and (not topic or any(topic == value.casefold() for value in row["interests"]))
    ]
    integrations.track("subscription_search", {"matches": len(items)})
    logger.info("subscription_search matches=%s", len(items))
    return {"items": items, "count": len(items)}


@app.get("/subscriptions/{subscription_id}")
def get_subscription(
    subscription_id: int, x_user_id: str | None = Header(default=None)
):
    caller(x_user_id)
    row = subscriptions.get(subscription_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Subscription not found")
    return detail(row)


@app.patch("/subscriptions/{subscription_id}")
def update(
    subscription_id: int,
    payload: SubscriptionInput,
    x_user_id: str | None = Header(default=None),
):
    row = owned(subscription_id, caller(x_user_id))
    row.update(payload.model_dump())
    logger.info("subscription_updated id=%s", subscription_id)
    return detail(row)


@app.delete("/subscriptions/{subscription_id}")
def delete(subscription_id: int, x_user_id: str | None = Header(default=None)):
    owned(subscription_id, caller(x_user_id))
    del subscriptions[subscription_id]
    logger.info("subscription_deleted id=%s", subscription_id)
    return {"deleted": True}
