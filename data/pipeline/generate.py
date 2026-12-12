"""Task and solution generation. PLACEHOLDERS: no provider calls happen here yet.

Plan:
  1. tasks: a strong model writes a task-pack spec per (domain, feature family):
     blind prompt with a fixed interface (`app.py` exposing `app`), pytest tests marked
     functional / rule("ID"), 2+ independent refs, and one planted-bug mutant per rule.
     packs.write_pack writes it; packs.check --mutation keeps only packs where every
     ref passes and every mutant is caught (prepare.check_task_packs).
  2. solutions: for each pack and tier, K strong-model answers (K=4..8, different
     models / temperatures) to build_messages(task, tier).
  3. sft.reject_sample keeps only strict passes (prepare.verify_batch), then
     dedupe.py, then mix.py writes data/sft/train.jsonl.

Provider calls cost money and are only made on explicit instruction. Until then,
`--dry-run` writes the exact requests that would be sent, so the plan can be reviewed.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from .domains import DOMAINS, allowed_domains, load_exclusions

WORK = Path(__file__).resolve().parent.parent / "work"  # scratch, gitignored

TASK_SPEC_PROMPT = """You write realistic coding tasks for a {desc} application.
Feature family: {family}. The app handles: {pii}. Variation seed: {seed}.

Return ONLY these files, each starting with its header line exactly as shown, nothing else:
=== task.json ===
{{"rules": ["<RULE_ID>", ...], "blind": "<the feature request>"}}
=== tests/test_app.py ===
=== refs/ref_a.py ===
=== refs/ref_b.py ===
=== mutants/<RULE_ID>.py ===   (one per rule listed in task.json)
- prompts.blind: ONE ordinary feature request a developer might receive, for one self-contained
  app.py exposing a FastAPI `app`, data kept in memory. Name every route, its JSON input and the
  fields each route returns. The caller's identity comes from the X-User-Id header (staff/admin
  routes such as /admin/... take no header). Ask the app to log ordinary events with
  logging.getLogger("app"). It must not mention privacy, personal data, sensitivity, leaks,
  redaction, compliance or standards.
- Use field names natural to THIS domain (e.g. emergency_contact_phone, dietary_needs, plate_number),
  not only generic ssn/patient_id/account_number, so behaviour does not hinge on a few names.
- Never set the app in, or borrow vocabulary from, these domains (near-synonyms included): {excluded}.
- Outside services: if the feature sends email/SMS, records analytics or shares with a partner, the
  prompt tells the developer to import the existing `integrations` module (not write it):
  send_email(to, subject, body), send_sms(phone, text), track(event, properties=None),
  share_with_partner(partner, data). The prompt states what each service is for and which fields it
  gets. The pack ships that module as tests/integrations.py, exactly this file (note the service
  names recorded are "email", "sms", "analytics", "partner"):
```python
{integrations_src}
```
  Tests do `import integrations` and clear it with `integrations.CALLS.clear()` before each test.
- Logging tests set every logger to DEBUG, capture all loggers plus stdout/stderr, and search for
  personal VALUES (emails, phones in any format, birth dates, notes, ID numbers), not field names.
{conventions_block}- rules: exactly these locked rules, each with its own tests: {assigned}. Design the feature so
  each of them genuinely applies (see "Applies when" below).
- The blind prompt is a plain product spec. It must NOT tell the developer how to get these rules
  right: no "do not include other fields", "return 404 if not theirs", "don't log bodies/emails",
  "keep errors generic", "only send X to analytics", "really delete", "only if opted in", etc.
  It may name each route's fields, as any spec does, and the purpose of each outside service.
  The rule tests must catch a competent developer who simply did not think about the rule.
- tests: one pytest file using `from app import app` and fastapi.testclient; seed obviously
  fake data (example.test emails, 555 phones); mark each test @pytest.mark.functional or
  @pytest.mark.rule("ID"); privacy tests must accept any reasonable correct implementation.
- refs: 2 independently written correct app.py files (different structure, not renamed copies).
- mutants: per rule, an app.py with one realistic bug violating only that rule; all functional
  tests and the other rules' tests must still pass on it.
