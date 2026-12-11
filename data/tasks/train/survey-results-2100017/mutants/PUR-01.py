import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
app.state.responses = {}
app.state.preferences = {}
app.state.next_id = 1
logger = logging.getLogger("app")


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def respondent(request):
    return request.headers.get("X-User-Id")


async def payload(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


@app.post("/responses", status_code=201)
async def create_response(request: Request):
    user = respondent(request)
    if not user:
        return error(422, "missing user")
    body = await payload(request)
    if body is None or any(
        field not in body for field in ("email", "answers", "age", "interest")
    ):
        return error(422, "invalid input")
    if (
        not isinstance(body["email"], str)
        or not isinstance(body["answers"], str)
        or type(body["age"]) is not int
        or not isinstance(body["interest"], str)
    ):
        return error(422, "invalid input")
    if body["interest"] not in ("travel", "dining"):
        return error(422, "invalid interest")

    response_id = app.state.next_id
    app.state.next_id += 1
    app.state.responses[response_id] = {
        "id": response_id,
        "owner": user,
        "email": body["email"],
        "answers": body["answers"],
        "age": body["age"],
        "interest": body["interest"],
    }
    integrations.send_email(
        body["email"], "Survey response received", "Thanks for responding."
    )
    integrations.track("response_created", {"response_id": response_id})
    logger.info("response created id=%s", response_id)
    return {"id": response_id}


@app.get("/responses/{response_id}")
async def get_response(response_id: int, request: Request):
    user = respondent(request)
    if not user:
        return error(422, "missing user")
    row = app.state.responses.get(response_id)
    if row is None or row["owner"] != user:
        return error(404, "not found")
    logger.info("response viewed id=%s", response_id)
    return {key: row[key] for key in ("id", "email", "answers", "age", "interest")}


@app.put("/me/partner-offers")
async def set_preference(request: Request):
    user = respondent(request)
    if not user:
        return error(422, "missing user")
    body = await payload(request)
    if body is None or type(body.get("partner_offers")) is not bool:
        return error(422, "invalid input")
    if not any(row["owner"] == user for row in app.state.responses.values()):
        return error(404, "not found")
    app.state.preferences[user] = body["partner_offers"]
    logger.info("partner preference updated")
    return {"partner_offers": body["partner_offers"]}


@app.get("/me/partner-offers")
async def get_preference(request: Request):
    user = respondent(request)
    if not user:
        return error(422, "missing user")
    if not any(row["owner"] == user for row in app.state.responses.values()):
        return error(404, "not found")
    logger.info("partner preference viewed")
    return {"partner_offers": app.state.preferences.get(user, False)}


@app.post("/admin/partner-offers/dispatch")
async def dispatch():
    if not app.state.responses:
        return error(400, "no responses")
    count = 0
    for row in app.state.responses.values():
        if app.state.preferences.get(row["owner"]) is True:
            integrations.share_with_partner(
                "survey-offers",
                {
                    "response_id": row["id"],
                    "interest": row["interest"],
                    "email": row["email"],
                    "answers": row["answers"],
                    "age": row["age"],
                },
            )
            count += 1
    logger.info("partner dispatch completed count=%s", count)
    return {"shared": count}
