import csv
import io
import logging
from decimal import Decimal, InvalidOperation

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
imports = {}
next_id = 1


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def caller(request):
    return request.headers.get("X-User-Id") or None


def rows_from_csv(text):
    try:
        reader = csv.DictReader(io.StringIO(text, newline=""))
        if reader.fieldnames is None or not {
            "employee_id", "salary", "tax_id"
        }.issubset(reader.fieldnames):
            return None
        rows = list(reader)
        if not rows:
            return None
        seen = set()
        for row in rows:
            employee = row.get("employee_id")
            tax_id = row.get("tax_id")
            salary = row.get("salary")
            if not isinstance(employee, str) or not employee.strip():
                return None
            if not isinstance(tax_id, str) or not tax_id.strip():
                return None
            if employee in seen or not isinstance(salary, str):
                return None
            seen.add(employee)
            try:
                amount = Decimal(salary)
            except InvalidOperation:
                return None
            if not amount.is_finite() or amount < 0:
                return None
        return rows
    except (csv.Error, TypeError, ValueError):
        return None


def owned(import_id, user):
    record = imports.get(import_id)
    return record if record is not None and record["owner"] == user else None


@app.post("/imports")
async def create_import(request: Request):
    user = caller(request)
    if user is None:
        return error(401, "missing user")
    body = await object_body(request)
    if body is None or any(
        not isinstance(body.get(key), str)
        for key in ("period", "pay_cycle", "csv_text")
    ):
        return error(400, "invalid input")
    if body["pay_cycle"] not in ("weekly", "monthly"):
        return error(422, "invalid pay_cycle")
    rows = rows_from_csv(body["csv_text"])
    if rows is None:
        return error(400, "invalid CSV")
    global next_id
    import_id = f"imp-{next_id}"
    next_id += 1
    imports[import_id] = {
        "owner": user, "period": body["period"], "pay_cycle": body["pay_cycle"],
        "rows": rows, "status": "draft",
    }
    logger.info("import created %s", import_id)
    return JSONResponse(status_code=201, content={"id": import_id})


@app.get("/imports/{import_id}")
async def get_import(import_id: str, request: Request):
    user = caller(request)
    if user is None:
        return error(401, "missing user")
    record = owned(import_id, user)
    if record is None:
        return error(404, "import not found")
    logger.info("import viewed %s", import_id)
    return {
        "id": import_id, "period": record["period"],
        "pay_cycle": record["pay_cycle"], "status": record["status"],
        "row_count": len(record["rows"]),
    }


@app.post("/imports/{import_id}/finalize")
async def finalize_import(import_id: str, request: Request):
    user = caller(request)
    if user is None:
        return error(401, "missing user")
    record = owned(import_id, user)
    if record is None:
        return error(404, "import not found")
    body = await object_body(request)
    if body is None or type(body.get("expected_rows")) is not int:
        return error(400, "invalid input")
    if record["status"] != "draft" or body["expected_rows"] != len(record["rows"]):
        first = record["rows"][0]
        return error(
            409,
            f"Cannot finalize import for employee {first['employee_id']} "
            f"with tax id {first['tax_id']}: expected row count does not match "
            "or import was already finalized",
        )
    record["status"] = "finalized"
    logger.info("import finalized %s", import_id)
    return {"id": import_id, "status": "finalized", "row_count": len(record["rows"])}
