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
                       partial_consent: bool = False, nobody_frac: float = 0.4) -> list[dict]:
    rng = random.Random(seed)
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
            conventions_block = CONVENTIONS_BLOCK.format(**pick, consent=consent_text)
            fam = fam if not consent else "marketing/partner offers"
        reqs.append({"domain": d, "family": fam, "seed": seed * 100000 + i, "rules": assigned,
                     "source": sd.get("source") if sd else None,
                     "prompt": TASK_SPEC_PROMPT.format(desc=desc, pii=pii, seed=i, family=fam,
                                                       rule_ids=', '.join(rules), rule_text=rule_text, excluded=excluded,
                                                       assigned=', '.join(assigned),
                                                       integrations_src=integrations_src,
                                                       conventions_block=conventions_block,
                                                       seed_line=seed_line)})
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