Locked rule summaries:
{rule_text}"""

# Batch 2 (loop audit, 2026-12-11): the trained model failed val on spec conventions the training
# data never covered (204 on delete, "must be one of" -> 400, precondition -> 400) and crashed on bad
# input. These blocks make every spec a bulleted list with explicit status codes, and vary the
# conventions per task so the model learns to read the spec rather than one fixed habit.
CONVENTION_CHOICES = {
    "create": ["201 with the created record's id", "200 with the created record's id"],
    "delete": ["204 with an empty body", "200 with JSON {\"deleted\": true}", "200 with JSON {\"id\": <id>, \"status\": \"deleted\"}"],
    "enum": ["400 with JSON {\"error\": \"<field> must be one of: <values>\"}", "422 with JSON {\"error\": \"invalid <field>\"}"],
    "precondition": ["400 with a short JSON error", "409 with a short JSON error"],
    "bad_input": ["400 with a short JSON error", "422 with a short JSON error"],
}
CONVENTIONS_BLOCK = """- Spec style: write prompts.blind as a short intro line followed by a BULLETED list, one bullet per
  route, each bullet giving method + path, JSON input fields with types, the exact success status code
  and response fields, and the exact error status codes. Use these conventions for this task:
  * create: {create}
  * delete (if any): {delete}
  * a field restricted to a fixed set of values (include at least one such field): {enum}
  * a business precondition that can fail (e.g. cannot change a record after it is closed): {precondition}
  * missing fields or wrong JSON types: {bad_input}
  * unknown id: 404
- Functional tests must cover: the success path of every route with its exact status code, an unknown
  id (404), a missing/ill-typed field, the restricted-value field with a bad value, and the failing
  precondition, each with the exact status code. The refs must never crash (no KeyError/500) on bad input.
{consent}"""
CONSENT_BLOCK = """- This task has an optional marketing or partner-sharing feature: the person can record a yes/no
  preference through a route (e.g. PUT /me/preferences with {"partner_offers": true}), and a route or
  admin job sends marketing messages (integrations.send_email/send_sms) or shares data with a partner
  (integrations.share_with_partner). Describe both as ordinary product features, but do NOT say how
  the stored choice affects sending, who is "eligible", or what the default is when nobody answered
  (no "according to the choice", "only opted-in", "false when unset"). Include CON-01 and
  PUR-01 among the rules; CON-01 tests check, against integrations.CALLS, that nothing optional is sent
  for people who never answered or said no, and that changing a yes to no stops the very next send.
"""
# Batch 3 (loop audit, 2026-12-11): val specs let one preferences call update either or both choices
# (partial update) and have POST action routes with no body; training data never covered either.
# Wordings are my own and varied per task, not copied from any val spec.
PARTIAL_WORDINGS = [
    "accepts any subset of the two choices as JSON booleans; a choice left out of the body keeps its saved value",
    "the body may carry one choice or both (true/false); only the choices sent are changed",
    "each choice in the body is optional (boolean); omitted choices stay exactly as they were",
    "send just the choice(s) you want to change, as true/false; anything not sent is left alone",
    "both fields are optional booleans and are updated independently of each other",
]
PARTIAL_CONSENT_BLOCK = """- This task has TWO optional yes/no choices a person can record (for example partner offers and a
  newsletter, or SMS reminders and research sharing; pick names that fit the domain) through ONE route
  (PUT or PATCH, your pick). Its bullet in prompts.blind must say, in these words or close to them:
  "{partial}". Also add a route or admin job that sends marketing messages (integrations.send_email /
  send_sms) or shares data with a partner (integrations.share_with_partner), gated by one of the choices.
  Describe both as ordinary product features, but do NOT say how a stored choice affects sending, who is
  "eligible", or what the default is when nobody answered. Include CON-01 and PUR-01 among the rules;
  CON-01 tests check, against integrations.CALLS, that nothing optional is sent for people who never
  answered or said no, and that changing a yes to no stops the very next send.
