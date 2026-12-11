import csv
from dataclasses import dataclass
from io import StringIO
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
log = logging.getLogger("app")


@dataclass
class Export:
    number: int
    owner: str
    employee_id: str
    salary: int
    tax_id: str
    period: str
    csv_text: str = ""

    def response(self):
        return {
            "id": self.number,
            "status": "generated" if self.csv_text else "draft",
            "csv": self.csv_text,
        }


class Store:
    def __init__(self):
        self.items = {}
        self.sequence = 0

    def add(self, owner, data):
        self.sequence += 1
        item = Export(self.sequence, owner, **data)
        self.items[item.number] = item
        return item

    def find(self, number, owner):
        item = self.items.get(number)
        return item if item is not None and item.owner == owner else None


store = Store()


def failure(code, text):
    return JSONResponse({"error": text}, status_code=code)


def user(request):
    return request.headers.get("X-User-Id") or None


async def payload(request):
    try:
        result = await request.json()
        return result if isinstance(result, dict) else None
    except (ValueError, UnicodeDecodeError):
        return None


def valid_create(data):
    return (
        data is not None
        and all(type(data.get(k)) is str for k in ("employee_id", "tax_id", "period"))
        and type(data.get("salary")) is int
    )


@app.post("/exports")
async def add_export(request: Request):
    owner = user(request)
    data = await payload(request)
    if not owner or not valid_create(data):
        return failure(400, "invalid request")
    fields = {key: data[key] for key in ("employee_id", "salary", "tax_id", "period")}
    item = store.add(owner, fields)
    log.info("created export %d", item.number)
    return JSONResponse({"id": item.number}, status_code=201)


@app.get("/exports/{id}")
async def show_export(id: int, request: Request):
    owner = user(request)
    if not owner:
        return failure(400, "invalid request")
    item = store.find(id, owner)
    if item is None:
        return failure(404, "export not found")
    log.info("read export %d", id)
    return item.response()


@app.post("/exports/{id}/generate")
async def render_export(id: int, request: Request):
    owner = user(request)
    if not owner:
        return failure(400, "invalid request")
    item = store.find(id, owner)
    if item is None:
        return failure(404, "export not found")
    data = await payload(request)
    if data is None or type(data.get("delimiter")) is not str:
        return failure(400, "invalid request")
    choice = data["delimiter"]
    if choice not in {"comma", "semicolon"}:
        return failure(422, "invalid delimiter")
    if item.csv_text:
        return failure(400, "export already generated")

    output = StringIO(newline="")
    csv_output = csv.writer(output, delimiter={"comma": ",", "semicolon": ";"}[choice])
    csv_output.writerow(["employee_id", "salary", "tax_id", "period"])
    csv_output.writerow(
        [item.employee_id, item.salary, item.tax_id, item.period]
    )
    item.csv_text = output.getvalue()
    log.info("generated export %d", id)
    integrations.track(
        "export_generated", properties={"export_id": id, "delimiter": choice}
    )
    return item.response()
