# Why an LLM leaf scorer loses to the heuristic in minimax

Replacing SearchBot's deterministic heuristic with an LLM leaf scorer inside PokeChamp's depth-1 minimax drops wins against Mewtwo from 57/100 to 0/15 (`deepseek-chat`) and 1/8 (`deepseek-v4-pro`). The cause is not broken output parsing or terrible global judgment—the LLMs rank positions across battles at least as well as the heuristic—but call-to-call noise (2.2 to 10.9 percentage points) and score compression (93.5% of replies inside 30–70) that swamp the 2.9-point median gap between a decision's best two moves and wash out within-pair differences.

---

## 1. Battle win rates

All runs below play `[Gen 9] Random Battle` on a local Pokémon Showdown server against Mewtwo (`v1-search`, 500 ms clock) using the same depth-1 minimax search (`agents/pokechamp_nollm` or `agents/pokechamp_ablation`, 8 sims per `(ours, theirs)` pair, pure worst-case λ = 1.0, 60 s decision clock).

- **Heuristic leaf scorer (`SearchBot.evaluate_state`), depth 1:** **57/100** (57%, 95% Wilson 47–66%, `$0`) in the ablation baseline run (`results/pokechamp-search-2026-11-20/B8-l1-mewtwo.jsonl`). Across all five depth-1 runs of the same config pooled, the no-LLM search won **328/700** (47%, 43–51%; `results/pokechamp-search-2026-11-20/`, `results/pokechamp-tiebreak-2026-11-21/`, `results/pokechamp-samples16-2026-11-21/`, `results/pokechamp-depth2-2026-11-21/`).
- **`deepseek-chat` scoring leaves only (depth 1):** **0/15** clean battles (0%, 95% Wilson 0–20%), 1,211 calls per battle, `$0.244` per clean battle (`$3.66` total watchdog spend; `results/pokechamp-ablation-2026-11-20/`).
- **`deepseek-v4-pro` (thinking off) scoring leaves only (depth 1):** **1/8** clean battles (12.5%, 95% Wilson 2–47%), 1,034 calls per battle, `$0.416` per clean battle (`$3.904` watchdog total including the cut-off ninth battle; `results/pokechamp-leaf-models-2026-11-20/`).
- **No LLM, depth 2 (`Arceus`, top 2 actions and replies, 8 sims then 2):** **712/1,310** (54%, 95% Wilson 52–57%, `$0`) pooled across six runs (`results/pokechamp-depth2-2026-11-21/`, `results/pokechamp-depth-k-2026-11-25/`). Those runs predate Mewtwo's timing fix (#196); after it, Arceus won 254/500 (50.8%, 46.4–55.2%), level with Mewtwo (`results/fallback-audit-2026-12-10/`, #200).

In the same single-role ablation (`results/pokechamp-ablation-2026-11-20/`), the other two LLM roles also fell below the no-LLM baseline: proposing our actions won `25/55` (45%, 33–58%) and predicting opponent replies won `18/57` (32%, 21–44%). Leaf scoring was by far the worst and the most expensive role.

---

## 2. Offline diagnostic: why the leaf scorer fails

To find out what went wrong without burning budget on full battles, `results/pokechamp-leaf-diagnostic-2026-11-20/` recorded **309** unfinished leaf positions from 19 battles of `pokechamp_nollm` against Mewtwo: **93** singles drawn across turns 2–39, plus **216** pair sims grouped into 27 `(ours, theirs)` pairs over **9** decisions (3 pairs per decision, 8 sims per pair). Each position got 40 `HeuristicBot` playouts on `ShowdownSimEngine` (12,360 playouts in all) with unseen opponent bench slots filled by stand-ins from other battles (`truth_filled`, 0 unresolved positions, mean binomial SE 4.8 points; the `strict` set without stand-ins leaves 6,591 of 12,360 playouts unresolved and 119 of 309 positions with no resolved playout). Five models were scored on the same 309 positions (singles 3 times each, pair sims once: 495 calls per model).