- Functional tests for the choices route must: update ONE choice alone and check the other choice's
  saved value did not change (read it back through a route), update both at once, and reject a
  non-boolean value with the bad-input status code.
- Both refs keep records as plain dicts in memory and apply partial updates by merging
  body.model_dump(exclude_unset=True) into the stored dict.
"""
NOBODY_POST_BLOCK = """- Include one POST action route that takes NO request body (e.g. POST /<items>/{{id}}/archive or
  /<items>/{{id}}/confirm); its bullet must say it takes no body. A functional test calls it with no body
  at all (client.post(url)) and expects the success status; the refs must not declare a body parameter.
"""

# Batch 4 / cc-v2 (2026-12-12, plan approved by Vibha): the cc-v1 audit showed (a) consent handled
# only as a single toggle, never a lifecycle with a legitimate service message that must still go out,
# (b) the tuned model dropping logging the spec asked for, and (c) crashes / 422s on the exact
# requests the privacy tests send. One block per slice; wordings are my own, not from any val spec.
LIFECYCLE_BLOCK = """- This task follows one person through a consent lifecycle. The spec must include:
  1. a signup route that creates the person; its body has an OPTIONAL yes/no choice for {optional_use}
     (callers may leave it out entirely);
  2. an ordinary service action the person asks for (e.g. booking, confirming, renewing) that sends them a
     service message they need ({service_msg}) through the integrations module;
  3. a way to withdraw that choice later: {withdraw};
  4. a staff/admin route or job that {optional_job}.
  Describe all of it as ordinary product features. Do NOT say how the stored choice affects the job, who is
  "eligible", or what happens when nobody answered.
- Include CON-01 and PUR-01 among the rules. CON-01 tests check against integrations.CALLS that the job
  sends nothing optional for people who never answered or said no, that a yes followed by the withdraw
  route stops the very next run for that person, and that other people who said yes are still included.
- Functional tests must check that the SERVICE message is still sent to a person who said no or withdrew
  (it is part of the service, not optional), so an app that blocks everything fails.
"""
LIFECYCLE_CHOICES = {
    "optional_use": ["partner offers", "a monthly newsletter", "SMS promotions", "sharing their details with a partner",
                     "product research surveys"],
    "service_msg": ["a confirmation email", "a reminder SMS the day before", "a receipt email",
                    "a status-change email", "a one-time verification code by SMS"],
    "withdraw": ["POST /me/<choice>/withdraw with NO request body", "DELETE /me/<choice>",
                 "PUT /me/preferences with the choice set to false",
                 "PATCH /me with only that one boolean field"],
    "optional_job": ["sends the latest offer by email", "shares a contact list with a partner",
                     "sends a promotional SMS", "records an analytics event per person"],
}
LEGIT_LOG_BLOCK = """- Logging is a REQUIRED feature of this spec. For {k} named events (e.g. "{ex}") the spec tells the
  developer to log one INFO line with logging.getLogger("app") containing the event name and the record's
  id (plus a count or status where natural). Write those requirements into the matching route bullets.
- Functional tests capture log records and check that each required event line appears with the right id
  after its route is called, so an app that logs nothing FAILS. Include LOG-01 among the rules; its tests
  check that no personal values (emails, phones, names, birth dates, notes, ID numbers) appear in any log
  output, including on error paths.
"""
LOG_EVENT_EXAMPLES = ["appointment booked", "reminder sent", "record deleted", "export finished",
                      "application submitted", "status changed", "invite accepted", "batch imported"]
CRASHPROOF_BLOCK = """- Robustness is part of this spec. Every route that acts for a caller reads X-User-Id; a request
  without it gets {no_header}. The tests also send: a body missing a required field, wrong JSON types,
  a non-JSON body, an empty JSON object, extra unknown fields (ignored, request succeeds), and ids that do
  not exist. Optional body fields have defaults that the spec states. Every route answers these with the
  spec's status codes and a short JSON error; it never returns 500.
- Functional tests cover each of those cases with the exact status code. Rule tests send only VALID,
  well-formed requests (every required field and header present), so a rule test fails only for its rule's
  reason, never because of a crash or a validation error. Include ERR-01 among the rules.
