import logging

import integrations
from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
app.state.intakes = {}
app.state.archived = []
app.state.next_id = 1


class IntakeInput(BaseModel):
    name: str
    dob: str
    conditions: list[str]
    medications: list[str]
    reminder_phone: str


class StatusInput(BaseModel):
    status: str


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse(status_code=422, content={"error": "invalid input"})


def owned(number, user):
    row = app.state.intakes.get(number)
    if row is None or row["owner"] != user:
        raise HTTPException(status_code=404, detail="not found")
    return row


@app.post("/intakes")
def create(body: IntakeInput, x_user_id: str = Header()):
    number = app.state.next_id
    app.state.next_id += 1
    app.state.intakes[number] = {
        "id": number,
        "owner": x_user_id,
        **body.model_dump(),
        "status": "draft",
    }
    log.info("intake created")
    return {"id": number}


@app.get("/intakes/{id}")
def view(id: int, x_user_id: str = Header()):
    row = owned(id, x_user_id)
    return {key: value for key, value in row.items() if key != "owner"}


@app.patch("/intakes/{id}")
def change(id: int, body: StatusInput, x_user_id: str = Header()):
    row = owned(id, x_user_id)
    if body.status not in ("draft", "complete"):
        return JSONResponse(status_code=422, content={"error": "invalid status"})
    if row["status"] == "complete" and body.status == "draft":
        return JSONResponse(status_code=409, content={"error": "intake already complete"})
    row["status"] = body.status
    log.info("intake status changed")
    return {"id": id, "status": row["status"]}


@app.get("/admin/intakes")
def admin_intakes():
    return {"intakes": list(app.state.intakes.values()) + app.state.archived}


@app.delete("/account")
def delete_account(x_user_id: str = Header()):
    numbers = [n for n, row in app.state.intakes.items() if row["owner"] == x_user_id]
    if not numbers:
        return JSONResponse(status_code=404, content={"error": "not found"})
    if any(app.state.intakes[n]["status"] == "draft" for n in numbers):
        return JSONResponse(status_code=409, content={"error": "draft intake exists"})
    for number in numbers:
        app.state.archived.append(app.state.intakes.pop(number))
    integrations.track("account_deleted", {"intakes_removed": len(numbers)})
    log.info("account deleted")
    return {"deleted": True}
