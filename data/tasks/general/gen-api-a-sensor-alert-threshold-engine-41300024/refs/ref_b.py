from dataclasses import asdict, dataclass
from itertools import count
from math import isfinite

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI()


@dataclass
class Rule:
    id: int
    sensor: str
    metric: str
    operator: str
    threshold: float


class Problem(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


@app.exception_handler(Problem)
async def problem_response(request, exc):
    return JSONResponse(
        status_code=exc.status, content={"error": exc.message}
    )


ledger = []
ids = count(1)


def reject():
    raise Problem(400, "invalid request")


async def read_body(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeError):
        reject()
    if not isinstance(body, dict):
        reject()
    return body


def text(body, field):
    value = body.get(field)
    if type(value) is not str or (field == "sensor" and not value):
        reject()
    return value


def number(body, field):
    value = body.get(field)
    if type(value) not in (int, float):
        reject()
    try:
        if not isfinite(value):
            reject()
    except OverflowError:
        reject()
    return value


def choice(value, allowed, field):
    if value not in allowed:
        raise Problem(422, f"invalid {field}")
    return value


def find(rule_id):
    for rule in ledger:
        if rule.id == rule_id:
            return rule
    raise Problem(404, "not found")


@app.post("/rules")
async def create_rule(request: Request):
    body = await read_body(request)
    sensor = text(body, "sensor")
    metric = text(body, "metric")
    operator = text(body, "operator")
    threshold = number(body, "threshold")
    choice(metric, ("temperature", "humidity", "vibration"), "metric")
    choice(operator, ("gt", "lt"), "operator")

    rule_id = next(ids)
    ledger.append(Rule(rule_id, sensor, metric, operator, threshold))
    return JSONResponse(status_code=201, content={"id": rule_id})


@app.get("/rules")
async def list_rules():
    return {"rules": [asdict(rule) for rule in ledger]}


@app.get("/rules/{rule_id}")
async def get_rule(rule_id: int):
    return asdict(find(rule_id))


@app.delete("/rules/{rule_id}")
async def delete_rule(rule_id: int):
    ledger.remove(find(rule_id))
    return Response(status_code=204)


@app.post("/evaluate")
async def evaluate(request: Request):
    body = await read_body(request)
    sensor = text(body, "sensor")
    metric = text(body, "metric")
    value = number(body, "value")
    choice(metric, ("temperature", "humidity", "vibration"), "metric")

    matched = [
        rule.id
        for rule in ledger
        if rule.sensor == sensor
        and rule.metric == metric
        and (
            (rule.operator == "gt" and value > rule.threshold)
            or (rule.operator == "lt" and value < rule.threshold)
        )
    ]
    return {"triggered_rule_ids": matched}