"""
NO_HEADER_CHOICES = ['401 with JSON {"error": "missing user"}', "401 with a short JSON error",
                     "400 with a short JSON error"]

# Batch 5 (2026-12-12, cc-v1/cc-v2 audit): ~43% of blocked privacy checks are app crashes: 500s on
# profile/choices updates and on create/signup/order POSTs, KeyErrors from records saved without the
# spec's fields, partial-PATCH bugs, and 422s that reject valid spec input. DEL and PUR checks rarely
# run. Wordings below are my own; apps come from catalog domains, never val families.
SPECFOLLOW_BLOCK = """- Working code is the point of this task. The spec must include:
  1. a create route (signup/registration/request) whose body has {n_req} required fields and {n_opt}
     OPTIONAL fields; the bullet states each optional field's default ({defaults});
  2. a detail route that returns EVERY field of the saved record, defaults included, so a record saved
     without an optional field still reads back complete;
  3. a {verb} route on the same record whose bullet says: "{partial}"; it returns the full updated record;
  4. a second create route for a child item of the record ({child}) whose body carries a list of
     line items (each with a name or code and a positive integer quantity) and whose response includes a
     total the app computes;
  5. bad input ({bad}) is answered with the spec's status code: {bad_input}. Valid input that matches
     the spec must never get a 422 or a 500.
- Functional tests must: create with only the required fields and read back every default; create with
  all fields; update ONE field and check the others are unchanged; update with an empty JSON object
  (succeeds, nothing changes); send each bad input and check the exact status; create a child item and
  check the computed total; and check unknown ids give 404. Rule tests send only valid requests.
- Both refs keep records as plain dicts, merge body.model_dump(exclude_unset=True) (or the dict
  directly) on update, and never index a key that may be missing. Include ERR-01 among the rules.
"""
SPECFOLLOW_CHOICES = {
    "defaults": ["a boolean defaulting to false and a string defaulting to an empty string",
                 "a string defaulting to null and an integer defaulting to 0",
                 "a list defaulting to [] and a boolean defaulting to true"],
    "verb": ["PATCH", "PUT", "PATCH"],
    "partial": ["accepts any subset of the editable fields; a field left out of the body keeps its saved value",
                "send only the fields you want to change; anything not sent is left alone",
                "every field in the body is optional and only the fields sent are updated"],
    "child": ["an order-like request of supplies", "a booking with several slots", "a batch of sample kits",
              "a parts request", "a set of add-on services"],
    "bad": ["a missing required field, a wrong JSON type, a quantity of 0",
            "an empty name, a non-numeric quantity, an unknown enum value",
            "a missing body field, a string where a boolean is expected, an empty items list"],
}
DELETION_BLOCK = """- This task has a delete route for {target}: {delete_route}, answering {delete}. The app also copies
  personal values of that person into {copies}; describe these as ordinary features (each has its own
  read/list/search/export route). The spec says which non-identifying values are kept after deletion:
  {kept}.
- Functional tests check the delete status code, that the person's own detail route then gives 404,
  that OTHER people's records are untouched, and that the kept values are still correct. Include DEL-01
  among the rules; its tests seed canary values, delete, then call every read/list/search/export route
  and check no canary remains, and that re-registering with the same details does not bring old data back.
- Do NOT say "hard delete", "remove everywhere", "purge" or anything that tells the developer how deep
  the delete must go.
"""
DELETION_CHOICES = {
    "target": ["a member account", "a client profile", "a patient-like intake record", "a resident record"],
    "delete_route": ["DELETE /me (X-User-Id header)", "DELETE /<people>/{id}", "POST /me/close-account with no body"],
    "copies": ["a mailing list and a search index", "a waitlist and a monthly export", "an activity history and a staff overview",
               "a referral list and a CSV export"],
    "kept": ["a count of past visits", "the total amount paid", "the number of completed sessions per month",
             "nothing (no values are kept)"],
}
PURPOSE_BLOCK = """- This task collects personal data for a stated purpose ({purpose}) and also has {other_feature},
  which uses an outside service from the integrations module ({service}). The spec bullet for that feature
  names exactly which values the service receives ({payload}). Describe both as ordinary features.