### Parsing is not the cause

Auditing all **19,216** logged `deepseek-chat` leaf replies from the ablation (`results/pokechamp-leaf-diagnostic-2026-11-20/parse_audit.json`) rules out a parser bug:

- Only **4** of 19,216 replies had no number and fell back silently to `0.5`.
- Only **136** replies (0.7%) were not a bare integer; 39 of those parsed below `0.10` (for example, prose beginning with `"I have 3 healthy..."` parsed as `0.03`).
- In the 495-call offline diagnostic, `claude-haiku-5-5`, `claude-sonnet-5-5`, `claude-opus-5-5`, and `deepseek-v4-pro` had **0** parse failures; `deepseek-flash` had **7** (prose cut off at `max_tokens=16`).

A 0.7% prose rate cannot explain a 0/15 collapse.

### Across battles, the LLMs rank positions at least as well as the heuristic

Measured by Spearman rank correlation against filled playout truth (`n=309`, `results/pokechamp-leaf-diagnostic-2026-11-20/analysis.md`):

- `SearchBot.evaluate_state` (heuristic): **0.24** (and **-0.22** vs strict truth, `n=190`)
- `deepseek-v4-pro`: **0.18**
- `deepseek-flash`: **0.21**
- `claude-haiku-5-5`: **0.30**
- `claude-sonnet-5-5`: **0.47**
- `claude-opus-5-5`: **0.48**

The models also correlate more with each other (Opus–Sonnet `0.66`, Haiku–Sonnet `0.46`, Sonnet–v4-pro `0.36`) than with the heuristic (`-0.12` to `0.18`). So the models do not fail because they have no idea who is winning a game.

### Repeat noise swamps the decision gap, and within-pair signal disappears

Minimax does not compare random positions from different games. It compares sibling outcomes one turn apart, and takes the minimum across opponent replies. On that local comparison, every LLM breaks down:

- **Best-two gap:** across the **9** recorded decisions, the pair-mean ground truth of the best pair beats the second-best pair by a median of **2.9** points (mean **7.4** points; `results/pokechamp-leaf-diagnostic-2026-11-20/ground_truth.jsonl`, `positions.jsonl`).
- **Repeat noise on identical inputs:** asking the same model 3 times on each of the **93** single positions produces a mean within-position standard deviation of **2.2** points (`claude-opus-5-5`), **2.8** (`claude-sonnet-5-5`), **7.1** (`claude-haiku-5-5`), **8.0** (`deepseek-flash`), and **10.9** (`deepseek-v4-pro`). SearchBot's heuristic is deterministic (**0.0**).
- **Within-pair correlation with truth:** across a pair's 8 sims (deviations from the pair mean), the heuristic correlates with filled playout truth at **0.30**. Every LLM is at or below zero: **-0.01** (`deepseek-flash`), **-0.04** (`claude-sonnet-5-5`), **-0.06** (`claude-haiku-5-5`), **-0.07** (`deepseek-v4-pro`), and **-0.09** (`claude-opus-5-5`). Each model's spread across the 8 sims of a pair (`3.05` to `11.72` points) is about the same size as its repeat noise on the exact same position (`2.2` to `10.9` points).

![Repeat noise per scorer vs. best-two decision gap](figures/leaf_noise_vs_gap.svg)

With one LLM call per `(ours, theirs)` pair, DeepSeek adds 8 to 11 points of noise to pairs separated by roughly 3 points. Taking a worst-case minimum over replies then selects whichever action happened not to draw a noisy low score. Even Opus 5.5, the only model whose repeat SD (`2.2` pts) sits below the `2.9`-point median gap, still had `-0.09` within-pair correlation on sibling sims.

### Score compression and ties

The logged DeepSeek battle scores cluster tightly around 50 (`results/pokechamp-leaf-diagnostic-2026-11-20/parse_audit.json`):

