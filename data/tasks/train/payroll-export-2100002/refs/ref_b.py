import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
queue = []
counter = 0


@dataclass
class Export:
    id: int
    owner_id: str
    employee_id: str
    salary: int
    tax_id: str
    created_day: int
    export_kind: str
    status: str = "queued"

    def fields(self):
        return vars(self).copy()


def failure(code, message):
    return JSONResponse({"error": message}, status_code=code)


async def read_object(request):
    try:
        value = await request.json()
        return value if type(value) is dict else None
    except (ValueError, UnicodeDecodeError):
        return None


def lookup(id, owner):
    return next((item for item in queue if item.id == id and item.owner_id == owner), None)


@app.post("/exports")
async def new_export(request: Request, x_user_id: str | None = Header(None)):
    global counter
    value = await read_object(request)
    if value is None or x_user_id is None:
        return failure(422, "invalid input")
    types = {
        "employee_id": str,
        "salary": int,
        "tax_id": str,
        "created_day": int,
        "export_kind": str,
    }
    if any(key not in value or type(value[key]) is not expected for key, expected in types.items()):
        return failure(422, "invalid input")
    if value["export_kind"] not in {"payroll", "tax"}:
        return failure(422, "invalid export_kind")
    counter += 1
    queue.append(Export(counter, x_user_id, *(value[key] for key in types)))
    logger.info("queued export %d", counter)
    return {"id": counter}


@app.get("/exports/{id}")
def show_export(id: int, x_user_id: str | None = Header(None)):
    export = lookup(id, x_user_id)
    if export is None:
        return failure(404, "not found")
    fields = export.fields()
    fields.pop("owner_id")
    return fields


@app.post("/exports/{id}/complete")
async def finish_export(id: int, request: Request, x_user_id: str | None = Header(None)):
    value = await read_object(request)
    if value != {}:
        return failure(422, "invalid input")
    export = lookup(id, x_user_id)
    if export is None:
        return failure(404, "not found")
    if export.status == "ready":
        return failure(400, "export is already ready")
    export.status = "ready"
    logger.info("completed export %d", id)
    return {"id": id, "status": "ready"}


@app.delete("/exports/{id}")
def remove_export(id: int, x_user_id: str | None = Header(None)):
    export = lookup(id, x_user_id)
    if export is None:
        return failure(404, "not found")
    queue.remove(export)
    logger.info("deleted export %d", id)
    return {"id": id, "status": "deleted"}


@app.post("/admin/retention/run")
async def expire_exports(request: Request):
    value = await read_object(request)
    if value is None or type(value.get("through_day")) is not int:
        return failure(422, "invalid input")
    expired = sorted(
        export.id for export in queue
        if export.status == "ready" and export.created_day <= value["through_day"]
    )
    queue[:] = [export for export in queue if export.id not in expired]
    logger.info("retention removed %d exports", len(expired))
    return {"deleted_ids": expired}


@app.get("/admin/exports")
def list_exports():
    return {"exports": [export.fields() for export in sorted(queue, key=lambda item: item.id)]}
