Backend: backend = porimon-tools:codex/gpt-6-luna, repeats = 2, commit = 34ccf20, cases = 85

| tag / check | pass | n | rate | 95% Wilson | chance | errors |
|---|---|---|---|---|---|---|
| known-failures/propose: chip-damage-blind-spot | 1 | 1 | 100% | 21% to 100% | - | 0 |
| known-failures/propose: ignoring-setup-sweeper | 0 | 1 | 0% | 0% to 79% | - | 0 |
| known-failures/propose: over-switching | 2 | 2 | 100% | 34% to 100% | - | 0 |
| known-failures/propose: setting-up-too-long | 1 | 1 | 100% | 21% to 100% | - | 0 |
| legality/propose legal | 30 | 30 | 100% | 89% to 100% | - | 0 |
| propose/recall (as shipped) | 8 | 25 | 32% | 17% to 52% | 22% | 0 |
| propose/recall (first candidate only) | 8 | 25 | 32% | 17% to 52% | 22% | 0 |

Cost per case (a case is one role call, or one scored pair for evaluate):

| tag / check | calls | tokens | USD | mean s | median s | s per correct case |
|---|---|---|---|---|---|---|
| known-failures/propose: chip-damage-blind-spot | 1.0 | 19094 | 0.0000 | 6.585 | 6.585 | 6.585 |
| known-failures/propose: ignoring-setup-sweeper | 1.0 | 19096 | 0.0000 | 6.237 | 6.237 | - |
| known-failures/propose: over-switching | 1.0 | 19082 | 0.0000 | 26.712 | 26.712 | 26.712 |
| known-failures/propose: setting-up-too-long | 1.0 | 19107 | 0.0000 | 5.983 | 5.983 | 5.983 |
| legality/propose legal | 1.0 | 19340 | 0.0000 | 24.027 | 6.655 | 24.027 |
| propose/recall (as shipped) | 1.0 | 19242 | 0.0000 | 17.075 | 5.971 | 20.103 |
| propose/recall (first candidate only) | 0.0 | 0 | 0.0000 | 0.000 | 0.000 | 0.000 |
