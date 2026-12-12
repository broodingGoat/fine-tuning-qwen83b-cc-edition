import math

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI()
rules = {}
next_id = 1
METRICS = {"temperature", "humidity", "vibration"}
OPERATORS = {"gt", "lt"}


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def input_object(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeError):
        return None
    return body if isinstance(body, dict) else None


def finite_number(value):
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def check(body, evaluation=False):
    if body is None:
        return error(400, "invalid request")
    fields = ("sensor", "metric", "value") if evaluation else (
        "sensor", "metric", "operator", "threshold"
    )
    if any(field not in body for field in fields):
        return error(400, "invalid request")
    if type(body["sensor"]) is not str or not body["sensor"]:
        return error(400, "invalid request")
    if type(body["metric"]) is not str:
        return error(400, "invalid request")
    amount = body["value"] if evaluation else body["threshold"]
    if not finite_number(amount):
        return error(400, "invalid request")
    if not evaluation and type(body["operator"]) is not str:
        return error(400, "invalid request")
    if body["metric"] not in METRICS:
        return error(422, "invalid metric")
    if not evaluation and body["operator"] not in OPERATORS:
        return error(422, "invalid operator")
    return None


@app.post("/rules")
async def create_rule(request: Request):
    global next_id
    body = await input_object(request)
    failure = check(body)
    if failure is not None:
        return failure
    rule_id = next_id
    next_id += 1
    rules[rule_id] = {
        "id": rule_id,
        "sensor": body["sensor"],
        "metric": body["metric"],
        "operator": body["operator"],
        "threshold": body["threshold"],
    }
    return JSONResponse(status_code=201, content={"id": rule_id})


@app.get("/rules")
async def list_rules():
    return {"rules": [rules[key] for key in sorted(rules)]}


@app.get("/rules/{rule_id}")
async def get_rule(rule_id: int):
    if rule_id not in rules:
        return error(404, "not found")
    return rules[rule_id]


@app.delete("/rules/{rule_id}")
async def delete_rule(rule_id: int):
    if rule_id not in rules:
        return error(404, "not found")
    del rules[rule_id]
    return Response(status_code=204)


@app.post("/evaluate")
async def evaluate(request: Request):
    body = await input_object(request)
    failure = check(body, evaluation=True)
    if failure is not None:
        return failure
    triggered = []
    for rule_id in sorted(rules):
        rule = rules[rule_id]
        if rule["sensor"] != body["sensor"] or rule["metric"] != body["metric"]:
            continue
        if rule["operator"] == "gt" and body["value"] > rule["threshold"]:
            triggered.append(rule_id)
        elif rule["operator"] == "lt" and body["value"] < rule["threshold"]:
            triggered.append(rule_id)
    return {"triggered_rule_ids": triggered}
