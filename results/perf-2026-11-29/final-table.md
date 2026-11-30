| bench | unit/s (wall) median [IQR] | unit/s (CPU, python+node) median [IQR] | n | load | speedup wall | speedup CPU |
|---|---|---|---|---|---|---|
| det_step (steps) | 23,047.5 [21,011.2-26,456.6] | 31,678.2 [29,608.2-33,857.8] | 5 | 52.5 | | |
| det_step (vs) (steps) | 43,463.5 [43,226.2-47,027.1] | 88,898.5 [87,836.6-89,247.1] | 5 | 45.4 | 1.89x | 2.81x |
| clone_state (clones) | 11,894.3 [11,539.4-12,527.6] | 32,709.8 [31,708.3-33,769.5] | 5 | 52.5 | | |
| clone_state (vs) (clones) | 13,383.7 [13,324.4-16,513.3] | 70,515.6 [44,593.1-75,365.0] | 5 | 45.4 | 1.13x | 2.16x |
| evaluate_state (evals) | 25,365.8 [22,920.6-26,080.8] | 52,370.2 [45,238.3-68,575.5] | 5 | 52.5 | | |
| evaluate_state (vs) (evals) | 29,151.3 [22,215.8-29,690.5] | 53,523.1 [49,022.1-58,585.5] | 5 | 45.4 | 1.15x | 1.02x |
| showdown_step_many (steps) | 579.7 [449.6-596.3] | 648.0 [627.8-676.0] | 5 | 50.8 | | |
| showdown_step_many (vs) (steps) | 513.1 [437.3-546.0] | 680.9 [600.0-713.5] | 5 | 45.4 | 0.89x | 1.05x |
| searchbot_det (decisions) | 167.4 [144.7-178.5] | 200.5 [171.8-214.3] | 5 | 50.8 | | |
| searchbot_det (vs) (decisions) | 295.2 [267.4-304.6] | 406.0 [382.4-444.9] | 5 | 45.4 | 1.76x | 2.03x |
|  ↳ searchbot_det work counts | {'steps': 1540, 'engine_calls': 1540} | | | | | |
|  ↳ searchbot_det (vs) work counts | {'steps': 1540, 'engine_calls': 1540} | | | | | |
| searchbot_showdown (decisions) | 3.0 [2.7-3.1] | 4.2 [3.9-4.2] | 5 | 50.8 | | |
| searchbot_showdown (vs) (decisions) | 2.7 [2.6-2.9] | 4.2 [4.0-4.2] | 5 | 45.4 | 0.92x | 1.01x |
|  ↳ searchbot_showdown work counts | {'steps': 3232, 'engine_calls': 108} | | | | | |
|  ↳ searchbot_showdown (vs) work counts | {'steps': 3232, 'engine_calls': 108} | | | | | |
| arceus_det (decisions) | 43.2 [31.0-44.0] | 47.6 [45.6-49.3] | 5 | 52.7 | | |
| arceus_det (vs) (decisions) | 87.7 [70.2-89.2] | 104.6 [102.7-115.2] | 5 | 47.2 | 2.03x | 2.20x |
|  ↳ arceus_det work counts | {'steps': 3042, 'engine_calls': 3042} | | | | | |
|  ↳ arceus_det (vs) work counts | {'steps': 3042, 'engine_calls': 3042} | | | | | |
| arceus_showdown (decisions) | 0.8 [0.7-0.8] | 1.1 [1.0-1.2] | 5 | 52.7 | | |
| arceus_showdown (vs) (decisions) | 0.8 [0.8-0.8] | 1.2 [1.2-1.2] | 5 | 47.2 | 1.03x | 1.04x |
|  ↳ arceus_showdown work counts | {'steps': 7160, 'engine_calls': 192} | | | | | |
|  ↳ arceus_showdown (vs) work counts | {'steps': 7160, 'engine_calls': 192} | | | | | |
| sim_battles (battles) | 15.5 [12.6-19.0] | 24.5 [22.6-25.6] | 5 | 49.1 | | |
| sim_battles (vs) (battles) | 36.8 [36.2-37.2] | 42.4 [42.1-42.5] | 5 | 50.8 | 2.37x | 1.73x |
| local_battles (battles) | 0.2 [0.2-0.2] | 0.2 [0.2-0.2] | 5 | 49.1 | | |
| local_battles (vs) (battles) | 0.1 [0.1-0.2] | 0.2 [0.2-0.2] | 5 | 50.8 | 0.94x | 1.00x |
