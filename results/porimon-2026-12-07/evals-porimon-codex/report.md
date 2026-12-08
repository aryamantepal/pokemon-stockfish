Backend: backend = porimon:codex/gpt-6-luna, repeats = 2, commit = 34ccf20, cases = 85

| tag / check | pass | n | rate | 95% Wilson | chance | errors |
|---|---|---|---|---|---|---|
| known-failures/propose: chip-damage-blind-spot | 1 | 1 | 100% | 21% to 100% | - | 0 |
| known-failures/propose: ignoring-setup-sweeper | 0 | 1 | 0% | 0% to 79% | - | 0 |
| known-failures/propose: over-switching | 2 | 2 | 100% | 34% to 100% | - | 0 |
| known-failures/propose: setting-up-too-long | 1 | 1 | 100% | 21% to 100% | - | 0 |
| legality/propose legal | 30 | 30 | 100% | 89% to 100% | - | 0 |
| propose/recall (as shipped) | 11 | 25 | 44% | 27% to 63% | 22% | 0 |
| propose/recall (first candidate only) | 11 | 25 | 44% | 27% to 63% | 22% | 0 |

Cost per case (a case is one role call, or one scored pair for evaluate):

| tag / check | calls | tokens | USD | mean s | median s | s per correct case |
|---|---|---|---|---|---|---|
| known-failures/propose: chip-damage-blind-spot | 1.0 | 19362 | 0.0000 | 51.832 | 51.832 | 51.832 |
| known-failures/propose: ignoring-setup-sweeper | 1.0 | 19365 | 0.0000 | 55.517 | 55.517 | - |
| known-failures/propose: over-switching | 1.0 | 19382 | 0.0000 | 31.588 | 31.588 | 31.588 |
| known-failures/propose: setting-up-too-long | 1.0 | 19409 | 0.0000 | 6.002 | 6.002 | 6.002 |
| legality/propose legal | 1.0 | 19968 | 0.0000 | 16.209 | 6.693 | 16.209 |
| propose/recall (as shipped) | 1.0 | 19749 | 0.0000 | 12.179 | 5.971 | 8.747 |
| propose/recall (first candidate only) | 0.0 | 0 | 0.0000 | 0.000 | 0.000 | 0.000 |
