Backend: backend = heuristic, repeats = 2, commit = 38bf31a, cases = 80

| tag / check | pass | n | rate | 95% Wilson | chance | errors |
|---|---|---|---|---|---|---|
| replays/loss turn: first candidate is not the played action (unreviewed) | 16 | 23 | 70% | 49% to 84% | 86% | 0 |
| replays/predict recall | 34 | 36 | 94% | 82% to 98% | 61% | 0 |
| tera/predict: opponent Terastallizes | 6 | 8 | 75% | 41% to 93% | - | 0 |
| tera/predict: opponent holds Tera | 4 | 10 | 40% | 17% to 69% | - | 0 |
| tera/propose: tera-held | 0 | 1 | 0% | 0% to 79% | - | 0 |
| tera/propose: tera-to-ko | 1 | 1 | 100% | 21% to 100% | - | 0 |
| tera/propose: tera-to-survive | 1 | 1 | 100% | 21% to 100% | - | 0 |

Cost per case (a case is one role call, or one scored pair for evaluate):

| tag / check | calls | tokens | USD | mean s | median s | s per correct case |
|---|---|---|---|---|---|---|
| replays/loss turn: first candidate is not the played action (unreviewed) | 0.0 | 0 | 0.0000 | 0.114 | 0.120 | 0.101 |
| replays/predict recall | 0.0 | 0 | 0.0000 | 0.147 | 0.138 | 0.145 |
| tera/predict: opponent Terastallizes | 0.0 | 0 | 0.0000 | 0.232 | 0.227 | 0.210 |
| tera/predict: opponent holds Tera | 0.0 | 0 | 0.0000 | 0.316 | 0.309 | 0.321 |
| tera/propose: tera-held | 0.0 | 0 | 0.0000 | 0.219 | 0.219 | - |
| tera/propose: tera-to-ko | 0.0 | 0 | 0.0000 | 0.114 | 0.114 | 0.114 |
| tera/propose: tera-to-survive | 0.0 | 0 | 0.0000 | 0.120 | 0.120 | 0.120 |
