Baseline: heuristic   Other: codex/gpt-6-luna

| tag / check | baseline rate | other rate | other tokens/case | other USD/case | other s/case | baseline s/case | slowdown |
|---|---|---|---|---|---|---|---|
| evaluate/repeat noise | 100% (40/40) | 12% (5/40) | 0 | 0.0000 | 0.000 | 0.000 | -x |
| evaluate/within-pair order | 65% (26/40) | 62% (25/40) | 77042 | 0.0000 | 20.669 | 0.000 | 124815.8x |
| known-failures/evaluate: chip-damage-blind-spot | 100% (3/3) | 67% (2/3) | 38235 | 0.0000 | 14.755 | 0.000 | 255251.8x |
| known-failures/evaluate: ignoring-setup-sweeper | 100% (3/3) | 67% (2/3) | 38191 | 0.0000 | 12.280 | 0.000 | 172683.2x |
| known-failures/propose: chip-damage-blind-spot | 0% (0/1) | 100% (1/1) | 19009 | 0.0000 | 5.076 | 0.287 | 17.7x |
| known-failures/propose: ignoring-setup-sweeper | 100% (1/1) | 0% (0/1) | 19036 | 0.0000 | 14.620 | 0.112 | 130.5x |
| known-failures/propose: over-switching | 100% (2/2) | 100% (2/2) | 19031 | 0.0000 | 11.689 | 0.082 | 142.9x |
| known-failures/propose: setting-up-too-long | 100% (1/1) | 100% (1/1) | 19057 | 0.0000 | 6.746 | 0.160 | 42.2x |
| legality/evaluate parses | 100% (19/19) | 100% (19/19) | 19312 | 0.0000 | 12.969 | 0.000 | 216956.8x |
| legality/predict legal | 100% (19/19) | 100% (19/19) | 19223 | 0.0000 | 7.399 | 0.268 | 27.6x |
| legality/propose legal | 100% (30/30) | 97% (29/30) | 18588 | 0.0000 | 6.718 | 0.172 | 39.1x |
| predict/recall | 97% (29/30) | 83% (25/30) | 19255 | 0.0000 | 5.545 | 0.192 | 28.8x |
| propose/recall (as shipped) | 60% (15/25) | 64% (16/25) | 19160 | 0.0000 | 5.257 | 0.206 | 25.6x |

