import logging

from fastapi import Body, FastAPI, Header, HTTPException

import integrations


app = FastAPI()
events = logging.getLogger("app")
entries = []
choices = {}


def find_entry(number, owner):
    for entry in entries:
        if entry["id"] == number and entry["owner"] == owner:
            return entry
    raise HTTPException(404, "Recording not found")


@app.post("/recordings")
def add(
    title: str = Body(...),
    speaker_email: str = Body(...),
    callback_phone: str = Body(...),
    transcript: str = Body(...),
    meeting_notes: str = Body(...),
    x_user_id: str = Header(...),
):
    number = len(entries) + 1
    entries.append(
        {
            "id": number,
            "owner": x_user_id,
            "title": title,
            "speaker_email": speaker_email,
            "callback_phone": callback_phone,
            "transcript": transcript,
            "meeting_notes": meeting_notes,
        }
    )
    events.info("created recording %d", number)
    return {"id": number, "title": title}


@app.get("/recordings/{recording_id}")
def read(recording_id: int, x_user_id: str = Header(...)):
    entry = find_entry(recording_id, x_user_id)
    events.info("read recording %d", recording_id)
    return {
        "id": entry["id"],
        "title": entry["title"],
        "speaker_email": entry["speaker_email"],
        "callback_phone": entry["callback_phone"],
        "transcript": entry["transcript"],
        "meeting_notes": entry["meeting_notes"],
    }


@app.get("/email-copy-preference")
def preference(x_user_id: str = Header(...)):
    events.info("checked email copy preference")
    return {"enabled": choices.get(x_user_id) is True}


@app.put("/email-copy-preference")
def set_preference(enabled: bool = Body(..., embed=True), x_user_id: str = Header(...)):
    choices[x_user_id] = enabled
    events.info("updated email copy preference")
    return {"enabled": enabled}


@app.post("/recordings/{recording_id}/email-copy")
def send_copy(recording_id: int, x_user_id: str = Header(...)):
    entry = find_entry(recording_id, x_user_id)
    if choices.get(x_user_id) is not True:
        events.info("skipped email copy for recording %d", recording_id)
        return {"sent": False}

    integrations.send_email(
        to=entry["speaker_email"],
        subject="Transcript: " + entry["title"],
        body=entry["transcript"],
    )
    events.info("sent email copy for recording %d", recording_id)
    return {"sent": True}
