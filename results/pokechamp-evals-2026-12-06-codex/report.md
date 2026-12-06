Backend: backend = codex/gpt-6-luna, repeats = 2, commit = 59562bb, cases = 269

| tag / check | pass | n | rate | 95% Wilson | chance | errors |
|---|---|---|---|---|---|---|
| evaluate/repeat noise | 5 | 40 | 12% | 5% to 26% | - | 0 |
| evaluate/within-pair order | 25 | 40 | 62% | 47% to 76% | 50% | 0 |
| known-failures/evaluate: chip-damage-blind-spot | 2 | 3 | 67% | 21% to 94% | 50% | 0 |
| known-failures/evaluate: ignoring-setup-sweeper | 2 | 3 | 67% | 21% to 94% | 50% | 0 |
| known-failures/propose: chip-damage-blind-spot | 1 | 1 | 100% | 21% to 100% | - | 0 |
| known-failures/propose: ignoring-setup-sweeper | 0 | 1 | 0% | 0% to 79% | - | 0 |
| known-failures/propose: over-switching | 2 | 2 | 100% | 34% to 100% | - | 0 |
| known-failures/propose: setting-up-too-long | 1 | 1 | 100% | 21% to 100% | - | 0 |
| legality/evaluate parses | 19 | 19 | 100% | 83% to 100% | - | 0 |
| legality/predict legal | 19 | 19 | 100% | 83% to 100% | - | 0 |
| legality/propose legal | 29 | 30 | 97% | 83% to 99% | - | 1 |
| predict/recall | 25 | 30 | 83% | 66% to 93% | 54% | 0 |
| predict/recall (model's own list) | 25 | 30 | 83% | 66% to 93% | 54% | 0 |
| propose/recall (as shipped) | 16 | 25 | 64% | 45% to 80% | 61% | 0 |
| propose/recall (model's own list) | 15 | 25 | 60% | 41% to 77% | 55% | 0 |

Cost per case (a case is one role call, or one scored pair for evaluate):

| tag / check | calls | tokens | USD | mean s | median s | s per correct case |
|---|---|---|---|---|---|---|
| evaluate/repeat noise | 0.0 | 0 | 0.0000 | 0.000 | 0.000 | 0.000 |
| evaluate/within-pair order | 4.0 | 77042 | 0.0000 | 20.669 | 20.221 | 20.295 |
| known-failures/evaluate: chip-damage-blind-spot | 2.0 | 38235 | 0.0000 | 14.755 | 13.540 | 16.570 |
| known-failures/evaluate: ignoring-setup-sweeper | 2.0 | 38191 | 0.0000 | 12.280 | 11.849 | 10.458 |
| known-failures/propose: chip-damage-blind-spot | 1.0 | 19009 | 0.0000 | 5.076 | 5.076 | 5.076 |
| known-failures/propose: ignoring-setup-sweeper | 1.0 | 19036 | 0.0000 | 14.620 | 14.620 | - |
| known-failures/propose: over-switching | 1.0 | 19031 | 0.0000 | 11.689 | 11.689 | 11.689 |
| known-failures/propose: setting-up-too-long | 1.0 | 19057 | 0.0000 | 6.746 | 6.746 | 6.746 |
| legality/evaluate parses | 1.0 | 19312 | 0.0000 | 12.969 | 5.337 | 12.969 |
| legality/predict legal | 1.0 | 19223 | 0.0000 | 7.399 | 6.093 | 7.399 |
| legality/propose legal | 1.0 | 18588 | 0.0000 | 6.718 | 5.454 | 6.950 |
| predict/recall | 1.0 | 19255 | 0.0000 | 5.545 | 5.109 | 5.579 |
| predict/recall (model's own list) | 0.0 | 0 | 0.0000 | 0.000 | 0.000 | 0.000 |
| propose/recall (as shipped) | 1.0 | 19160 | 0.0000 | 5.257 | 4.979 | 5.246 |
| propose/recall (model's own list) | 0.0 | 0 | 0.0000 | 0.000 | 0.000 | 0.000 |
