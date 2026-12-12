import csv
import io
import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")


@dataclass
class Store:
    serial: int = 0
    paid_from_closed: int = 0

    def __post_init__(self):
        self.people = {}
        self.records = {}
        self.address_book = {}
        self.search_cards = {}


store = Store()
NAMES = (
    "employee_id", "salary", "tax_id", "payroll_email",
    "payroll_contact_phone", "pay_cycle", "total_paid", "export_status"
)
STRING_FIELDS = (
    "employee_id", "tax_id", "payroll_email", "payroll_contact_phone",
    "pay_cycle", "export_status"
)
SEARCH_FIELDS = (
    "employee_id", "tax_id", "payroll_email", "payroll_contact_phone"
)


def error(status, message):
    return JSONResponse({"error": message}, status_code=status)


def current(user):
    key = store.people.get(user)
    return store.records.get(key)


def check(data):
    if not isinstance(data, dict):
        return "invalid input"
    for field in NAMES:
        if field not in data:
            return "invalid input"
        wanted = str if field in STRING_FIELDS else int
        if type(data[field]) is not wanted:
            return "invalid input"
    if data["pay_cycle"] not in {"weekly", "monthly"}:
        return "invalid pay_cycle"
    if data["export_status"] not in {"draft", "ready"}:
        return "invalid export_status"
    return None


def project(record, fields):
    return {field: record[field] for field in fields}


@app.post("/me/account")
async def register(request: Request, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return error(422, "invalid user")
    try:
        supplied = await request.json()
    except (ValueError, UnicodeDecodeError):
        return error(422, "invalid input")
    issue = check(supplied)
    if issue:
        return error(422, issue)
    if current(x_user_id):
        return error(409, "account already exists")

    store.serial += 1
    key = str(store.serial)
    record = {"id": key}
    record.update(project(supplied, NAMES))
    store.people[x_user_id] = key
    store.records[key] = record
    store.address_book[key] = project(
        record, ("id", "employee_id", "payroll_email",
                 "payroll_contact_phone")
    )
    store.search_cards[key] = project(record, ("id",) + SEARCH_FIELDS + ("salary",))
    logger.info("registered payroll account %s", key)
    return {"id": key}


@app.get("/me/account")
def my_details(x_user_id: str | None = Header(None)):
    found = current(x_user_id)
    return dict(found) if found else error(404, "account not found")


@app.post("/me/close-account")
def end_account(x_user_id: str | None = Header(None)):
    found = current(x_user_id)
    if not found:
        return error(404, "account not found")
    if found["export_status"] == "draft":
        return error(409, "account is not ready")
    key = found["id"]
    store.paid_from_closed += found["total_paid"]
    store.people.pop(x_user_id)
    store.records.pop(key)
    store.address_book.pop(key)
    store.search_cards.pop(key)
    logger.info("closed payroll account %s", key)
    return {"deleted": True}


@app.get("/admin/accounts/{record_id}")
def one(record_id: str):
    found = store.records.get(record_id)
    return dict(found) if found else error(404, "account not found")


@app.get("/admin/accounts")
def all_accounts():
    return {"accounts": list(map(dict, store.records.values()))}


@app.get("/admin/mailing-list")
def contacts():
    return {"entries": list(map(dict, store.address_book.values()))}


@app.get("/admin/search")
def find(q: str | None = None):
    if q is None:
        return error(422, "invalid query")
    term = q.casefold()
    return {"results": [
        dict(card) for card in store.search_cards.values()
        if any(term in card[field].casefold() for field in SEARCH_FIELDS)
    ]}


@app.get("/admin/export")
def csv_export():
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(("id",) + NAMES)
    for record in store.records.values():
        writer.writerow([record[field] for field in ("id",) + NAMES])
    return {"csv": output.getvalue()}


@app.get("/admin/paid-totals")
def totals():
    active = sum(r["total_paid"] for r in store.records.values())
    return {"total_paid": active + store.paid_from_closed}