- Mean **0.509**, standard deviation **0.116** across **19,216** replies.
- **93.5%** of replies fall inside 30–70, and **36.5%** fall inside 45–60. Less than 1% sit below 20 (0.9%) or above 80 (0.8%).
- On the same 309 diagnostic positions, playout ground truth puts 17% of positions in `0–9` and 20% in `90–99`, while `deepseek-flash` puts 1% in `0–9` and 0% in `80–99` (`results/pokechamp-leaf-diagnostic-2026-11-20/analysis.md`).
- SearchBot's heuristic (`evaluate_state`, not a probability) spans **-1.68** to **10.00** (median **3.57**) with spread across the range (`results/pokechamp-leaf-diagnostic-2026-11-20/heuristic.jsonl`).

![Leaf score distributions: DeepSeek vs. ground truth and heuristic](figures/leaf_score_distribution.svg)

Compression also shows up as ties. Before `#122`, PokeChamp's leaf prompt used coarse 0–1 anchors and **62%** of decisions (**2,680 of 4,358**) tied for the best value and fell back to the first proposal; switching to the 1–100 scale reduced ties to **27%** (`docs/showdown-baselines.md`). By comparison, the heuristic tied exactly (gap `0`) on **15.6%** of non-terminal decisions (**86/552** in calibration; `results/pokechamp-tiebreak-2026-11-21/calibration/llm/tiebreak-decisions.jsonl`).

### Corroborating evidence: tie-breaking and decision-level evals

Two follow-up checks point the same way:

- **LLM only on near-ties (heuristic gap ≤ 0.05):** Haiku 5.5 won **44/100** (35–54%) against **41/100** (32–51%) for a concurrent no-LLM control (`results/pokechamp-tiebreak-2026-11-21/`). Opus 5.5 won **9/17** (53%, 31–74%) against **5/17** over the same stretch (**14/40** overall for the control; `results/pokechamp-tiebreak-opus-2026-11-25/`), too small to separate from control. Neither run showed a gain over the heuristic alone.
- **Decision-level eval suite (`#159`/`#169`):** Codex (`gpt-6-luna`, low reasoning) matched the heuristic on ordering sibling positions (**25/40**, 62%, vs **26/40**, 65%), but passed only **5/40** (12%) repeat-noise checks (same position scored twice within 5% of range) against **40/40** (100%) for the heuristic (`results/pokechamp-evals-2026-12-05/`, `results/pokechamp-evals-2026-12-06-codex/`).

---

## 3. Summary table

Every cell cites its source folder or file. Cells with no measurement in the repo are marked `not measured`.

