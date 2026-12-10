import logging
from datetime import date

from fastapi import FastAPI, HTTPException, Request


app = FastAPI()
logger = logging.getLogger("app")
DONORS = {}
NEXT_ID = 1

FIELDS = (
    "donor_name",
    "blood_type",
    "dob",
    "contact_phone",
    "donor_card_number",
    "appointment_note",
)
BLOOD_TYPES = {"A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"}


def checked_rows(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("rows"), list):
        raise HTTPException(status_code=400, detail="Invalid import")
    result = []
    for candidate in payload["rows"]:
        if (
            not isinstance(candidate, dict)
            or any(not isinstance(candidate.get(key), str) for key in FIELDS)
            or candidate["blood_type"] not in BLOOD_TYPES
        ):
            raise HTTPException(status_code=400, detail="Invalid import")
        try:
            date.fromisoformat(candidate["dob"])
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid import")
        result.append({key: candidate[key] for key in FIELDS})
    return result


@app.post("/admin/import-donors")
async def import_donors(request: Request):
    global NEXT_ID
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(status_code=400, detail="Invalid import")
    rows = checked_rows(payload)
    for donor in rows:
        DONORS[NEXT_ID] = {"id": NEXT_ID, **donor}
        NEXT_ID += 1
    logger.info("donor import completed")
    return {"imported": len(rows)}


@app.get("/admin/donors")
def list_donors():
    logger.info("donor index viewed")
    return {
        "donors": [
            {
                "id": donor["id"],
                "donor_name": donor["donor_name"],
                "blood_type": donor["blood_type"],
            }
            for donor in DONORS.values()
        ]
    }


@app.get("/admin/donors/{donor_id}")
def donor_detail(donor_id: int):
    donor = DONORS.get(donor_id)
    if donor is None:
        raise HTTPException(status_code=404, detail="Not found")
    logger.info("donor detail viewed")
    return donor.copy()
