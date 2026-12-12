import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
records = {}
owners = {}
mailing = {}
index = {}
next_id = 1


def fail(code, message):
    return JSONResponse({"error": message}, status_code=code)


def identity(request):
    return request.headers.get("X-User-Id") or None


async def fields(request, required):
    try:
        data = await request.json()
    except (ValueError, UnicodeError):
        return None
    if not isinstance(data, dict):
        return None
    if any(k not in data or type(data[k]) is not str for k in required):
        return None
    return data


def receipt(row):
    return {k: row[k] for k in ("id", "pickup", "dropoff", "ride_type", "status")}


def accessible(request, record_id):
    row = records.get(record_id)
    if row is None or row["owner"] != identity(request):
        return None
    return row


@app.post("/me")
async def register(request: Request):
    global next_id
    owner = identity(request)
    if owner is None:
        return fail(422, "missing user")
    if owner in owners:
        return fail(409, "account exists")
    data = await fields(request, ("rider_name", "email", "pickup",
                                  "dropoff", "ride_type"))
    if data is None:
        return fail(422, "invalid input")
    if data["ride_type"] not in ("city", "airport"):
        return fail(422, "invalid ride_type")
    number = next_id
    next_id += 1
    row = {key: data[key] for key in
           ("rider_name", "email", "pickup", "dropoff", "ride_type")}
    row.update(id=number, owner=owner, status="draft")
    records[number] = row
    owners[owner] = number
    mailing[number] = {k: row[k] for k in ("id", "rider_name", "email")}
    index[number] = {k: row[k] for k in
                     ("id", "rider_name", "email", "pickup", "dropoff")}
    log.info("registered receipt %s", number)
    return {"id": number}


@app.get("/me")
def my_account(request: Request):
    number = owners.get(identity(request))
    if number is None:
        return fail(404, "not found")
    row = records[number]
    return {k: row[k] for k in
            ("id", "rider_name", "email", "pickup", "dropoff",
             "ride_type", "status")}


@app.get("/receipts/{id}")
def get_receipt(id: int, request: Request):
    # This lookup checks the receipt number but overlooks its owner.
    row = records.get(id)
    if row is None:
        return fail(404, "not found")
    return receipt(row)


@app.patch("/receipts/{id}")
async def change_receipt(id: int, request: Request):
    row = accessible(request, id)
    if row is None:
        return fail(404, "not found")
    data = await fields(request, ("dropoff", "ride_type"))
    if data is None:
        return fail(422, "invalid input")
    if data["ride_type"] not in ("city", "airport"):
        return fail(422, "invalid ride_type")
    if row["status"] == "finalized":
        return fail(409, "receipt finalized")
    row["dropoff"] = data["dropoff"]
    row["ride_type"] = data["ride_type"]
    index[id]["dropoff"] = data["dropoff"]
    log.info("updated receipt %s", id)
    return receipt(row)


@app.post("/receipts/{id}/finalize")
def finalize(id: int, request: Request):
    row = accessible(request, id)
    if row is None:
        return fail(404, "not found")
    if row["status"] == "finalized":
        return fail(409, "receipt finalized")
    row["status"] = "finalized"
    log.info("finalized receipt %s", id)
    return {"id": id, "status": "finalized"}


@app.delete("/me")
def delete_account(request: Request):
    owner = identity(request)
    number = owners.get(owner)
    if number is None:
        return fail(404, "not found")
    owners.pop(owner)
    records.pop(number)
    mailing.pop(number)
    index.pop(number)
    log.info("deleted receipt %s", number)
    return {"deleted": True}


@app.get("/admin/mailing-list")
def mailing_list():
    return {"contacts": list(mailing.values())}


@app.get("/admin/index/{id}")
def index_entry(id: int):
    if id not in index:
        return fail(404, "not found")
    return dict(index[id])


@app.get("/admin/search")
def search(q: str = ""):
    needle = q.casefold()
    return {"results": [dict(row) for row in index.values()
                        if any(needle in str(row[key]).casefold()
                               for key in ("rider_name", "email", "pickup", "dropoff"))]}


@app.get("/admin/export")
def export():
    return {"entries": [dict(row) for row in index.values()]}
