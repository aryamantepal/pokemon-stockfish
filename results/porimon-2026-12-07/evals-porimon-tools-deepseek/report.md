Backend: backend = porimon-tools:deepseek/deepseek-chat, repeats = 2, commit = 34ccf20, cases = 85

| tag / check | pass | n | rate | 95% Wilson | chance | errors |
|---|---|---|---|---|---|---|
| known-failures/propose: chip-damage-blind-spot | 1 | 1 | 100% | 21% to 100% | - | 0 |
| known-failures/propose: ignoring-setup-sweeper | 0 | 1 | 0% | 0% to 79% | - | 0 |
| known-failures/propose: over-switching | 2 | 2 | 100% | 34% to 100% | - | 0 |
| known-failures/propose: setting-up-too-long | 1 | 1 | 100% | 21% to 100% | - | 0 |
| legality/propose legal | 30 | 30 | 100% | 89% to 100% | - | 0 |
| propose/recall (as shipped) | 3 | 25 | 12% | 4% to 30% | 22% | 0 |
| propose/recall (first candidate only) | 3 | 25 | 12% | 4% to 30% | 22% | 0 |

Cost per case (a case is one role call, or one scored pair for evaluate):

| tag / check | calls | tokens | USD | mean s | median s | s per correct case |
|---|---|---|---|---|---|---|
| known-failures/propose: chip-damage-blind-spot | 1.0 | 488 | 0.0002 | 1.436 | 1.436 | 1.436 |
| known-failures/propose: ignoring-setup-sweeper | 1.0 | 502 | 0.0002 | 1.370 | 1.370 | - |
| known-failures/propose: over-switching | 1.0 | 469 | 0.0002 | 0.910 | 0.910 | 0.910 |
| known-failures/propose: setting-up-too-long | 1.0 | 507 | 0.0002 | 1.069 | 1.069 | 1.069 |
| legality/propose legal | 1.0 | 753 | 0.0003 | 1.447 | 1.338 | 1.447 |
| propose/recall (as shipped) | 1.0 | 691 | 0.0003 | 1.398 | 1.348 | 1.519 |
| propose/recall (first candidate only) | 0.0 | 0 | 0.0000 | 0.000 | 0.000 | 0.000 |