| Scorer | Anchor scale | Repeat noise (SD, pts) | Tie rate | Spearman (vs filled truth) | Win rate vs Mewtwo (95% Wilson) | Cost |
|---|---|---|---|---|---|---|
| `SearchBot.evaluate_state` (heuristic) | heuristic units, -1.68 to 10.00 (`results/pokechamp-leaf-diagnostic-2026-11-20/`) | `0.0` (`results/pokechamp-leaf-diagnostic-2026-11-20/`) | `15.6%` exact, 86/552 (`results/pokechamp-tiebreak-2026-11-21/`) | `0.24`, n=309; within-pair `0.30` (`results/pokechamp-leaf-diagnostic-2026-11-20/`) | `57/100` (47–66%) same run (`results/pokechamp-search-2026-11-20/`); `328/700` (43–51%) pooled; depth-2 Arceus `712/1,310` (52–57%) (`results/pokechamp-depth-k-2026-11-25/`) | `$0` (`results/pokechamp-search-2026-11-20/`) |
| `deepseek-chat` (leaf ablation) | `1–100` (`results/pokechamp-leaf-diagnostic-2026-11-20/`) | `not measured` (see `deepseek-flash`) | `not measured` (`27%` in post-#122 full PokeChamp on 1–100, `docs/showdown-baselines.md`) | `not measured` (see `deepseek-flash`) | `0/15` (0–20%) (`results/pokechamp-ablation-2026-11-20/`) | `$0.244`/battle, `$3.66` total (`results/pokechamp-ablation-2026-11-20/`) |
| `deepseek-flash` (thinking off) | `1–100` (`results/pokechamp-leaf-diagnostic-2026-11-20/`) | `8.0`, n=93 (`results/pokechamp-leaf-diagnostic-2026-11-20/`) | `not measured` in battles (`0/9` pair-mean ties in diagnostic, `results/pokechamp-leaf-diagnostic-2026-11-20/`) | `0.21`, n=309; within-pair `-0.01` (`results/pokechamp-leaf-diagnostic-2026-11-20/`) | `not measured` under `deepseek-flash` ID (`results/pokechamp-leaf-diagnostic-2026-11-20/`) | `$0.048` diagnostic (`$0.173` incl. thinking-on retry; `results/pokechamp-leaf-diagnostic-2026-11-20/`) |
| `deepseek-v4-pro` (thinking off) | `1–100` (`results/pokechamp-leaf-diagnostic-2026-11-20/`) | `10.9`, n=93 (`results/pokechamp-leaf-diagnostic-2026-11-20/`) | `not measured` in battles (`0/9` pair-mean ties in diagnostic, `results/pokechamp-leaf-diagnostic-2026-11-20/`) | `0.18`, n=309; within-pair `-0.07` (`results/pokechamp-leaf-diagnostic-2026-11-20/`) | `1/8` (2–47%) (`results/pokechamp-leaf-models-2026-11-20/`) | `$0.416`/battle (`$3.904` watchdog total, `results/pokechamp-leaf-models-2026-11-20/`); `$0.209` diagnostic (`results/pokechamp-leaf-diagnostic-2026-11-20/`) |
| `claude-haiku-5-5` (thinking off) | `1–100` (`results/pokechamp-leaf-diagnostic-2026-11-20/`) | `7.1`, n=93 (`results/pokechamp-leaf-diagnostic-2026-11-20/`) | `not measured` as full leaf scorer (`29%` near-tie trigger rate at margin 0.05, `results/pokechamp-tiebreak-2026-11-21/`) | `0.30`, n=309; within-pair `-0.06` (`results/pokechamp-leaf-diagnostic-2026-11-20/`) | `not measured` as full leaf scorer (`44/100` vs `41/100` control as tiebreaker, `results/pokechamp-tiebreak-2026-11-21/`) | `$0.050` diagnostic (`results/pokechamp-leaf-diagnostic-2026-11-20/`); `$0.0043`/battle tiebreak (`results/pokechamp-tiebreak-2026-11-21/`) |
| `claude-sonnet-5-5` (JSON int, `between_tools`) | `1–100` integer JSON (`results/pokechamp-leaf-diagnostic-2026-11-20/`) | `2.8`, n=93 (`results/pokechamp-leaf-diagnostic-2026-11-20/`) | `not measured` | `0.47`, n=309; within-pair `-0.04` (`results/pokechamp-leaf-diagnostic-2026-11-20/`) | `not measured` | `$1.156` diagnostic (`$1.160` incl. prose test; `results/pokechamp-leaf-diagnostic-2026-11-20/`) |
| `claude-opus-5-5` (JSON int, low effort) | `1–100` integer JSON (`results/pokechamp-leaf-diagnostic-2026-11-20/`) | `2.2`, n=93 (`results/pokechamp-leaf-diagnostic-2026-11-20/`) | `not measured` as full leaf scorer (`25%` near-tie trigger rate at margin 0.05, `results/pokechamp-tiebreak-opus-2026-11-25/`) | `0.48`, n=309; within-pair `-0.09` (`results/pokechamp-leaf-diagnostic-2026-11-20/`) | `not measured` as full leaf scorer (`9/17` vs `5/17` same-stretch / `14/40` control as tiebreaker, `results/pokechamp-tiebreak-opus-2026-11-25/`) | `$2.562` diagnostic (`results/pokechamp-leaf-diagnostic-2026-11-20/`); `$0.20`/battle tiebreak (`results/pokechamp-tiebreak-opus-2026-11-25/`) |
| `PokeChamp` pre-#122 (`Mistral Small`, all 3 roles) | `0–1` coarse anchors (`docs/showdown-baselines.md`) | `not measured` | `62%` (2,680 of 4,358 decisions; `docs/showdown-baselines.md`) | `not measured` | `9/101` (5–16%) vs SearchBot; `12/101` (7–20%) vs HeuristicBot (`results/pokechamp-2026-11-18/`) | `$0.028`/battle vs SearchBot (`docs/showdown-baselines.md`) |

---

## 4. What would have to be true for an LLM leaf scorer to help

For an LLM leaf scorer to beat SearchBot's heuristic inside minimax, the data here shows three conditions it would have to satisfy at the same time:

1. **Repeat noise well below the best-two gap.** Because minimax takes a minimum over opponent replies, call-to-call variance acts like a random penalty on every candidate. Repeat SD needs to sit well below the `2.9`-point median gap between a decision's top two pairs—and stay consistent across sibling positions (positive within-pair correlation, beating the heuristic's `0.30` instead of `-0.09` to `-0.01`).
2. **Few ties.** A scorer that compresses 93.5% of positions into a narrow band or ties on 27–62% of decisions hands control back to arbitrary proposal order.
3. **Better position ordering than the heuristic, without giving up search depth.** Global Spearman above the heuristic's `0.24` (Sonnet `0.47` and Opus `0.48` already clear this bar) is not enough if local ordering is noise or if latency and cost force depth 1 against a free depth-2 heuristic search (`712/1,310`, 54% vs Mewtwo before the #196 timing fix; 50.8% after it).

