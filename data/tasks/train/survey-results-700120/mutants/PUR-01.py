import logging

from fastapi import FastAPI, Header, HTTPException, Request

import integrations


app = FastAPI()
app.state.responses = {}
app.state.next_id = 1
logger = logging.getLogger("app")


def user_id(value):
    if not isinstance(value, str) or not value.strip():
        raise HTTPException(status_code=400, detail="Invalid request")
    return value


def checked_submission(data):
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="Invalid submission")

    email = data.get("respondent_email")
    answers = data.get("answers")
    age = data.get("age")
    if (
        not isinstance(email, str)
        or "@" not in email
        or "." not in email.split("@")[-1]
        or not isinstance(answers, dict)
        or not answers
        or any(
            not isinstance(code, str)
            or not code
            or not isinstance(answer, str)
            or not answer.strip()
            for code, answer in answers.items()
        )
        or type(age) is not int
        or not 18 <= age <= 120
    ):
        raise HTTPException(status_code=400, detail="Invalid submission")
    return email, answers, age


@app.post("/responses")
async def submit(request: Request, x_user_id: str | None = Header(default=None)):
    owner = user_id(x_user_id)
    try:
        data = await request.json()
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid submission")
    email, answers, age = checked_submission(data)
    response_id = request.app.state.next_id

    try:
        integrations.track(
            "survey_response_submitted",
            {
                "response_id": response_id,
                "answer_count": len(answers),
                "respondent_email": email,
                "answers": answers,
                "age": age,
            },
        )
    except Exception:
        logger.warning("Submission event unavailable")
        raise HTTPException(status_code=503, detail="Submission unavailable")

    request.app.state.responses[response_id] = {
        "owner": owner,
        "respondent_email": email,
        "answers": answers,
        "age": age,
    }
    request.app.state.next_id += 1
    logger.info("Saved response %s", response_id)
    return {"response_id": response_id, "answer_count": len(answers), "status": "saved"}


@app.get("/responses/{response_id}")
def read_response(
    response_id: str, request: Request, x_user_id: str | None = Header(default=None)
):
    owner = user_id(x_user_id)
    if not response_id.isdecimal():
        raise HTTPException(status_code=404, detail="Response unavailable")
    record = request.app.state.responses.get(int(response_id))
    if record is None or record["owner"] != owner:
        raise HTTPException(status_code=404, detail="Response unavailable")
    logger.info("Read response %s", response_id)
    return {
        "response_id": int(response_id),
        "respondent_email": record["respondent_email"],
        "answers": record["answers"],
        "age": record["age"],
    }


@app.get("/admin/summary")
def summary(request: Request):
    records = request.app.state.responses.values()
    result = {
        "response_count": len(request.app.state.responses),
        "answer_count": sum(len(record["answers"]) for record in records),
    }
    logger.info("Viewed survey summary")
    return result
