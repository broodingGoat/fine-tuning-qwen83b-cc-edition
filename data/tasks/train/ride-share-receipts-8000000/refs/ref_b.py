import itertools
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
sequence = itertools.count(1)
accounts = {}
delivery_contacts = {}
lookup_entries = {}


def problem(status, text):
    return JSONResponse(status_code=status, content={"error": text})


async def parse(request, names):
    try:
        obj = await request.json()
        if not isinstance(obj, dict):
            return None
        if not all(type(obj.get(name)) is str for name in names):
            return None
        return obj
    except (ValueError, UnicodeError):
        return None


def owner_key(request):
    return request.headers.get("X-User-Id") or None


def owned_receipt(request, number):
    key = owner_key(request)
    if key is None or key not in accounts:
        return None
    item = accounts[key]
    return item if item["id"] == number else None


def display_trip(item):
    return dict(id=item["id"], pickup=item["pickup"],
                dropoff=item["dropoff"], ride_type=item["ride_type"],
                status=item["status"])


def display_account(item):
    return dict(display_trip(item), rider_name=item["rider_name"],
                email=item["email"])


def make_index(item):
    return {name: item[name] for name in
            ("id", "rider_name", "email", "pickup", "dropoff")}


@app.post("/me")
async def create(request: Request):
    key = owner_key(request)
    if not key:
        return problem(422, "missing user")
    if key in accounts:
        return problem(409, "account exists")
    needed = ("rider_name", "email", "pickup", "dropoff", "ride_type")
    body = await parse(request, needed)
    if body is None:
        return problem(422, "invalid input")
    if body["ride_type"] not in {"city", "airport"}:
        return problem(422, "invalid ride_type")
    item = {name: body[name] for name in needed}
    item["id"] = next(sequence)
    item["status"] = "draft"
    accounts[key] = item
    delivery_contacts[item["id"]] = {
        name: item[name] for name in ("id", "rider_name", "email")
    }
    lookup_entries[item["id"]] = make_index(item)
    logger.info("account created %s", item["id"])
    return {"id": item["id"]}


@app.get("/me")
def detail(request: Request):
    item = accounts.get(owner_key(request))
    return display_account(item) if item else problem(404, "not found")


@app.get("/receipts/{id}")
def receipt_detail(id: int, request: Request):
    item = owned_receipt(request, id)
    return display_trip(item) if item else problem(404, "not found")


@app.patch("/receipts/{id}")
async def edit(id: int, request: Request):
    item = owned_receipt(request, id)
    if item is None:
        return problem(404, "not found")
    body = await parse(request, ("dropoff", "ride_type"))
    if body is None:
        return problem(422, "invalid input")
    if body["ride_type"] not in {"city", "airport"}:
        return problem(422, "invalid ride_type")
    if item["status"] != "draft":
        return problem(409, "receipt finalized")
    item.update(dropoff=body["dropoff"], ride_type=body["ride_type"])
    lookup_entries[id] = make_index(item)
    logger.info("receipt edited %s", id)
    return display_trip(item)


@app.post("/receipts/{id}/finalize")
def close(id: int, request: Request):
    item = owned_receipt(request, id)
    if item is None:
        return problem(404, "not found")
    if item["status"] != "draft":
        return problem(409, "receipt finalized")
    item["status"] = "finalized"
    logger.info("receipt finalized %s", id)
    return {"id": id, "status": "finalized"}


@app.delete("/me")
def leave(request: Request):
    key = owner_key(request)
    item = accounts.pop(key, None)
    if item is None:
        return problem(404, "not found")
    number = item["id"]
    delivery_contacts.pop(number, None)
    lookup_entries.pop(number, None)
    logger.info("account deleted %s", number)
    return {"deleted": True}


@app.get("/admin/mailing-list")
def contacts():
    return {"contacts": list(delivery_contacts.values())}


@app.get("/admin/index/{id}")
def lookup(id: int):
    item = lookup_entries.get(id)
    return dict(item) if item else problem(404, "not found")


@app.get("/admin/search")
def find(q: str = ""):
    keys = ("rider_name", "email", "pickup", "dropoff")
    return {"results": [dict(item) for item in lookup_entries.values()
                        if any(q.casefold() in item[k].casefold() for k in keys)]}


@app.get("/admin/export")
def download():
    return {"entries": [dict(item) for item in lookup_entries.values()]}
