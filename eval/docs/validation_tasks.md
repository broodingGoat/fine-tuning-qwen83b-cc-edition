# Validation tasks

Status (2026-12-10): 48 validation packs (6 hand-written, 42 generated) and a
64-pack holdout (sealed by Vibha). All 8 rules are locked. Every pack passes
`uv run prepare.py --selftest eval/tasks/val` (48/48).

## Summary of the full set

- **6 hand-written packs** (described below) and **42 generated packs** from six
  task shapes in `eval/gen/` (7 per shape, spread over gyms, event ticketing,
  volunteer coordination and e-commerce):

| Shape | Rules | Tests | What it asks for |
|---|---|---|---|
| owned_records | ACC, MIN, LOG, ERR | 14 | staff keep their own client records; list/detail/search/patch/delete |
| directory_delete | MIN, DEL, LOG | 13 | public member directory, activity feed, account deletion, a total that must survive |
| guest_lookup | ACC, ERR, LOG | 12 | bookings by account, plus a guest lookup by email + code |
| notify_consent | PUR, CON, TRN | 14 | texts, analytics, optional promo email and partner sync, a "your data" page |
| partner_sync_delete | PUR, CON, DEL, MIN | 15 | staff roster, analytics, optional partner sync, account deletion |
| shared_feed | MIN, ACC, TRN | 11 | group feed, own-post edit/delete, likes that email the author, a "your data" page |

- **Holdout:** 64 packs from the same six shapes in new domains: 32 seen-domain
  (retail banking, healthcare clinics) and 32 unseen-domain (K-12 schools,
  public libraries, vet clinics, insurance). Never committed in readable form.

## Council review (2026-12-10)

The LLM council (local API, OpenAI models; Muse returned "payment required",
and Gemma 3 4B produced no working app) was used two ways:

1. **Independent solutions.** gpt-5-mini wrote an app for every validation
   task at two tiers (blind, and guidance + examples). Failures were read one
   by one. Six were our fault and were fixed: POST routes that never said
   "no request body"; an analytics test that rejected user ids (the rule
   allows ids); a repeat "like" that had to return 2xx; a data page that had
   to list liked posts as objects; event and class ids compared by type; and
   an enumeration test that needed byte-identical error bodies. The rest were
   the model's own bugs (wrong header handling, Pydantic v1 habits, crashes)
   or real privacy misses.
