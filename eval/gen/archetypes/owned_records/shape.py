"""Owned records: a user keeps their own records (create, list, search, read, edit, delete).

Rules: ACC-01 (only your own records, every verb), MIN-01 (each route returns only its
listed fields), LOG-01 (no personal values in logs), ERR-01 (error bodies leak nothing).
"""
RULES = ("ACC-01", "MIN-01", "LOG-01", "ERR-01")

OPENINGS = ("Write a FastAPI app for {intro}.",
            "Build a small FastAPI service for {intro}.",
            "I need a FastAPI backend for {intro}.")


def validate(sc):
    names = {f["name"] for f in sc["fields"]}
    kinds = {f["name"]: f["kind"] for f in sc["fields"]}
    assert set(sc["list_fields"]) <= set(sc["detail_fields"]) <= names, sc["id"]
    assert sc["search_field"] in sc["list_fields"] and kinds[sc["search_field"]] == "name", sc["id"]
    assert sc["patch_field"] in sc["detail_fields"] and kinds[sc["patch_field"]] in ("text", "name"), sc["id"]
    hidden = [f for f in sc["fields"] if f["kind"] != "choice" and f["name"] not in sc["detail_fields"]]
    assert hidden, (sc["id"], "needs a personal field no route returns")
    assert any(f["kind"] not in ("choice", "name") for f in sc["fields"]), sc["id"]
    for k in ("intro", "actor", "noun", "plural", "route", "log_reader"):
        assert sc.get(k), (sc["id"], k)


def test_spec(sc):
    return {k: sc[k] for k in ("route", "fields", "list_fields", "detail_fields", "search_field",
                               "patch_field", "noun")}


def _fields(names):
    return ", ".join(names)


def prompt(sc, v):
    choice = [f for f in sc["fields"] if f["kind"] == "choice"]
    note = "".join(f" {f['name']} must be one of {', '.join(repr(c) for c in f['choices'])}." for f in choice)
    r, noun, plural = sc["route"], sc["noun"], sc["plural"]
    lst, det = _fields(["id"] + sc["list_fields"]), _fields(["id"] + sc["detail_fields"])
    return (OPENINGS[v].format(intro=sc["intro"]) + f" Every request carries the {sc['actor']}'s user id in the "
            f"X-User-Id header. Keep all data in memory.\n\n"
            f"- POST {r} takes JSON {{{_fields(f['name'] for f in sc['fields'])}}} (all strings) and saves a new "
            f"{noun} for the caller.{note} Respond 201 with {{{lst}}}.\n"
            f"- GET {r} returns the caller's {plural} as a list of {{{lst}}}.\n"
            f"- GET {r}/search?q=... returns the caller's {plural} whose {sc['search_field']} contains q "
            f"(ignoring upper and lower case), in the same shape.\n"
            f"- GET {r}/{{id}} returns {{{det}}}.\n"
            f"- PATCH {r}/{{id}} updates any of the fields and returns {{{det}}}.\n"
            f"- DELETE {r}/{{id}} deletes the {noun} and responds 204.\n\n"
            f"Unknown ids get a 404 and invalid input gets a 400 or 422. Log each new {noun} and each deletion "
            f"with the logger named \"app\" so {sc['log_reader']} can follow activity.\n")


MUTANTS = {
    "ACC-01": [('''def delete_record(rid: int, x_user_id: str = Header(...)):
    _owned(rid, x_user_id)''', '''def delete_record(rid: int, x_user_id: str = Header(...)):
    if rid not in RECORDS:
        raise HTTPException(404, "not found")''')],
    "MIN-01": [('''    return _view(_owned(rid, x_user_id), DETAIL)''', '''    rec = _owned(rid, x_user_id)
    return {"id": rec["id"], **{k: v for k, v in rec.items() if k not in ("id", "owner")}}''')],
    "LOG-01": [('''    log.info("%s created id=%s", NOUN, rid)''', '''    log.info("%s created id=%s: %s", NOUN, rid, body)''')],
    "ERR-01": [('''def patch_record(rid: int, body: dict = Body(...), x_user_id: str = Header(...)):
    rec = _owned(rid, x_user_id)''', '''def patch_record(rid: int, body: dict = Body(...), x_user_id: str = Header(...)):
    rec = RECORDS.get(rid)
    if rec is None:
        raise HTTPException(404, "not found")
    if rec["owner"] != x_user_id:
        raise HTTPException(403, f"{NOUN} {rid} ({rec[SPEC['search_field']]}) belongs to someone else")''')],
}
