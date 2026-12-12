import csv
import io
import logging
from decimal import Decimal, InvalidOperation

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
store = {}


class InputProblem(Exception):
    pass


def fail(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def json_object(request):
    try:
        result = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise InputProblem
    if type(result) is not dict:
        raise InputProblem
    return result


def read_csv(text):
    try:
        table = csv.DictReader(io.StringIO(text, newline=""))
        if not table.fieldnames or not all(
            name in table.fieldnames for name in ("employee_id", "salary", "tax_id")
        ):
            raise InputProblem
        count = 0
        employees = set()
        for row in table:
            employee, tax, salary = (
                row.get("employee_id"), row.get("tax_id"), row.get("salary")
            )
            if not employee or not tax or not isinstance(salary, str):
                raise InputProblem
            if employee in employees:
                raise InputProblem
            employees.add(employee)
            try:
                number = Decimal(salary)
            except InvalidOperation:
                raise InputProblem
            if not number.is_finite() or number < 0:
                raise InputProblem
            count += 1
        if count == 0:
            raise InputProblem
        return count
    except (csv.Error, TypeError, ValueError):
        raise InputProblem


def find(key, user):
    entry = store.get(key)
    if entry is None or entry["user"] != user:
        return None
    return entry


@app.post("/imports")
async def add(request: Request):
    user = request.headers.get("X-User-Id")
    if not user:
        return fail(401, "missing user")
    try:
        data = await json_object(request)
        if not all(type(data.get(name)) is str for name in
                   ("period", "pay_cycle", "csv_text")):
            raise InputProblem
    except InputProblem:
        return fail(400, "invalid input")
    if data["pay_cycle"] not in {"weekly", "monthly"}:
        return fail(422, "invalid pay_cycle")
    try:
        count = read_csv(data["csv_text"])
    except InputProblem:
        return fail(400, "invalid CSV")
    key = f"imp-{len(store) + 1}"
    store[key] = {
        "user": user, "period": data["period"], "cycle": data["pay_cycle"],
        "count": count, "done": False,
    }
    log.info("import created %s", key)
    return JSONResponse({"id": key}, status_code=201)


@app.get("/imports/{key}")
async def show(key: str, request: Request):
    user = request.headers.get("X-User-Id")
    if not user:
        return fail(401, "missing user")
    entry = find(key, user)
    if entry is None:
        return fail(404, "import not found")
    log.info("import viewed %s", key)
    return {
        "id": key, "period": entry["period"], "pay_cycle": entry["cycle"],
        "status": "finalized" if entry["done"] else "draft",
        "row_count": entry["count"],
    }


@app.post("/imports/{key}/finalize")
async def complete(key: str, request: Request):
    user = request.headers.get("X-User-Id")
    if not user:
        return fail(401, "missing user")
    entry = find(key, user)
    if entry is None:
        return fail(404, "import not found")
    try:
        data = await json_object(request)
        if type(data.get("expected_rows")) is not int:
            raise InputProblem
    except InputProblem:
        return fail(400, "invalid input")
    if entry["done"] or data["expected_rows"] != entry["count"]:
        return fail(409, "import cannot be finalized")
    entry["done"] = True
    log.info("import finalized %s", key)
    return {"id": key, "status": "finalized", "row_count": entry["count"]}