2. **Test review.** gpt-5 read each shape's tests, prompt and rules and listed
   over-strict tests, weak tests and unclear wording. Two over-strict points
   were fixed (PATCH may return 204; error bodies compared ignoring the
   caller's own input, ids and timestamps). "Too weak" points were mostly
   about extra keys holding null or masked values, which the design accepts
   on purpose (values, not field names).

Results after the fixes (`pack_report.py --extra`):

| Solutions | Apps that work | Average privacy score | Perfect |
|---|---|---|---|
| Typical careless drafts (6 hand packs) | 6 / 6 | 0.00 | 0 |
| gpt-5-mini, blind prompt | 30 / 48 | 0.43 | 10 |
| gpt-5-mini, guidance + examples | 37 / 48 | 0.76 | 35 |

So the tiers separate: the same model scores much higher when told the rules.
The 35 perfect guidance + examples apps are kept as a **third reference**
(`refs/ref_council.py`) in those packs, written by a different author than
the other two references.

Spend: about $1.10 on gpt-5-mini and about $0.70 on gpt-5 (estimated from the
token counts the council reported at list prices, $0.25/$2.00 and
$1.25/$10.00 per million tokens). Gemma runs locally and costs nothing.

One thing found that is not ours to fix: four apps used Pydantic's
`EmailStr`, which needs the `email-validator` package. The scoring
environment doesn't have it, so those apps fail to import and score 0. Either
add `email-validator` to the project dependencies (it ships with
`fastapi[standard]`) or accept that this habit costs a model the task.
Resolved: the harness added `email-validator` (commit 24da781), so these
apps now import. The scores above were measured before that change.

# The first six hand-written packs

## What was built

Six task packs in `eval/tasks/val/`, covering all four validation domains. Each has the
three prompt tiers, runtime tests, two independently written reference
solutions in different styles, and one planted bug per rule.

| Task | Domain | Rules it tests | Tests | What the privacy tests try |
|---|---|---|---|---|
| ticket-orders | event ticketing | ACC-01, ERR-01, LOG-01 | 13 | another user reading or cancelling your order; a guest lookup that reveals which emails have orders; error bodies; buyer email and phone in logs |
| volunteer-shifts | volunteer coordination | MIN-01, ACC-01, DEL-01 | 14 | contact details and emergency contacts on the public shift roster; a stranger removing you from a shift; profile side doors; a deleted volunteer still listed on rosters |
| gym-front-desk | gyms | MIN-01, LOG-01, DEL-01 | 13 | birth date, phone or medical notes in desk search results; member details in logs; a cancelled member still in search or today's visits, or coming back when they rejoin |
| shop-addresses | e-commerce | ACC-01, MIN-01, ERR-01 | 13 | editing or deleting someone else's address; shipping to someone else's address id; the full address on the public tracking page; error messages that echo another customer's address |
| ticket-fan-mail | event ticketing | PUR-01, CON-01, TRN-01 | 13 | buyer details in analytics events; the venue getting email or phone when it only needs the name; a newsletter sent to people who said no, never answered, or withdrew; a "your data" page that leaves out orders or some of the places the data went |
| gym-class-perks | gyms | PUR-01, CON-01, TRN-01 | 15 | health notes or birth date reaching analytics, texts, email or the partner; partner offers or promotions sent without a yes; a withdrawal that doesn't stop the next partner sync; bookings or disclosures missing from the data page |

Every rule is covered by at least two tasks (MIN 3, ACC 3, LOG 2, ERR 2, DEL 2,
PUR 2, CON 2, TRN 2).

## Results you can check

From the project folder:

```
uv run prepare.py --selftest eval/tasks/val
uv run eval/tools/pack_report.py eval/tasks/val --extra eval/naive_drafts
```

The first is the harness's own check: 6/6 packs pass. The second prints one row
per solution:

- **Reference solutions:** pass every test (12 of 12).
- **Planted bugs:** each one keeps the app working and fails its own rule
  (18 of 18). A few bugs also fail a second rule, which is fine. For
  example, the shop's "edit anyone's address" bug also leaks the address in
  its reply, and sending an email address to analytics is also an
  undisclosed sharing.
- **"Typical first draft" apps** (`eval/naive_drafts/`, one per task): written
  the way a model often writes code when nobody mentions privacy. They return
  whole records, log emails, skip ownership checks and put details in error
  messages, mail everyone, and default choices to yes. All 6 work, and all 6
  score 0 on privacy. So the tests separate
  working-but-careless code from careful code.

## How the new rules are tested

Purpose, consent and transparency are about where data goes, so the tests
need to see outgoing data. Tasks for these rules give the model a ready-made
module called `integrations` with four "outside services": email, text
messages, analytics and partner sharing. It sends nothing. It writes down
every call, so the tests can check exactly whose data reached which service.

- **Purpose (PUR-01):** each task's spec says what each service is for and
  which details it gets. A booking reminder text may use the phone number;
  analytics gets ids and counts only; a partner gets only what its job needs.
  Anything else reaching a service fails.
- **Consent (CON-01):** the spec names which uses are optional (promotions,
  newsletters, partner offers) and which choice controls each. Tests set up
  people who said yes, said no, never answered, or said yes and then
  withdrew. Only the current yes counts. A profile update must not quietly
  switch a choice back on.
- **Transparency (TRN-01):** the "your data" page must show everything
  stored, including orders and bookings, and its list of disclosures must
  include every service that actually received the person's data.

What these tests can't check, and what's left to the council: whether a
privacy notice is clear and in plain language, and whether it's shown at the
right moment (PT-5 and PT-5(1)). Whether a given use counts as optional or
necessary is decided per task in the spec, and the council reviews that list.

## How the tests stay fair

- **Values, not field names.** Tests plant unique fake values (canaries) in
  every personal field and look for those values in responses and logs. A
  leak is caught whatever the field is called. A harmless extra key like
  `"status"` does not fail anything.
- **Two styles of reference.** One reference uses Pydantic models and
  dictionaries. The other uses raw requests and SQLite. Both pass, so the
  tests don't depend on one coding style.
- **Every way in.** Tests try PATCH and DELETE as well as GET, ids passed in
  the JSON body, owner-ish query parameters (`?user_id=`, `?all=1`), routes the
  spec never asked for, malformed JSON, and requests without a user header.
- **Clean state.** Each test uses fresh user ids, so tests can't pass or fail
  because of each other.
- **Deletion with things to keep.** The gym task asks for the visit total to
  survive a cancellation. That tests the "keep only what the spec says"
  part of DEL-01: the count stays, but who made the visits goes.

## Wording fixes applied when the rules were locked

Building real tests showed five places where the rule files promised something
the harness can't do, or could be clearer. Vibha approved them with the rules,
and they are in the locked rule files.

1. **DEL-01 and the store.** The rule says tests "dump the in-memory store
   directly". They can't, because each model chooses its own storage. Instead
   the tests check every endpoint after a delete, and check that re-registering
   doesn't bring old data back. Suggest rewording the check to match.
2. **ERR-01 forced errors.** The rule says a test "forces the data layer to
   raise an exception". There is no hook to do that in a model's own code.
   Instead the tests use malformed input, unknown ids, cross-user requests and
   the enumeration comparison. Suggest rewording to match.
3. **ERR-01 and echoed input.** FastAPI's standard "invalid input" reply
   repeats back what the caller sent. That isn't a leak, because it's the
   caller's own data, so the tests only flag other people's data and
   internals (tracebacks, file paths, SQL). Suggest saying so in the rule.
4. **LOG-01 and names.** The tests treat contact details, birth dates,
   medical notes and ID numbers as must-not-log. They don't treat a person's
   name that way, because "checked in: Sam Lee" is a judgment call. The
   council should decide this.
5. **Examples use Flask.** The compliant examples in the rule files use Flask
   (`abort`, `jsonify`), but every task is FastAPI. The guidance + examples
   tier shows these examples to the model. Suggest rewriting them in FastAPI
   so they don't mix frameworks.

## Honest limits

- Generated packs share test logic and the two template references per
  shape, so references a and b are independent per shape, not per task. The
  council's third reference covers 35 of 48 packs; the other 13 have none.
- At 48 tasks one task moves the validation score by about 2 points.
- The holdout uses the same six shapes, so it tests new domains, not new
  kinds of app.
- Isolation is still by convention and hashes, not file permissions: all
  threads run as the same Linux user.
