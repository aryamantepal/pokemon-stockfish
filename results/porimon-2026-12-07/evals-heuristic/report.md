Backend: backend = heuristic, repeats = 2, commit = 34ccf20, cases = 239

| tag / check | pass | n | rate | 95% Wilson | chance | errors |
|---|---|---|---|---|---|---|
| evaluate/repeat noise | 40 | 40 | 100% | 91% to 100% | - | 0 |
| evaluate/within-pair order | 26 | 40 | 65% | 50% to 78% | 50% | 0 |
| known-failures/evaluate: chip-damage-blind-spot | 3 | 3 | 100% | 44% to 100% | 50% | 0 |
| known-failures/evaluate: ignoring-setup-sweeper | 3 | 3 | 100% | 44% to 100% | 50% | 0 |
| known-failures/propose: chip-damage-blind-spot | 0 | 1 | 0% | 0% to 79% | - | 0 |
| known-failures/propose: ignoring-setup-sweeper | 1 | 1 | 100% | 21% to 100% | - | 0 |
| known-failures/propose: over-switching | 2 | 2 | 100% | 34% to 100% | - | 0 |
| known-failures/propose: setting-up-too-long | 1 | 1 | 100% | 21% to 100% | - | 0 |
| legality/evaluate parses | 19 | 19 | 100% | 83% to 100% | - | 0 |
| legality/predict legal | 19 | 19 | 100% | 83% to 100% | - | 0 |
| legality/propose legal | 30 | 30 | 100% | 89% to 100% | - | 0 |
| predict/recall | 29 | 30 | 97% | 83% to 99% | 58% | 0 |
| propose/recall (as shipped) | 15 | 25 | 60% | 41% to 77% | 57% | 0 |
| propose/recall (first candidate only) | 7 | 25 | 28% | 14% to 48% | 22% | 0 |

Cost per case (a case is one role call, or one scored pair for evaluate):

| tag / check | calls | tokens | USD | mean s | median s | s per correct case |
|---|---|---|---|---|---|---|
| evaluate/repeat noise | 0.0 | 0 | 0.0000 | 0.000 | 0.000 | 0.000 |
| evaluate/within-pair order | 0.0 | 0 | 0.0000 | 0.001 | 0.000 | 0.001 |
| known-failures/evaluate: chip-damage-blind-spot | 0.0 | 0 | 0.0000 | 0.000 | 0.000 | 0.000 |
| known-failures/evaluate: ignoring-setup-sweeper | 0.0 | 0 | 0.0000 | 0.000 | 0.000 | 0.000 |
| known-failures/propose: chip-damage-blind-spot | 0.0 | 0 | 0.0000 | 0.331 | 0.331 | - |
| known-failures/propose: ignoring-setup-sweeper | 0.0 | 0 | 0.0000 | 0.155 | 0.155 | 0.155 |
| known-failures/propose: over-switching | 0.0 | 0 | 0.0000 | 0.150 | 0.150 | 0.150 |
| known-failures/propose: setting-up-too-long | 0.0 | 0 | 0.0000 | 0.126 | 0.126 | 0.126 |
| legality/evaluate parses | 0.0 | 0 | 0.0000 | 0.000 | 0.000 | 0.000 |
| legality/predict legal | 0.0 | 0 | 0.0000 | 0.315 | 0.293 | 0.315 |
| legality/propose legal | 0.0 | 0 | 0.0000 | 0.223 | 0.203 | 0.223 |
| predict/recall | 0.0 | 0 | 0.0000 | 0.359 | 0.360 | 0.355 |
| propose/recall (as shipped) | 0.0 | 0 | 0.0000 | 0.285 | 0.235 | 0.245 |
| propose/recall (first candidate only) | 0.0 | 0 | 0.0000 | 0.000 | 0.000 | 0.000 |
