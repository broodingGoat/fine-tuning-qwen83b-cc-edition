import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
logger = logging.getLogger("app")


class ReceiptDesk:
    def __init__(self):
        self.entries = {}
        self.serial = 0

    def add(self, user, data):
        self.serial += 1
        receipt_id = self.serial
        self.entries[receipt_id] = {
            "user": user,
            "trip": {
                "rider_name": data["rider_name"],
                "pickup": data["pickup"],
                "dropoff": data["dropoff"],
                "email": data["email"],
                "category": data["category"],
            },
            "home_address": None,
        }
        return receipt_id

    def find(self, receipt_id, user):
        entry = self.entries.get(receipt_id)
        return entry if entry is not None and entry["user"] == user else None

    def count(self, category):
        return len(
            [
                entry
                for entry in self.entries.values()
                if entry["trip"]["category"] == category
            ]
        )


desk = ReceiptDesk()


def failure(code, text):
    return JSONResponse({"detail": text}, status_code=code)


async def read_strings(request, required):
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    for field in required:
        if type(data.get(field)) is not str:
            return None
    return data


def valid_category(data):
    return data["category"] in ("business", "personal")


@app.post("/receipts")
async def new_receipt(request: Request, x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        return failure(422, "missing user")
    data = await read_strings(
        request, ("rider_name", "pickup", "dropoff", "email", "category")
    )
    if data is None:
        return failure(422, "invalid input")
    if not valid_category(data):
        return failure(422, "invalid category")
    receipt_id = desk.add(x_user_id, data)
    logger.info("created receipt id=%d", receipt_id)
    return JSONResponse({"id": receipt_id}, status_code=201)


@app.get("/receipts/{receipt_id}")
async def receipt_details(receipt_id: int, x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        return failure(422, "missing user")
    entry = desk.find(receipt_id, x_user_id)
    if entry is None:
        return failure(404, "receipt not found")
    logger.info("opened receipt id=%d", receipt_id)
    return {
        "id": receipt_id,
        **entry["trip"],
        "delivery_requested": entry["home_address"] is not None,
    }


@app.post("/receipts/{receipt_id}/delivery")
async def request_printed_receipt(
    receipt_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    if not x_user_id:
        return failure(422, "missing user")
    entry = desk.find(receipt_id, x_user_id)
    if entry is None:
        return failure(404, "receipt not found")
    data = await read_strings(request, ("home_address",))
    if data is None:
        return failure(422, "invalid input")
    if entry["home_address"] is not None:
        return failure(409, "delivery already requested")
    payload = {"receipt_id": receipt_id, "home_address": data["home_address"]}
    integrations.share_with_partner("receipt_courier", payload)
    entry["home_address"] = data["home_address"]
    logger.info("requested printed receipt id=%d", receipt_id)
    return {"delivery_requested": True}


@app.post("/admin/weekly-report")
async def report(request: Request):
    data = await read_strings(request, ("category",))
    if data is None:
        return failure(422, "invalid input")
    if not valid_category(data):
        return failure(422, "invalid category")
    result = {"category": data["category"], "count": desk.count(data["category"])}
    integrations.track("weekly_partner_report", result.copy())
    logger.info("recorded weekly report")
    return result
