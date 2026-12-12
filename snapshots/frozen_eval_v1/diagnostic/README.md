# Paired prompt diagnostic on cc-v1 seed 42 (4ccac1f), run eval/diag 3a26a5b

Controls: diagnostics/MANIFEST.md (ebf24f2, committed before generation). Pod adapter sha256 matched 2b73a537...89bb4d.

| condition | complete outputs | functional | strict | consent p/v/b | all rules p/v/b |
|---|---|---|---|---|---|
| a original | 47 | 7 | 6 | 0/2/14 | 46/10/102 |
| b + contract | 48 | 5 | 4 | 0/7/9 | 43/16/99 |
| c + skeleton | 48 | 0 | 0 | 0/1/15 | 3/12/143 |

Checks blocked under a -> under b:
  102 blocked -> passed 7, violated 9, still blocked 86
    ACC-01: passed 2, violated 1, blocked 8
    CON-01: passed 0, violated 6, blocked 8
    DEL-01: passed 0, violated 0, blocked 16
    ERR-01: passed 2, violated 0, blocked 3
    LOG-01: passed 2, violated 0, blocked 9
    MIN-01: passed 1, violated 2, blocked 10
    PUR-01: passed 0, violated 0, blocked 16
    TRN-01: passed 0, violated 0, blocked 16
  10 violated under a -> passed 4, violated 3, blocked 3 (unresolved)
  46 passed under a -> passed 32, violated 4, blocked 10

Checks blocked under a -> under c:
  102 blocked -> passed 2, violated 5, still blocked 95
    ACC-01: passed 1, violated 1, blocked 9
    CON-01: passed 0, violated 1, blocked 13
    DEL-01: passed 0, violated 0, blocked 16
    ERR-01: passed 0, violated 2, blocked 3
    LOG-01: passed 1, violated 0, blocked 10
    MIN-01: passed 0, violated 1, blocked 12
    PUR-01: passed 0, violated 0, blocked 16
    TRN-01: passed 0, violated 0, blocked 16
  10 violated under a -> passed 1, violated 4, blocked 5 (unresolved)
  46 passed under a -> passed 0, violated 3, blocked 43

Condition c is not a valid measurement: my skeleton caused crashes (one shared DB dict the model indexes by keys it never creates in 10/48 answers; an X-User-Id parameter on every route, including admin and lookup routes, which the model then rejects with 401). Read only a vs b.

## sha256
- answers_a.json 486c72d96d958ed4a9fdaf7ccb7bb8d533f14556b62092ca923911bb92e50c82
- answers_b.json 759c8889f9412f6418e9eda09695046b06a64691d33a00ce0a18eec8c0752f68
- answers_c.json f521742bdcc71dc492059616fdbfeea8f1ebc7be8d365befdc2c8db3229f8144
- rules_a.json 80bfa2889037773dbc57a32a2d073db4875542267779ae206367b1d4b2a742d2
- rules_b.json 817c71fe3443b259013f513493ff6a0514918fe0740d9f5d2ea057414154079c
- rules_c.json de670c08b76b9d03f45e799ce8d96413fba2ee0ee246195422ab6da0610c4a18
