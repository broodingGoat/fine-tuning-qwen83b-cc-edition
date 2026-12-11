import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

from integrations import send_email

app = FastAPI()
logger = logging.getLogger("app")


class Store:
    def __init__(self):
        self.items = {}
        self.choices = {}
        self.sequence = 0

    def add(self, owner, values):
        self.sequence += 1
        self.items[self.sequence] = {"owner": owner, "details": values, "sent": False}
        return self.sequence

    def find(self, owner, number):
        item = self.items.get(number)
        if item is None or item["owner"] != owner:
            return None
        return item

    def latest(self, owner):
        numbers = [n for n, item in self.items.items() if item["owner"] == owner]
        return self.items[max(numbers)] if numbers else None


store = Store()


def fail(status, text):
    return JSONResponse({"error": text}, status_code=status)


async def payload(request):
    try:
        data = await request.json()
        if isinstance(data, dict):
            return data
    except (ValueError, UnicodeDecodeError):
        pass
    return None


@app.post("/receipts")
async def add(request: Request, x_user_id: str | None = Header(None)):
    data = await payload(request)
    names = ("rider_name", "pickup", "dropoff", "email", "fare_class")
    if not x_user_id or data is None or any(type(data.get(k)) is not str for k in names):
        return fail(422, "invalid input")
    if data["fare_class"] not in {"standard", "business"}:
        return fail(400, "fare_class must be one of: standard, business")
    number = store.add(x_user_id, {k: data[k] for k in names})
    logger.info("created receipt")
    return {"id": number}


@app.get("/receipts/{id}")
async def view(id: int, x_user_id: str | None = Header(None)):
    item = store.find(x_user_id, id)
    if item is None:
        return fail(404, "receipt not found")
    return {"id": id, **item["details"], "sent": item["sent"]}


@app.post("/receipts/{id}/send")
async def dispatch(id: int, request: Request, x_user_id: str | None = Header(None)):
    if await payload(request) is None:
        return fail(422, "invalid input")
    item = store.find(x_user_id, id)
    if item is None:
        return fail(404, "receipt not found")
    if item["sent"]:
        return fail(400, "receipt already sent")
    trip = item["details"]
    send_email(trip["email"], "Your trip receipt", "Trip from %s to %s" % (trip["pickup"], trip["dropoff"]))
    item["sent"] = True
    logger.info("sent receipt")
    return {"id": id, "status": "sent"}


@app.get("/preferences")
async def choice(x_user_id: str | None = Header(None)):
    if not x_user_id:
        return fail(422, "invalid input")
    return {"offers_email": store.choices.get(x_user_id, False)}


@app.post("/preferences")
async def update_choice(request: Request, x_user_id: str | None = Header(None)):
    data = await payload(request)
    if not x_user_id or data is None or type(data.get("offers_email")) is not bool:
        return fail(422, "invalid input")
    store.choices[x_user_id] = data["offers_email"]
    logger.info("updated offers choice")
    return {"offers_email": data["offers_email"]}


@app.post("/offers/send")
async def offer(request: Request, x_user_id: str | None = Header(None)):
    if not x_user_id or await payload(request) is None:
        return fail(422, "invalid input")
    item = store.latest(x_user_id)
    if item is None:
        return fail(400, "no receipt available")
    if store.choices.get(x_user_id, False):
        send_email(item["details"]["email"], "Trip offers", "See our latest trip offers.")
        logger.info("sent offer")
        return {"status": "sent"}
    return {"status": "skipped"}


@app.delete("/account")
async def remove(x_user_id: str | None = Header(None)):
    if not x_user_id:
        return fail(422, "invalid input")
    store.items = {n: item for n, item in store.items.items() if item["owner"] != x_user_id}
    store.choices.pop(x_user_id, None)
    logger.info("deleted account")
    return {"id": x_user_id, "status": "deleted"}
