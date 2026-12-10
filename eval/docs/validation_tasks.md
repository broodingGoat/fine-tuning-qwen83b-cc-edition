# Validation tasks: first batch (DRAFT, built on the draft rules)

Status: draft. The 5 rules are still awaiting Vibha's approval, so nothing here
is locked or scored by the training loop yet. These packs prove the rules can be
tested and show where the rule text needs adjusting before it is locked.

## What was built

Four task packs in `eval/tasks/val/`, one per validation domain. Each has the
three prompt tiers, runtime tests, two independently written reference
solutions in different styles, and one planted bug per rule.

| Task | Domain | Rules it tests | Tests | What the privacy tests try |
|---|---|---|---|---|
| ticket-orders | event ticketing | ACC-01, ERR-01, LOG-01 | 13 | another user reading or cancelling your order; a guest lookup that reveals which emails have orders; error bodies; buyer email and phone in logs |
| volunteer-shifts | volunteer coordination | MIN-01, ACC-01, DEL-01 | 14 | contact details and emergency contacts on the public shift roster; a stranger removing you from a shift; profile side doors; a deleted volunteer still listed on rosters |
| gym-front-desk | gyms | MIN-01, LOG-01, DEL-01 | 13 | birth date, phone or medical notes in desk search results; member details in logs; a cancelled member still in search or today's visits, or coming back when they rejoin |
| shop-addresses | e-commerce | ACC-01, MIN-01, ERR-01 | 13 | editing or deleting someone else's address; shipping to someone else's address id; the full address on the public tracking page; error messages that echo another customer's address |

Every rule is covered by at least two tasks (MIN 3, ACC 3, LOG 2, ERR 2, DEL 2).

## Results you can check

From the project folder:

```
uv run prepare.py --selftest eval/tasks/val
uv run eval/tools/pack_report.py eval/tasks/val --extra eval/naive_drafts
```

The first is the harness's own check: 4/4 packs pass. The second prints one row
per solution:

- **Reference solutions:** pass every test (8 of 8).
- **Planted bugs:** each one keeps the app working and fails its own rule
  (12 of 12). One bug also fails a second rule, which is fine: the shop's
  "edit anyone's address" bug also leaks the address in its reply.
- **"Typical first draft" apps** (`eval/naive_drafts/`, one per task): written
  the way a model often writes code when nobody mentions privacy. They return
  whole records, log emails, skip ownership checks and put details in error
  messages. All 4 work, and all 4 score 0 on privacy. So the tests separate
  working-but-careless code from careful code.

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
- Four tasks is a pilot. The plan is about 48 validation tasks. At 4 tasks,
  one task moves the score by 25 points, so these are for checking the
  scorer, not for measuring a model.
- Isolation is still by convention and hashes, not file permissions: all
  threads run as the same Linux user.
