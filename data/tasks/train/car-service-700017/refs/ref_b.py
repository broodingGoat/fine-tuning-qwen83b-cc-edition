import logging

from fastapi import FastAPI, Header, HTTPException
import integrations

app = FastAPI()
logger = logging.getLogger("app")


class Shop:
    def __init__(self):
        self.records = []
        self.choices = {}
        self.deliveries = []

    def for_user(self, user):
        return [r for r in self.records if r["user_id"] == user]

    def find(self, user, number):
        for record in self.for_user(user):
            if record["id"] == number:
                return record
        raise HTTPException(status_code=404, detail="Order not found")


shop = Shop()
FIELDS = ("user_id", "owner_name", "vin", "phone", "job_note")


def caller(value):
    if not value:
        raise HTTPException(status_code=400, detail="Invalid request")
    return value


def display(record):
    return {key: record[key] for key in ("id", "owner_name", "vin", "job_note")}


def complete(record):
    return {key: record[key] for key in
            ("id", "owner_name", "vin", "phone", "job_note")}


@app.post("/admin/import")
def load(body: dict):
    batch = body.get("orders")
    if not isinstance(batch, list):
        raise HTTPException(400, "Invalid import row")
    if any(not isinstance(item, dict) or any(
        not isinstance(item.get(field), str) or not item[field].strip()
        for field in FIELDS
    ) for item in batch):
        raise HTTPException(400, "Invalid import row")
    ids = []
    for item in batch:
        number = len(shop.records) + 1
        shop.records.append(dict(id=number, **{field: item[field] for field in FIELDS}))
        ids.append(number)
        logger.info("order imported id=%d", number)
    return dict(imported=len(ids), order_ids=ids)


@app.get("/orders")
def orders(x_user_id: str | None = Header(None)):
    return {"orders": list(map(display, shop.for_user(caller(x_user_id))))}


@app.get("/orders/preferences")
def read_choice(x_user_id: str | None = Header(None)):
    return {"partner_offers": shop.choices.get(caller(x_user_id), False)}


@app.put("/orders/preferences")
def set_choice(body: dict, x_user_id: str | None = Header(None)):
    user = caller(x_user_id)
    choice = body.get("partner_offers")
    if not isinstance(choice, bool):
        raise HTTPException(400, "Invalid request")
    shop.choices[user] = choice
    logger.info("offers preference updated")
    return {"partner_offers": choice}


@app.post("/orders/offers")
def quote(body: dict, x_user_id: str | None = Header(None)):
    user = caller(x_user_id)
    number = body.get("order_id")
    if type(number) is not int:
        raise HTTPException(400, "Invalid request")
    record = shop.find(user, number)
    if not shop.choices.get(user, False):
        return {"shared": False}
    integrations.share_with_partner("parts_offers", {
        "owner_name": record["owner_name"], "vin": record["vin"]
    })
    shop.deliveries.append((user, "parts_offers"))
    logger.info("quote requested id=%d", number)
    return {"shared": True}


@app.get("/me/data")
def summary(x_user_id: str | None = Header(None)):
    user = caller(x_user_id)
    return {
        "orders": [complete(r) for r in shop.for_user(user)],
        "partner_offers": shop.choices.get(user, False),
        "sent_to": sorted({partner for recipient, partner in shop.deliveries
                           if recipient == user}),
    }
