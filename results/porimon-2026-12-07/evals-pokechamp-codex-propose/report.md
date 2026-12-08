Backend: backend = codex/gpt-6-luna, repeats = 2, commit = 34ccf20, cases = 75

| tag / check | pass | n | rate | 95% Wilson | chance | errors |
|---|---|---|---|---|---|---|
| propose/recall (as shipped) | 18 | 25 | 72% | 52% to 86% | 59% | 0 |
| propose/recall (first candidate only) | 9 | 25 | 36% | 20% to 55% | 22% | 0 |
| propose/recall (model's own list) | 18 | 25 | 72% | 52% to 86% | 54% | 0 |

Cost per case (a case is one role call, or one scored pair for evaluate):

| tag / check | calls | tokens | USD | mean s | median s | s per correct case |
|---|---|---|---|---|---|---|
| propose/recall (as shipped) | 1.0 | 19130 | 0.0000 | 22.847 | 6.946 | 19.288 |
| propose/recall (first candidate only) | 0.0 | 0 | 0.0000 | 0.000 | 0.000 | 0.000 |
| propose/recall (model's own list) | 0.0 | 0 | 0.0000 | 0.000 | 0.000 | 0.000 |
