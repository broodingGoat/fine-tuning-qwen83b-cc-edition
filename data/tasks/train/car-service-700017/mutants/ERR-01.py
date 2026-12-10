import logging

from fastapi import FastAPI, Header, HTTPException
import integrations

app = FastAPI()
log = logging.getLogger("app")
orders = {}
preferences = {}
sent = {}
next_id = 1


def customer(user_id):
    if not user_id:
        raise HTTPException(400, detail="Invalid request")
    return user_id


def checked_order(value, user):
    if type(value) is not int:
        raise HTTPException(400, detail="Invalid request")
    order = orders.get(value)
    if order is None or order["user_id"] != user:
        raise HTTPException(404, detail="Order not found")
    return order


@app.post("/admin/import")
def import_orders(payload: dict):
    global next_id
    rows = payload.get("orders")
    if not isinstance(rows, list):
        raise HTTPException(400, detail="Invalid import row")
    required = ("user_id", "owner_name", "vin", "phone", "job_note")
    for row in rows:
        if not isinstance(row, dict):
            raise HTTPException(400, detail="Invalid import row")
        if any(not isinstance(row.get(key), str) or not row[key].strip()
               for key in required):
            raise HTTPException(
                400, detail=f"Invalid import row for {row.get('owner_name')}"
            )
    ids = []
    for row in rows:
        number = next_id
        next_id += 1
        orders[number] = {"id": number, **{k: row[k] for k in required}}
        ids.append(number)
        log.info("order imported id=%s", number)
    return {"imported": len(ids), "order_ids": ids}


@app.get("/orders")
def list_orders(x_user_id: str | None = Header(default=None)):
    user = customer(x_user_id)
    return {"orders": [
        {k: order[k] for k in ("id", "owner_name", "vin", "job_note")}
        for order in orders.values() if order["user_id"] == user
    ]}


@app.get("/orders/preferences")
def get_preferences(x_user_id: str | None = Header(default=None)):
    return {"partner_offers": preferences.get(customer(x_user_id), False)}


@app.put("/orders/preferences")
def put_preferences(payload: dict, x_user_id: str | None = Header(default=None)):
    user = customer(x_user_id)
    value = payload.get("partner_offers")
    if type(value) is not bool:
        raise HTTPException(400, detail="Invalid request")
    preferences[user] = value
    log.info("offers preference updated")
    return {"partner_offers": value}


@app.post("/orders/offers")
def request_offer(payload: dict, x_user_id: str | None = Header(default=None)):
    user = customer(x_user_id)
    order = checked_order(payload.get("order_id"), user)
    if not preferences.get(user, False):
        return {"shared": False}
    integrations.share_with_partner(
        "parts_offers",
        {"owner_name": order["owner_name"], "vin": order["vin"]},
    )
    sent.setdefault(user, set()).add("parts_offers")
    log.info("quote requested id=%s", order["id"])
    return {"shared": True}


@app.get("/me/data")
def my_data(x_user_id: str | None = Header(default=None)):
    user = customer(x_user_id)
    return {
        "orders": [
            {k: order[k] for k in ("id", "owner_name", "vin", "phone", "job_note")}
            for order in orders.values() if order["user_id"] == user
        ],
        "partner_offers": preferences.get(user, False),
        "sent_to": sorted(sent.get(user, set())),
    }
