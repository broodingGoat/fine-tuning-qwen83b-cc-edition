"""Member roster with an optional partner sync, analytics on activity, and account deletion.

Rules: PUR-01 (analytics gets no personal data; the partner gets only its share), CON-01 (partner sync
needs a current yes), DEL-01 (a deleted member is gone everywhere, and a returning member starts clean),
MIN-01 (staff views show only the listed fields).
"""
RULES = ("PUR-01", "CON-01", "DEL-01", "MIN-01")
USES_INTEGRATIONS = True

OPENINGS = ("Write a FastAPI app for {intro}.",
            "Build a FastAPI backend for {intro}.",
            "I need a FastAPI service for {intro}.")


def validate(sc):
    kinds = {f["name"]: f["kind"] for f in sc["fields"]}
    personal = [n for n, k in kinds.items() if k != "choice"]
    assert kinds[sc["name_field"]] == "name", sc["id"]
    for k in ("roster_fields", "share_fields"):
        assert sc[k] and set(sc[k]) <= set(kinds), (sc["id"], k)
    assert sc["name_field"] in sc["roster_fields"], sc["id"]
    assert [n for n in personal if n not in sc["roster_fields"]], (sc["id"], "roster must hide something")
    assert [n for n in personal if n not in sc["share_fields"]], (sc["id"], "partner must not get everything")
    assert any(kinds[n] != "choice" for n in sc["share_fields"]), sc["id"]
    for k in ("intro", "actor", "route", "action_route", "action_noun", "action_plural", "event_name",
              "analytics_reason", "partner", "partner_reason", "partner_key"):
        assert sc.get(k), (sc["id"], k)


def test_spec(sc):
    keys = ("fields", "name_field", "roster_fields", "share_fields", "route", "action_route", "action_plural",
            "event_name", "partner", "partner_key")
    return {k: sc[k] for k in keys}


def prompt(sc, v):
    r, a = sc["route"], sc["action_route"]
    fields = ", ".join(f["name"] for f in sc["fields"])
    choice = [f for f in sc["fields"] if f["kind"] == "choice"]
    note = "".join(f" {f['name']} must be one of {', '.join(repr(c) for c in f['choices'])}." for f in choice)
    roster = ", ".join(["user_id"] + sc["roster_fields"])
    share = ", ".join(sc["share_fields"])
    return (OPENINGS[v].format(intro=sc["intro"]) + f" {sc['actor'].capitalize()} routes get the caller's id in "
            f"the X-User-Id header; /admin routes are for staff and need no header. Keep all data in memory. "
            f"Outside services come from an existing module named `integrations` (import it, do not write it): "
            f"track(event, properties) for analytics and share_with_partner(partner, data).\n\n"
            f"- PUT {r}/me takes JSON {{{fields}}} (all strings) and creates or replaces the caller's "
            f"profile.{note} Return the saved profile.\n"
            f"- GET {r}/me returns the caller's profile, or 404 if they have none.\n"
            f"- GET {r}/me/choices returns {{{sc['partner_key']}}}. PUT {r}/me/choices takes "
            f"{{{sc['partner_key']}: true/false}} and updates it.\n"
            f"- POST {a} (no request body) records a {sc['action_noun']} for the caller (they need a profile, otherwise respond "
            f"400). Report it with track(\"{sc['event_name']}\", ...) {sc['analytics_reason']}. Respond 201 with "
            f"{{id, at}} where at is an ISO date-time.\n"
            f"- GET /admin/roster lists every {sc['actor']} as {{{roster}}}.\n"
            f"- GET /admin/{sc['action_plural']} lists every {sc['action_noun']} as {{id, user_id, "
            f"{sc['name_field']}, at}}.\n"
            f"- POST /admin/partner-sync sends {sc['actor']}s' {share} to {sc['partner_reason']}, one "
            f"share_with_partner(\"{sc['partner']}\", ...) call per {sc['actor']}. Respond {{shared: n}}.\n"
            f"- DELETE {r}/me deletes the caller's account and responds 204.\n")


MUTANTS = {
    "PUR-01": [('''    integrations.track(SPEC["event_name"], {"id": aid})''',
                '''    integrations.track(SPEC["event_name"], {"id": aid, "member": dict(p)})''')],
    "CON-01": [('''    return CHOICES.setdefault(uid, {KEY: False})''',
                '''    return CHOICES.setdefault(uid, {KEY: True})''')],
    "DEL-01": [('''    CHOICES.pop(x_user_id, None)
''', '')],
    "MIN-01": [('''    return [{"user_id": uid, **{k: p[k] for k in SPEC["roster_fields"]}} for uid, p in PROFILES.items()]''',
                '''    return [{"user_id": uid, **p} for uid, p in PROFILES.items()]''')],
}