Notice the gap between correlation and causation: noise swamping the decision gap fits every number above, **but no battle experiment isolated repeat noise directly** (for example, averaging many calls per leaf or running Sonnet/Opus as full leaf scorers). That causal link remains a hypothesis.

---

## 5. What this does not show

- **Depth-1 only for LLM leaf scoring.** Both battle runs (`deepseek-chat` 0/15, `deepseek-v4-pro` 1/8) used depth 1 with one call per `(ours, theirs)` pair. These data do not test multi-call averaging, pairwise ranking prompts, or depth-2 search with an LLM scorer.
- **One prompt family.** All diagnostic scores used `evaluate_prompt` in `agents/pokechamp/prompts.py` (asking for a single 1–100 win probability; Sonnet and Opus used a one-integer JSON schema). Other prompt designs or structured rubrics were not tested.
- **Ground truth is biased toward the heuristic.** As `results/pokechamp-leaf-diagnostic-2026-11-20/README.md` notes, ground truth comes from 40 `HeuristicBot` playouts per position on both sides with stand-in Pokémon for unrevealed bench slots (mean binomial SE 4.8 points). A scorer that disagrees with those playouts could still be right. (Repeat SD on identical inputs and score compression around 50 do not depend on the ground truth.)
- **Small sample sizes and wide intervals.** Battle counts are small: `0/15` (95% Wilson 0–20%), `1/8` (2–47%), Opus tiebreak `9/17` (31–74%) vs `5/17` (13–53%). The `2.9`-point median best-two gap and within-pair pair-ranking checks rest on only **9** decisions (27 pair groups) from 19 battles of one matchup (`pokechamp_nollm` vs `v1-search`).
- **Model ID mismatch between ablation and diagnostic.** The battle ablation called `deepseek-chat`, while DeepSeek's current pricing and the offline diagnostic used `deepseek-flash` (thinking disabled). Neither Sonnet 5.5 nor Opus 5.5 was tested as a full leaf scorer in battles.

---

## Reproducing the figures and checks

Regenerate both SVGs and check every cited number and `results/` path offline:

```bash
python scripts/leaf_failure_figures.py
```
