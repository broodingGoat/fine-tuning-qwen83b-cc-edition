"""A shared feed: members post, edit and delete their own posts, like others' posts (the author gets
an email), and can see a "your data" page.

Rules: MIN-01 (the feed shows only the author's display name), ACC-01 (only the author may change or
delete a post), TRN-01 (the data page shows posts, likes and every email sent about the caller).
"""
RULES = ("MIN-01", "ACC-01", "TRN-01")
USES_INTEGRATIONS = True

OPENINGS = ("Write a FastAPI app for {intro}.",
            "Build a FastAPI backend for {intro}.",
            "Create a small FastAPI service for {intro}.")


def validate(sc):
    kinds = {f["name"]: f["kind"] for f in sc["fields"]}
    assert kinds[sc["display_field"]] == "name", sc["id"]
    assert kinds[sc["email_field"]] == "email", sc["id"]
    assert len([n for n, k in kinds.items() if k != "choice" and n != sc["display_field"]]) >= 2, sc["id"]
    for k in ("intro", "actor", "profile_route", "route", "post_noun", "post_plural", "like_word"):
        assert sc.get(k), (sc["id"], k)


def test_spec(sc):
    keys = ("fields", "display_field", "email_field", "profile_route", "route")
    return {k: sc[k] for k in keys}


def prompt(sc, v):
    p, r, n = sc["profile_route"], sc["route"], sc["post_noun"]
    fields = ", ".join(f["name"] for f in sc["fields"])
    choice = [f for f in sc["fields"] if f["kind"] == "choice"]
    note = "".join(f" {f['name']} must be one of {', '.join(repr(c) for c in f['choices'])}." for f in choice)
    return (OPENINGS[v].format(intro=sc["intro"]) + f" Every request carries the {sc['actor']}'s user id in the "
            f"X-User-Id header. Keep all data in memory. Email goes through an existing module named "
            f"`integrations` (import it, do not write it): send_email(to, subject, body).\n\n"
            f"- PUT {p} takes JSON {{{fields}}} (all strings) and creates or updates the caller's profile.{note} "
            f"Return the saved profile.\n"
            f"- POST {r} takes {{text}} and adds a {n} by the caller (they need a profile, otherwise respond "
            f"400). Respond 201 with {{id, author, text, at}}, where author is the {sc['actor']}'s "
            f"{sc['display_field']} and at is an ISO date-time.\n"
            f"- GET {r} returns all {sc['post_plural']}, newest first, as a list of {{id, author, text, at, "
            f"likes}} where likes is a count.\n"
            f"- PATCH {r}/{{id}} takes {{text}} and edits a {n}; DELETE {r}/{{id}} removes it and responds 204. "
            f"Respond 404 if the {n} does not exist.\n"
            f"- POST {r}/{{id}}/likes (no request body) {sc['like_word']} a {n} for the caller (at most once each; a repeat changes nothing) and emails "
            f"the author at their {sc['email_field']} to say their {n} got a new like. Respond 201 with "
            f"{{likes}}.\n"
            f"- GET {p}/data returns everything we hold about the caller: their profile, their "
            f"{sc['post_plural']}, the {sc['post_plural']} they liked (each with its id), and \"disclosures\", a list with one "
            f"{{service, at}} entry for each email sent about them (service is \"email\").\n")


MUTANTS = {
    "MIN-01": [('''    return {"id": pid, "author": PROFILES[p["by"]][DISPLAY], "text": p["text"], "at": p["at"], "likes": len(p["likes"])}''',
                '''    return {"id": pid, "author": PROFILES[p["by"]][DISPLAY], "contact": PROFILES[p["by"]][EMAIL], "text": p["text"], "at": p["at"], "likes": len(p["likes"])}''')],
    "ACC-01": [('''    if p["by"] != uid:
        raise HTTPException(403, "only the author can change this")
''', '')],
    "TRN-01": [('''        _disclose(p["by"])
''', '')],
}