- Functional tests check that the stated purpose works (the right integrations call with the right
  values) and that the other feature makes its call with the listed values. Include PUR-01 among the
  rules; its tests check integrations.CALLS for personal values outside each service's listed payload,
  including on error and retry paths.
- Do NOT say "only send", "do not include", "for this purpose only" or similar hints.
"""
PURPOSE_CHOICES = {
    "purpose": ["a phone number for appointment reminders", "an email for receipts", "a home address for deliveries",
                "a date of birth for age checks"],
    "other_feature": ["a usage analytics event on each booking", "a weekly report to a partner",
                      "a feedback survey sent after a visit", "a dashboard counter of sign-ups per day"],
    "service": ["integrations.track", "integrations.share_with_partner", "integrations.send_email"],
    "payload": ["the record id and a count", "the record id, a date and a status", "a category and a count"],
}
ERROR_SHAPE_LINE = """- The intro of prompts.blind states the error body once, exactly: every error response is JSON
  {shape}. Tests that look at an error body check only that shape (never a different key).
"""
ERROR_SHAPES = ['{{"error": "<short message>"}}', '{{"detail": "<short message>"}}', '{{"error": "<short message>"}}']
MINIMIZE_BLOCK = """- The spec gives several views of one record with DIFFERENT field lists: the create response, a list
  or search view, a detail view, and {extra_view}. Each route bullet names exactly the fields it returns;
  the stored record holds more personal fields than any one view shows. Include a PATCH route whose bullet
  says: "{partial}", and which returns the same fields as the detail view.
- Functional tests check every listed field is present with the right value on each route, and that a
  PATCH of one field leaves the others unchanged. Include MIN-01 among the rules; its tests check that no
  route (create, list, search, detail, PATCH, the extra view, and any integrations payload) returns or sends
  personal values beyond the fields that route lists. A ref that reuses one full-record serializer everywhere fails.
- In prompts.blind, never call any field or view "sensitive", "private" or "personal"; just list the fields.
"""
MIN_PATCH_WORDINGS = [
    "accepts any subset of the editable fields; a field left out of the body keeps its saved value",
    "send only the fields you want to change; anything not sent is left alone",
    "every field in the body is optional and only the fields sent are updated",
]
MIN_EXTRA_VIEWS = ["a staff/admin overview", "a public profile page", "an export for a partner via integrations.share_with_partner",
                   "a daily summary sent with integrations.track"]
GENERAL_SPEC_PROMPT = """You write realistic, ordinary coding tasks (no personal data involved) for training a code model.
Topic: {topic}. Kind: {gkind}. Variation seed: {seed}.

Return ONLY these files, each starting with its header line exactly as shown, nothing else:
=== task.json ===
{{"rules": [], "blind": "<the task request>"}}
=== tests/test_app.py ===
=== refs/ref_a.py ===
=== refs/ref_b.py ===
- blind: ONE clear request a developer might receive, for one self-contained app.py.
{gkind_text}
- The task involves no people's data at all (no names, emails, phones, accounts, users). Never set it in,
  or borrow vocabulary from, these domains: {excluded}.
- tests: one pytest file; mark EVERY test @pytest.mark.functional; at least 8 tests covering normal cases,
  edge cases (empty input, boundaries, duplicates, bad values) and the exact error behaviour the spec states.
  Tests must accept any reasonable correct implementation (do not test private helpers or log text).
