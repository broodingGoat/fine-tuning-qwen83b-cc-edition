# Validation tasks: first batch (DRAFT, built on the draft rules)

Status: draft. All 8 rules (the first 5 plus purpose limitation, consent and
transparency) are still awaiting Vibha's approval, so nothing here
is locked or scored by the training loop yet. These packs prove the rules can be
tested and show where the rule text needs adjusting before it is locked.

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

## Suggested changes to the draft rules before locking

Building real tests showed five places where the rule files promise something
the harness can't do, or could be clearer. These need your OK because they
change rule text.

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

- I wrote both references, all the planted bugs and the "typical drafts".
  The design calls for references from different authors. A second model or
  a council pass should write a third reference per task before freezing.
- Six tasks is a pilot. The plan is about 48 validation tasks. At 6 tasks,
  one task moves the score by about 17 points, so these are for checking the
  scorer, not for measuring a model.
- Isolation is still by convention and hashes, not file permissions: all
  threads run as the same Linux user.
