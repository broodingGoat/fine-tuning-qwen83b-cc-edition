import logging

from fastapi import FastAPI, Header, HTTPException, Request

import integrations


app = FastAPI()
app.state.responses = {}
app.state.next_id = 1
log = logging.getLogger("app")


def reject(detail="Invalid submission", status=400):
    raise HTTPException(status_code=status, detail=detail)


async def decode_submission(request):
    try:
        payload = await request.json()
    except ValueError:
        reject()
    if not isinstance(payload, dict):
        reject()

    address = payload.get("respondent_email")
    responses = payload.get("answers")
    years = payload.get("age")

    valid_address = (
        isinstance(address, str)
        and address.count("@") == 1
        and "." in address.rsplit("@", 1)[-1]
    )
    valid_answers = (
        isinstance(responses, dict)
        and bool(responses)
        and all(
            isinstance(question, str)
            and bool(question)
            and isinstance(text, str)
            and bool(text.strip())
            for question, text in responses.items()
        )
    )
    if not (
        valid_address
        and valid_answers
        and type(years) is int
        and 18 <= years <= 120
    ):
        reject()
    return address, responses, years


def require_user(header):
    if header is None or not header.strip():
        reject("Invalid request")
    return header


@app.post("/responses")
async def create_response(
    request: Request, x_user_id: str | None = Header(default=None)
):
    owner = require_user(x_user_id)
    address, responses, years = await decode_submission(request)
    number = request.app.state.next_id
    count = len(responses)

    try:
        integrations.track(
            event="survey_response_submitted",
            properties=dict(response_id=number, answer_count=count),
        )
    except Exception:
        log.info("Survey event service unavailable")
        reject("Submission unavailable", 503)

    request.app.state.responses[number] = (owner, address, responses, years)
    request.app.state.next_id = number + 1
    log.info("Response %d created", number)
    return dict(response_id=number, answer_count=count, status="saved")


@app.get("/responses/{response_id}")
def get_response(
    response_id: str, request: Request, x_user_id: str | None = Header(default=None)
):
    owner = require_user(x_user_id)
    if not response_id.isascii() or not response_id.isdigit():
        reject("Response unavailable", 404)
    number = int(response_id)
    entry = request.app.state.responses.get(number)
    if entry is None or entry[0] != owner:
        reject("Response unavailable", 404)

    _, address, responses, years = entry
    log.info("Response %d viewed", number)
    return dict(
        response_id=number,
        respondent_email=address,
        answers=responses,
        age=years,
    )


@app.get("/admin/summary")
def get_summary(request: Request):
    entries = tuple(request.app.state.responses.values())
    log.info("Survey summary viewed")
    return {
        "response_count": len(entries),
        "answer_count": sum(len(entry[2]) for entry in entries),
    }
