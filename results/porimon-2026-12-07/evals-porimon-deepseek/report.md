Backend: backend = porimon:deepseek/deepseek-chat, repeats = 2, commit = 34ccf20, cases = 85

| tag / check | pass | n | rate | 95% Wilson | chance | errors |
|---|---|---|---|---|---|---|
| known-failures/propose: chip-damage-blind-spot | 0 | 1 | 0% | 0% to 79% | - | 0 |
| known-failures/propose: ignoring-setup-sweeper | 1 | 1 | 100% | 21% to 100% | - | 0 |
| known-failures/propose: over-switching | 2 | 2 | 100% | 34% to 100% | - | 0 |
| known-failures/propose: setting-up-too-long | 1 | 1 | 100% | 21% to 100% | - | 0 |
| legality/propose legal | 30 | 30 | 100% | 89% to 100% | - | 0 |
| propose/recall (as shipped) | 8 | 25 | 32% | 17% to 52% | 22% | 0 |
| propose/recall (first candidate only) | 8 | 25 | 32% | 17% to 52% | 22% | 0 |

Cost per case (a case is one role call, or one scored pair for evaluate):

| tag / check | calls | tokens | USD | mean s | median s | s per correct case |
|---|---|---|---|---|---|---|
| known-failures/propose: chip-damage-blind-spot | 1.0 | 733 | 0.0003 | 0.974 | 0.974 | - |
| known-failures/propose: ignoring-setup-sweeper | 1.0 | 750 | 0.0003 | 0.943 | 0.943 | 0.943 |
| known-failures/propose: over-switching | 1.0 | 751 | 0.0003 | 0.878 | 0.878 | 0.878 |
| known-failures/propose: setting-up-too-long | 1.0 | 788 | 0.0003 | 0.792 | 0.792 | 0.792 |
| legality/propose legal | 1.0 | 1392 | 0.0005 | 1.315 | 1.207 | 1.315 |
| propose/recall (as shipped) | 1.0 | 1176 | 0.0004 | 1.406 | 1.390 | 1.463 |
| propose/recall (first candidate only) | 0.0 | 0 | 0.0000 | 0.000 | 0.000 | 0.000 |
