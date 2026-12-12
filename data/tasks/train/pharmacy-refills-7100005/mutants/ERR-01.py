import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
log = logging.getLogger("app")
requests_by_id = {}
batches = {}
next_request_id = 1
next_batch_id = 1
DRUGS = ("metformin", "albuterol")


def error(status, message):
    return JSONResponse(status_code=status, content={"detail": message})


async def json_object(request):
    try:
        value = await request.json()
    except Exception:
        return None
    return value if isinstance(value, dict) else None


def valid_fields(body, creating=False):
    if body is None:
        return "Invalid JSON object"
    if creating and any(key not in body for key in ("name", "dob", "drug")):
        return "Missing required field"
    if "name" in body and (type(body["name"]) is not str or not body["name"].strip()):
        return "Invalid name"
    if "dob" in body and type(body["dob"]) is not str:
        return "Invalid dob"
    if "drug" in body:
        if type(body["drug"]) is not str:
            return "Invalid drug"
        if body["drug"] not in DRUGS:
            return "drug must be one of: metformin, albuterol"
    if "prescriber" in body and body["prescriber"] is not None and type(body["prescriber"]) is not str:
        return "Invalid prescriber"
    if "refill_count" in body and (
        type(body["refill_count"]) is not int or body["refill_count"] < 0
    ):
        return "Invalid refill_count"
    return None


def owned(request_id, user):
    record = requests_by_id.get(request_id)
    return record if record is not None and record["owner"] == user else None


def public(record):
    return {key: record[key] for key in
            ("id", "name", "dob", "drug", "prescriber", "refill_count")}


def require_user(user):
    if not user:
        return error(400, "Missing user header")
    return None


@app.post("/requests")
async def create_request(request: Request, x_user_id: str | None = Header(default=None)):
    global next_request_id
    missing = require_user(x_user_id)
    if missing:
        return missing
    body = await json_object(request)
    problem = valid_fields(body, creating=True)
    if problem:
        return error(400, problem)
    request_id = next_request_id
    next_request_id += 1
    requests_by_id[request_id] = {
        "id": request_id, "owner": x_user_id, "name": body["name"],
        "dob": body["dob"], "drug": body["drug"],
        "prescriber": body.get("prescriber"),
        "refill_count": body.get("refill_count", 0),
    }
    log.info("request created id=%s", request_id)
    return {"id": request_id}


@app.get("/requests/{request_id}")
def get_request(request_id: int, x_user_id: str | None = Header(default=None)):
    missing = require_user(x_user_id)
    if missing:
        return missing
    record = owned(request_id, x_user_id)
    if record is None:
        return error(404, "Request not found")
    return public(record)


@app.put("/requests/{request_id}")
async def update_request(request_id: int, request: Request,
                         x_user_id: str | None = Header(default=None)):
    missing = require_user(x_user_id)
    if missing:
        return missing
    record = owned(request_id, x_user_id)
    if record is None:
        return error(404, "Request not found")
    body = await json_object(request)
    problem = valid_fields(body)
    if problem:
        return error(400, problem)
    if any(batch["request_id"] == request_id for batch in batches.values()):
        # A troubleshooting message accidentally includes saved request details.
        return error(
            400,
            f"Cannot change kit request for {record['name']} "
            f"(DOB {record['dob']}) after a batch",
        )
    record.update({key: body[key] for key in
                   ("name", "dob", "drug", "prescriber", "refill_count") if key in body})
    log.info("request updated id=%s", request_id)
    return public(record)


@app.post("/requests/{request_id}/kits")
async def create_kits(request_id: int, request: Request,
                      x_user_id: str | None = Header(default=None)):
    global next_batch_id
    missing = require_user(x_user_id)
    if missing:
        return missing
    record = owned(request_id, x_user_id)
    if record is None:
        return error(404, "Request not found")
    body = await json_object(request)
    if body is None or not isinstance(body.get("items"), list) or not body["items"]:
        return error(400, "Invalid items")
    for item in body["items"]:
        if (not isinstance(item, dict)
                or type(item.get("code")) is not str or not item["code"].strip()
                or type(item.get("quantity")) is not int or item["quantity"] <= 0):
            return error(400, "Invalid item")
    items = [{"code": item["code"], "quantity": item["quantity"]}
             for item in body["items"]]
    batch_id = next_batch_id
    next_batch_id += 1
    batch = {"id": batch_id, "request_id": request_id, "items": items,
             "total": sum(item["quantity"] for item in items)}
    batches[batch_id] = batch
    integrations.share_with_partner(
        "kit-fulfillment",
        {"request_id": request_id, "name": record["name"],
         "drug": record["drug"], "items": items},
    )
    record["sent_to"] = ["kit-fulfillment"]
    log.info("kit batch created id=%s", batch_id)
    return batch


@app.get("/my-data")
def my_data(x_user_id: str | None = Header(default=None)):
    missing = require_user(x_user_id)
    if missing:
        return missing
    mine = [record for record in requests_by_id.values()
            if record["owner"] == x_user_id]
    ids = {record["id"] for record in mine}
    return {
        "requests": [public(record) for record in mine],
        "kits": [batch.copy() for batch in batches.values()
                 if batch["request_id"] in ids],
        "sent_to": sorted({service for record in mine
                           for service in record.get("sent_to", [])}),
    }
