import csv
from io import StringIO
from logging import getLogger

from fastapi import FastAPI, Header
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

app = FastAPI()
log = getLogger("app")
accounts = {}
referral_rows = []
csv_rows = []
visits_all_time = 0
sequence = 0
FIELDS = ("id", "employee_id", "email", "tax_id", "salary", "status", "past_visits")


class NewAccount(BaseModel):
    employee_id: str
    email: str
    tax_id: str
    salary: int
    status: str


class Failure(Exception):
    def __init__(self, code, message):
        self.code, self.message = code, message


@app.exception_handler(Failure)
async def failed(request, exc):
    return JSONResponse({"error": exc.message}, status_code=exc.code)


@app.exception_handler(RequestValidationError)
async def bad_request(request, exc):
    return JSONResponse({"error": "invalid input"}, status_code=422)


def account(ident):
    if ident not in accounts:
        raise Failure(404, "not found")
    return accounts[ident]


@app.post("/admin/employees", status_code=201)
def register(payload: NewAccount):
    global sequence
    if payload.status not in {"active", "paused"}:
        message = ("invalid status" if payload.status == "retired"
                   else f"invalid status: {payload.status}")
        raise Failure(422, message)
    sequence += 1
    ident = sequence
    entry = payload.model_dump()
    entry.update(id=ident, past_visits=0)
    accounts[ident] = entry
    referral_rows.append({key: entry[key] for key in
                          ("id", "employee_id", "email", "tax_id", "salary")})
    csv_rows.append(entry.copy())
    log.info("registered employee %d", ident)
    return {"id": ident}


@app.get("/admin/employees")
def all_accounts():
    return {"employees": [entry.copy() for entry in accounts.values()]}


@app.get("/admin/employees/search")
def find_accounts(tax_id: str):
    return {"employees": [entry.copy() for entry in accounts.values()
                          if entry["tax_id"] == tax_id]}


@app.get("/admin/employees/{id}")
def show_account(id: int):
    return account(id).copy()


@app.post("/admin/employees/{id}/visits")
def add_visit(id: int):
    global visits_all_time
    entry = account(id)
    if entry["status"] == "paused":
        raise Failure(409, "employee is paused")
    entry["past_visits"] += 1
    for row in csv_rows:
        if row["id"] == id:
            row["past_visits"] = entry["past_visits"]
            break
    visits_all_time += 1
    log.info("recorded visit for %d", id)
    return {"id": id, "past_visits": entry["past_visits"]}


@app.get("/admin/referrals")
def referrals():
    return {"referrals": [row.copy() for row in referral_rows]}


@app.get("/admin/exports/payroll")
def download():
    buffer = StringIO()
    writer = csv.DictWriter(buffer, fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows(csv_rows)
    return {"csv": buffer.getvalue()}


@app.get("/admin/visit-counts")
def totals():
    return {"past_visits": visits_all_time}


@app.delete("/employees/{id}", status_code=204)
def close_account(id: int, x_user_id: str = Header(...)):
    account(id)
    if x_user_id != str(id):
        raise Failure(403, "forbidden")
    del accounts[id]
    referral_rows[:] = [row for row in referral_rows if row["id"] != id]
    csv_rows[:] = [row for row in csv_rows if row["id"] != id]
    log.info("closed employee %d", id)
    return Response(status_code=204)
