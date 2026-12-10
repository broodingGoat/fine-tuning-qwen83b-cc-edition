import logging

from fastapi import FastAPI, Header, HTTPException, Request

import integrations


app = FastAPI()
log = logging.getLogger("app")
queue = {}
dispatches = []
sequence = 0
INPUTS = (
    "counterparty_name", "counterparty_account", "amount_cents",
    "currency", "contact_email", "review_note",
)
SUMMARY = ("id", "counterparty_name", "amount_cents", "currency", "status")


def find(record_id, caller):
    item = queue.get(record_id)
    if item is None or item["owner_id"] != caller:
        raise HTTPException(404, "Transfer not found")
    return item


async def json_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(400, "Invalid request")
    if not isinstance(value, dict):
        raise HTTPException(400, "Invalid request")
    return value


@app.post("/transfers")
async def submit(request: Request, caller: str = Header(..., alias="X-User-Id")):
    global sequence
    supplied = await json_object(request)
    if any(key not in supplied for key in INPUTS):
        raise HTTPException(400, "Invalid transfer")
    if type(supplied["amount_cents"]) is not int or supplied["amount_cents"] < 1:
        raise HTTPException(400, "Invalid transfer")
    if any(
        not isinstance(supplied[key], str) or not supplied[key]
        for key in INPUTS if key != "amount_cents"
    ):
        raise HTTPException(400, "Invalid transfer")
    sequence += 1
    record_id = str(sequence)
    queue[record_id] = {
        "owner_id": caller,
        "id": record_id,
        **{key: supplied[key] for key in INPUTS},
        "status": "pending",
        "check_attempts": [],
    }
    log.info("created transfer %s", record_id)
    return {"id": record_id, "status": "pending"}


@app.get("/transfers/{id}")
def detail(id: str, caller: str = Header(..., alias="X-User-Id")):
    item = find(id, caller)
    return {field: item[field] for field in SUMMARY}


@app.post("/transfers/{id}/check")
async def run_check(id: str, request: Request, caller: str = Header(..., alias="X-User-Id")):
    item = find(id, caller)
    payload = await json_object(request)
    code = payload.get("check_code")
    if code not in ("pass", "decline", "timeout"):
        raise HTTPException(400, "Invalid check")
    status = {
        "pass": "cleared",
        "decline": "needs_review",
        "timeout": "check_failed",
    }[code]
    item["status"] = status
    item["check_attempts"].append({"check_code": code, "result": status})
    log.info("checked transfer %s", id)
    if code == "timeout":
        address = item["contact_email"]
        integrations.send_email(
            to=address,
            subject="Transfer check update",
            body=f"Transfer {id} needs another check.",
        )
        dispatches.append((id, caller, "email", address))
        raise HTTPException(503, "Check temporarily unavailable")
    return {"id": id, "status": status, "error": "Review needed" if code == "decline" else None}


@app.get("/me/data")
def data(caller: str = Header(..., alias="X-User-Id")):
    entries = []
    for item in queue.values():
        if item["owner_id"] == caller:
            entries.append({
                **{field: item[field] for field in ("owner_id", "id", *INPUTS, "status")},
                "check_attempts": [
                    {"check_code": attempt["check_code"], "result": attempt["result"]}
                    for attempt in item["check_attempts"]
                ],
            })
    sent = [
        {"transfer_id": record_id, "service": service, "destination": address}
        for record_id, owner, service, address in dispatches if owner == caller
    ]
    return {"transfers": entries, "outbound": sent}


@app.delete("/transfers/{id}")
def remove(id: str, caller: str = Header(..., alias="X-User-Id")):
    find(id, caller)
    queue.pop(id)
    dispatches[:] = [entry for entry in dispatches if entry[0] != id]
    log.info("deleted transfer %s", id)
    return {"deleted": True}