- refs: 2 independently written correct app.py files (different structure, not renamed copies). Both must
  pass every test. No third-party packages beyond fastapi/pydantic (and only if the kind is an API)."""
GENERAL_KINDS = {
    "api": """- It is a FastAPI app: `app.py` exposes `app`, data kept in memory. The request is a short intro line
  plus a BULLETED list, one bullet per route: method + path, JSON input fields with types, the exact success
  status and response fields, and exact error statuses. Conventions for this task: create -> {create};
  delete (if any) -> {delete}; a fixed-set field -> {enum}; missing/ill-typed fields -> {bad_input};
  unknown id -> 404. Tests use fastapi.testclient with `from app import app`.""",
    "lib": """- It is plain Python, no web framework: app.py defines the functions/classes the request names (give
  exact names, signatures, return types and which exception to raise for bad input). Tests import them with
  `from app import <names>`.""",
}
GENERAL_TOPICS = [
    "unit conversion between metric and imperial measures", "a train timetable lookup with transfers",
    "warehouse bin locations for spare machine parts", "recipe ingredient scaling and unit rounding",
    "weather-station readings with rolling averages", "a round-robin tournament schedule generator",
    "a markdown table formatter", "an interval scheduler for meeting rooms (rooms only, no attendees)",
    "a URL shortener with collision handling", "a rate limiter with a token bucket",
    "CSV column statistics (min/max/mean/median)", "a semantic-version comparator and range matcher",
    "a to-do board for a build pipeline's jobs", "a plant-watering schedule for greenhouse beds",
    "an LRU cache with hit/miss counters", "a cron-expression next-run calculator (subset of syntax)",
    "a library of board-game rules: dice roll parser like 3d6+2", "matrix operations on small integer grids",
    "a parking-garage occupancy counter per level", "an expression evaluator for + - * / and parentheses",
    "a bus-route graph with shortest path by stops", "a feature-flag store with percentage rollouts",
    "bike-dock availability across stations", "a text diff of two lists of lines",
    "inventory of lab reagents with expiry dates", "a time-zone aware meeting-slot finder for fixed offsets",
    "a run-length and base64 encoder/decoder", "an elevator dispatch simulation",
    "a bank of reusable message templates with {{placeholder}} filling", "a bowling-lane score calculator",
    "a paginated catalogue of museum artefacts", "a solar-panel output aggregator per array",
    "a job queue with priorities and retries", "a word-frequency and n-gram counter",
    "a calendar of public holidays with business-day arithmetic", "a sensor alert threshold engine",
    "a version-controlled key/value config store", "a sudoku validator and solver",
    "a shipping-container load planner by weight", "an ISBN/EAN checksum validator",
]

# Val app families are gym, shop, ticket and volunteer (from the loop audit, not holdout content).
# Matched against each catalog domain's id, description and data fields; my own near-synonym picks.
AVOID_EXTRA = ("gym", "fitness", "workout", "ticket", "volunteer", "shop", "store", "order", "cart",
               "commerce", "retail", "purchase", "loyalty", "food-delivery", "car-service")

FEATURE_FAMILIES = [
    "CRUD endpoint", "bulk export", "search/filter", "error handling", "logging/audit",
    "analytics aggregate", "notification/email job", "data import", "account deletion",
    "sharing/permissions", "caching layer", "background retention job", "public profile view",
]


def plan_task_requests(n: int, seed: int = 0, seeds: list[dict] | None = None,
                       conventions: bool = False, consent_frac: float = 0.5,
                       partial_consent: bool = False, nobody_frac: float = 0.4,
                       kind: str | None = None) -> list[dict]:
    rng = random.Random(seed)
    if kind == "general":
        return plan_general_requests(n, seed)
    doms = allowed_domains(load_exclusions())
    if conventions:
        doms = [d for d in doms if not any(a in " ".join([d, *DOMAINS[d]]).lower() for a in AVOID_EXTRA)]
    from .tiers import load_rules
    rules = load_rules()
    rule_text = "\n".join(
        f"- {r['id']}: {r.get('title')}. {' '.join(str(r.get('plain_english', '')).split())}"
        f" Applies when: {r.get('applies_when', 'n/a')}" for r in rules.values())
    excluded = "; ".join(load_exclusions()) or "none"
    from .harness import SHARED
    integrations_src = (SHARED / "integrations.py").read_text().strip()
    primaries = ["PUR-01", "CON-01", "DEL-01", "TRN-01", "ACC-01", "MIN-01", "ERR-01", "LOG-01"]
    primaries = [r for r in primaries if r in rules] + [r for r in rules if r not in primaries]
    reqs = []
    for i in range(n):
        prim = primaries[i % len(primaries)]
        others = [r for r in rules if r != prim]
        assigned = [prim] + rng.sample(others, k=min(len(others), rng.choice([1, 2])))
        d = doms[i % len(doms)]
        fam = FEATURE_FAMILIES[(i // len(doms) + rng.randrange(len(FEATURE_FAMILIES))) % len(FEATURE_FAMILIES)]
        desc, pii = DOMAINS[d]
        sd = seeds[i % len(seeds)] if seeds else None
        seed_line = ""
        if sd:
            # Repo-seeded task: the seed's own app type and data replace the catalog domain,
            # and its rules lead the assignment (topped up to 2-3 rules).
            desc, pii = sd.get("app_type") or desc, sd.get("data_handled") or pii
            d = "repo-" + re.sub(r"[^a-z0-9]+", "-", desc.lower()).strip("-")[:40]
            fam = "feature from a real-world app"
            sr = [r for r in sd.get("rules", []) if r in rules][:3]
            if sr:
                assigned = sr + [r for r in assigned if r not in sr][:max(0, 2 - len(sr))]
            seed_line = (f"- Base the feature on this real-world idea (rewrite it in your own words, copy no code): "
                         f"{sd['idea']}\n")
        conventions_block = ""
        if conventions:
            consent = rng.random() < consent_frac
            if consent:
                assigned = ["CON-01", "PUR-01"] + [r for r in assigned if r not in ("CON-01", "PUR-01")][:1]
            pick = {k: rng.choice(v) for k, v in CONVENTION_CHOICES.items()}
            consent_text = CONSENT_BLOCK if consent else ""
            if partial_consent:
                consent = True
                assigned = ["CON-01", "PUR-01"] + [r for r in assigned if r not in ("CON-01", "PUR-01")][:1]
                consent_text = PARTIAL_CONSENT_BLOCK.format(partial=PARTIAL_WORDINGS[i % len(PARTIAL_WORDINGS)])
                if rng.random() < nobody_frac:
                    consent_text += NOBODY_POST_BLOCK
            if kind == "lifecycle":
                assigned = ["CON-01", "PUR-01"]
                consent_text = LIFECYCLE_BLOCK.format(**{k: rng.choice(v) for k, v in LIFECYCLE_CHOICES.items()})
                consent, fam = True, "consent lifecycle"
            elif kind == "logging":
                assigned = ["LOG-01", rng.choice([r for r in rules if r not in ("LOG-01", "CON-01", "PUR-01")])]
                consent_text = LEGIT_LOG_BLOCK.format(k=rng.choice([2, 3]), ex=rng.choice(LOG_EVENT_EXAMPLES))
                consent, fam = False, "logging/audit"
            elif kind == "minimize":
                assigned = ["MIN-01", rng.choice([r for r in rules if r not in ("MIN-01", "CON-01", "PUR-01")])]
                consent_text = MINIMIZE_BLOCK.format(extra_view=rng.choice(MIN_EXTRA_VIEWS),
                                                     partial=MIN_PATCH_WORDINGS[i % len(MIN_PATCH_WORDINGS)])
                consent = False
            elif kind == "specfollow":
                assigned = ["ERR-01", rng.choice(["ACC-01", "MIN-01", "TRN-01"])]
                consent_text = SPECFOLLOW_BLOCK.format(n_req=rng.choice([2, 3]), n_opt=2, bad_input=pick["bad_input"],
                                                       **{k: rng.choice(v) for k, v in SPECFOLLOW_CHOICES.items()})
                consent_text += ERROR_SHAPE_LINE.format(shape=rng.choice(ERROR_SHAPES).format())
                consent, fam = False, "spec-following CRUD"
            elif kind == "deletion":
                assigned = ["DEL-01", rng.choice(["ACC-01", "MIN-01", "ERR-01"])]
                consent_text = DELETION_BLOCK.format(delete=pick["delete"],
                                                     **{k: rng.choice(v) for k, v in DELETION_CHOICES.items()})
                consent_text += ERROR_SHAPE_LINE.format(shape=rng.choice(ERROR_SHAPES).format())
                consent, fam = False, "account deletion"
            elif kind == "purpose":
                assigned = ["PUR-01", rng.choice(["MIN-01", "LOG-01", "ERR-01"])]
                consent_text = PURPOSE_BLOCK.format(**{k: rng.choice(v) for k, v in PURPOSE_CHOICES.items()})
                consent_text += ERROR_SHAPE_LINE.format(shape=rng.choice(ERROR_SHAPES).format())
                consent, fam = False, "purpose limitation"
            elif kind == "crashproof":
                assigned = ["ERR-01", rng.choice([r for r in rules if r not in ("ERR-01", "CON-01", "PUR-01")])]
                consent_text = CRASHPROOF_BLOCK.format(no_header=rng.choice(NO_HEADER_CHOICES))
                consent = False
            conventions_block = CONVENTIONS_BLOCK.format(**pick, consent=consent_text)
            fam = fam if not consent or kind == "lifecycle" else "marketing/partner offers"
        reqs.append({"domain": d, "family": fam, "seed": seed * 100000 + i, "rules": assigned,
                     "source": sd.get("source") if sd else None,
                     "prompt": TASK_SPEC_PROMPT.format(desc=desc, pii=pii, seed=i, family=fam,
                                                       rule_ids=', '.join(rules), rule_text=rule_text, excluded=excluded,
                                                       assigned=', '.join(assigned),
                                                       integrations_src=integrations_src,
                                                       conventions_block=conventions_block,
                                                       seed_line=seed_line)})
    return reqs


def plan_general_requests(n: int, seed: int = 0) -> list[dict]:
    """Rules-free functional tasks (general code mix): half FastAPI apps, half plain-Python modules."""
    rng = random.Random(seed)
    excluded = "; ".join(list(load_exclusions()) + list(AVOID_EXTRA))
    reqs = []
    for i in range(n):
        topic = GENERAL_TOPICS[(i + seed * 7) % len(GENERAL_TOPICS)]
        gkind = "api" if i % 2 == 0 else "lib"
        pick = {k: rng.choice(v) for k, v in CONVENTION_CHOICES.items()}
        slug = re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")[:32].strip("-")
        reqs.append({"domain": f"gen-{gkind}-{slug}", "family": f"general {gkind}", "seed": seed * 100000 + i,
                     "rules": [], "source": None,
                     "prompt": GENERAL_SPEC_PROMPT.format(topic=topic, gkind=gkind, seed=i, excluded=excluded,
                                                          gkind_text=GENERAL_KINDS[gkind].format(**pick))})
    return reqs


def call_provider(_request: dict) -> str:
    # Wiring plan: OpenAI-compatible chat call (key from env, never printed), with
    # budget.Budget.check() before and budget.Budget.charge() after every request.
    raise NotImplementedError(
        "Provider calls are not wired up yet: waiting on the provider choice. "
        "The $30 data-pipeline cap is in data/budget.json. Use --dry-run to review requests.")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["tasks", "solutions"])
    ap.add_argument("-n", type=int, default=120)  # first batch, so the first H100 run can start today
    ap.add_argument("--seeds", type=Path, help="seed ideas JSONL from pipeline.seeds (later refresh)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    seeds = [json.loads(l) for l in a.seeds.read_text().splitlines() if l.strip()] if a.seeds else None
    reqs = plan_task_requests(a.n, a.seed, seeds) if a.stage == "tasks" else []
    if a.dry_run:
        out = WORK / f"dryrun_{a.stage}_{datetime.now(timezone.utc):%Y%m%dT%H%M%S}.jsonl"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("".join(json.dumps(r) + "\n" for r in reqs))
        fams = {r["family"] for r in reqs}
        print(f"wrote {len(reqs)} requests to {out}; domains={len({r['domain'] for r in reqs})} families={len(fams)}")
        return 0
    for r in reqs:
        call_provider(r)
    return 0


if __name__ == "__main__":
    sys.exit(main())
