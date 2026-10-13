/**
 * Daily Red 🔴 — Client Application
 * Render-only UI: drafts, battles, Red's AI and odds all come from the Python engine
 * through the API served by `python -m arena.web` (see arena/daily_api.py).
 */

// ----------------------------------------------------
// POKÉMON SHOWDOWN GRAPHICS
// Sprites, trainers and backgrounds are served by play.pokemonshowdown.com,
// the same assets the official client (smogon/pokemon-showdown-client) uses.
// ----------------------------------------------------

const SHOWDOWN_ROOT = "https://play.pokemonshowdown.com";
const BATTLE_BACKGROUND = `${SHOWDOWN_ROOT}/fx/bg-mountain.png`;
const REDUCED_MOTION = !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);

// Showdown's toID() after stripping our owner/variant tags ("Red's Pikachu" -> "pikachu")
function toShowdownId(name) {
  return name
    .replace(/^Red's\s+/i, "")
    .replace(/^(Red|P\d+)-/i, "")
    .replace(/-Alt$/i, "")
    .toLowerCase()
    .replace(/[^a-z0-9]/g, "");
}

// Animated sprites first; static gen5 sprites are the fallback (same as Showdown's client)
function spriteUrl(species, { back = false, animated = true } = {}) {
  const id = toShowdownId(species);
  if (animated) return `${SHOWDOWN_ROOT}/sprites/${back ? "ani-back" : "ani"}/${id}.gif`;
  return `${SHOWDOWN_ROOT}/sprites/${back ? "gen5-back" : "gen5"}/${id}.png`;
}

function setSprite(img, species, { back = false, animated = true } = {}) {
  if (img.dataset.species === species) return;
  img.dataset.species = species;
  img.alt = species;
  img.classList.remove("sprite-missing", "sprite-static");
  img.onerror = () => {
    if (animated && !img.classList.contains("sprite-static")) {
      img.classList.add("sprite-static");
      img.src = spriteUrl(species, { back, animated: false });
    } else {
      // Offline or unknown species: hide the image, the HUD still works
      img.onerror = null;
      img.classList.add("sprite-missing");
    }
  };
  img.src = spriteUrl(species, { back, animated });
}

function spriteImg(species, className, opts = {}) {
  const img = document.createElement("img");
  img.className = className;
  img.loading = "lazy";
  setSprite(img, species, opts);
  return img;
}

function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, REDUCED_MOTION ? 0 : ms));
}

// Restartable CSS animation helper
async function playAnimation(el, className, ms) {
  el.classList.remove(className);
  void el.offsetWidth;
  el.classList.add(className);
  await sleep(ms);
  el.classList.remove(className);
}

// ----------------------------------------------------
// ENGINE API
// ----------------------------------------------------

async function api(path, body) {
  const options = body === undefined
    ? {}
    : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const res = await fetch(path, options);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
  return data;
}

function getTodayDateString() {
  const now = new Date();
  const year = now.getFullYear();
  const month = String(now.getMonth() + 1).padStart(2, "0");
  const day = String(now.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

// Global application state. `battle` is the last state the server sent;
// `view` is what is on screen, stepped through event by event during animations.
const appState = {
  dateStr: getTodayDateString(),
  daily: null,
  selectedSpecies: new Set(),
  battle: null,
  view: null,
  busy: false,
};

function renderCard(mon) {
  const card = document.createElement("div");
  card.className = "pokemon-card";
  card.dataset.species = mon.species;

  const typePills = mon.types
    .map(t => `<span class="type-pill type-${t}">${t}</span>`)
    .join("");

  const movePills = mon.moves
    .map(m => `<span class="move-mini-tag">${m.name}</span>`)
    .join("");

  card.innerHTML = `
    <div class="card-top">
      <div class="card-sprite-wrap"></div>
      <h3 class="mon-name">${mon.species} <span class="mon-level">Lv. ${mon.level}</span></h3>
      <div class="select-indicator">✓</div>
    </div>
    <div class="type-tags">
      ${typePills}
    </div>
    <div class="stats-summary">
      <span class="stat-item">HP: <strong>${mon.stats.hp}</strong></span>
      <span class="stat-item">ATK: <strong>${mon.stats.atk}</strong></span>
      <span class="stat-item">SPA: <strong>${mon.stats.spa}</strong></span>
      <span class="stat-item">SPE: <strong>${mon.stats.spe}</strong></span>
    </div>
    <div class="moves-list">
      <div class="moves-label">Moves:</div>
      <div class="moves-tags">
        ${movePills}
      </div>
    </div>
  `;

  card.querySelector(".card-sprite-wrap").appendChild(spriteImg(mon.species, "card-sprite"));
  card.addEventListener("click", () => toggleSelect(mon.species, card));
  return card;
}

function toggleSelect(species, cardElement) {
  if (appState.selectedSpecies.has(species)) {
    appState.selectedSpecies.delete(species);
    cardElement.classList.remove("selected");
  } else {
    if (appState.selectedSpecies.size >= 6) {
      return;
    }
    appState.selectedSpecies.add(species);
    cardElement.classList.add("selected");
  }
  updateUI();
}

function updateUI() {
  const count = appState.selectedSpecies.size;
  const counter = document.getElementById("draft-counter");
  const battleBtn = document.getElementById("start-battle-btn");

  // Your first pick leads the battle
  const lead = appState.selectedSpecies.values().next().value;
  counter.textContent = lead ? `${count} / 6 Selected · Lead: ${lead}` : `${count} / 6 Selected`;
  battleBtn.disabled = count !== 6 || !appState.daily;
}

// ----------------------------------------------------
// BATTLE UI
// ----------------------------------------------------

function activeMon(side) {
  const team = appState.view[side];
  return team.team[team.active];
}

async function startBattle() {
  const startBtn = document.getElementById("start-battle-btn");
  startBtn.disabled = true;
  let state;
  try {
    state = await api("/api/battle", { date: appState.dateStr, draft: Array.from(appState.selectedSpecies) });
  } catch (err) {
    showDraftError(err.message);
    updateUI();
    return;
  }
  appState.battle = state;
  appState.view = structuredClone(state);

  // Toggle screens
  document.getElementById("draft-section").classList.add("hidden");
  document.getElementById("battle-section").classList.remove("hidden");
  document.getElementById("result-overlay").classList.add("hidden");
  document.getElementById("battle-log").innerHTML = "";
  for (const id of ["opp-sprite", "player-sprite"]) {
    const img = document.getElementById(id);
    img.classList.remove("is-fainted");
    delete img.dataset.species;
  }

  const trainer = appState.daily.boss.trainer;
  logEvent(`⚔️ Battle Started! ${appState.daily.boss.title} challenges you!`);
  logEvent(`🔴 ${trainer} sent out ${activeMon("red").species}!`);
  logEvent(`⚡ You sent out ${activeMon("player").species}!`);

  renderBattleUI();
  runIntro();
}

async function runIntro() {
  setBusy(true);
  const field = document.getElementById("battlefield");
  field.classList.add("intro");
  await sleep(700);
  field.classList.remove("intro");
  await Promise.all([sendOutAnimation("opp"), sendOutAnimation("player")]);
  setBusy(false);
}

function renderBattleUI() {
  const view = appState.view;
  const pMon = activeMon("player");
  const rMon = activeMon("red");

  // Opponent display
  document.getElementById("opp-name").textContent = rMon.species;
  document.getElementById("opp-level").textContent = `Lv. ${rMon.level}`;
  renderTypePills("opp-type-tags", rMon.types);
  updateHpBar("opp-hp-bar", "opp-hp-text", rMon.hp, rMon.maxHp);
  renderTeamDots("opp-team-dots", view.red.team);
  setSprite(document.getElementById("opp-sprite"), rMon.species);

  // Player display
  document.getElementById("player-name").textContent = pMon.species;
  document.getElementById("player-level").textContent = `Lv. ${pMon.level}`;
  renderTypePills("player-type-tags", pMon.types);
  updateHpBar("player-hp-bar", "player-hp-text", pMon.hp, pMon.maxHp);
  renderTeamDots("player-team-dots", view.player.team);
  setSprite(document.getElementById("player-sprite"), pMon.species, { back: true });

  // Turn number
  document.getElementById("current-turn-num").textContent = view.turn;

  // Render player moves
  renderMoveButtons(pMon);
  setBusy(appState.busy);
}

function renderTypePills(containerId, types) {
  const el = document.getElementById(containerId);
  el.innerHTML = types.map(t => `<span class="type-pill type-${t}">${t}</span>`).join("");
}

function updateHpBar(barId, textId, current, max) {
  const pct = Math.max(0, Math.min(100, (current / max) * 100));
  const bar = document.getElementById(barId);
  const text = document.getElementById(textId);

  bar.style.width = `${pct}%`;
  text.textContent = `${current} / ${max} HP`;

  bar.classList.remove("warning", "danger");
  if (pct <= 20) {
    bar.classList.add("danger");
  } else if (pct <= 50) {
    bar.classList.add("warning");
  }
}

function renderTeamDots(containerId, team) {
  const el = document.getElementById(containerId);
  el.innerHTML = team
    .map(m => `<div class="dot ${m.fainted ? 'fainted' : 'alive'}" title="${m.species}"></div>`)
    .join("");
}

function capitalize(word) {
  return word.charAt(0).toUpperCase() + word.slice(1);
}

// X/Y-style move buttons with Showdown's type and category icons
function renderMoveButtons(mon) {
  const grid = document.getElementById("move-buttons-grid");
  grid.innerHTML = "";
  const legal = new Set(appState.battle ? appState.battle.legal.moves : []);

  mon.moves.forEach(move => {
    const btn = document.createElement("button");
    btn.className = `move-btn type-${move.type}`;
    btn.dataset.legal = legal.has(move.id) ? "1" : "0";
    btn.innerHTML = `
      <span class="move-btn-name">${move.name}</span>
      <span class="move-btn-meta">
        <img class="move-icon" alt="${move.type}" src="${SHOWDOWN_ROOT}/sprites/types/${capitalize(move.type)}.png" onerror="this.remove()">
        <img class="move-icon" alt="${move.category}" src="${SHOWDOWN_ROOT}/sprites/categories/${capitalize(move.category)}.png" onerror="this.remove()">
        <span class="move-power">${move.power ? `${move.power} BP` : "—"}</span>
      </span>
    `;
    btn.addEventListener("click", () => submitAction({ type: "move", id: move.id }));
    grid.appendChild(btn);
  });
}

// Touch screen: "menu" | "fight" | "party", or null to show only the message box
function showPanel(name) {
  for (const [key, id] of [["menu", "ds-menu"], ["fight", "ds-fight"], ["party", "switch-modal"]]) {
    document.getElementById(id).classList.toggle("hidden", key !== name);
  }
}

function setMessage(text) {
  const box = document.getElementById("ds-message");
  if (box) box.textContent = text;
}

function battleOver() {
  return !appState.battle || appState.battle.over;
}

// Locks the controls while a turn animates; when idle the touch screen shows the command menu
function setBusy(busy) {
  appState.busy = busy;
  const locked = busy || battleOver();
  document.querySelectorAll("#move-buttons-grid .move-btn, #ds-menu .ds-btn").forEach(btn => {
    btn.disabled = locked || btn.dataset.legal === "0";
  });
  if (locked) {
    showPanel(null);
  } else if (appState.battle.mustSwitch) {
    openSwitchModal();
  } else {
    showPanel("menu");
    setMessage(`What will ${activeMon("player").species} do?`);
  }
}

function logEvent(msg, className = "") {
  const log = document.getElementById("battle-log");
  const entry = document.createElement("div");
  entry.className = `log-entry ${className}`;
  entry.textContent = msg;
  log.appendChild(entry);
  log.scrollTop = log.scrollHeight;
  setMessage(msg.replace(/^Turn \d+: /, ""));
}

// ----------------------------------------------------
// BATTLE ANIMATIONS
// ----------------------------------------------------

function spriteFor(side) {
  return document.getElementById(side === "player" ? "player-sprite" : "opp-sprite");
}

function showBanner(text, kind = "") {
  const banner = document.getElementById("fx-banner");
  banner.textContent = text;
  banner.className = `fx-banner show ${kind}`;
  clearTimeout(showBanner.timer);
  showBanner.timer = setTimeout(() => { banner.className = "fx-banner"; }, REDUCED_MOTION ? 600 : 900);
}

async function sendOutAnimation(side) {
  const img = spriteFor(side);
  img.classList.remove("is-fainted");
  await playAnimation(img, "anim-sendout", 450);
}

async function attackAnimation(attackerSide, multiplier) {
  const defenderSide = attackerSide === "player" ? "opp" : "player";
  await playAnimation(spriteFor(attackerSide), `anim-lunge-${attackerSide}`, 320);
  if (multiplier === 0) {
    showBanner("No effect!", "immune");
    return;
  }
  const hit = playAnimation(spriteFor(defenderSide), "anim-hit", 420);
  if (multiplier > 1) {
    showBanner("Super effective!", "super");
    document.getElementById("battlefield").classList.add("shake");
    setTimeout(() => document.getElementById("battlefield").classList.remove("shake"), 350);
  } else if (multiplier < 1) {
    showBanner("Not very effective...", "resist");
  }
  await hit;
}

async function faintAnimation(side) {
  const img = spriteFor(side);
  await playAnimation(img, "anim-faint", 550);
  img.classList.add("is-fainted");
}

const uiSide = side => (side === "player" ? "player" : "opp");

// Plays one engine event on screen and applies it to the on-screen view
async function playEvent(event, turn) {
  const view = appState.view;
  const trainer = appState.daily.boss.trainer;

  if (event.type === "switch") {
    const team = view[event.side];
    if (team.active === event.index) return;
    const sprite = spriteFor(uiSide(event.side));
    if (!team.team[team.active].fainted) {
      await playAnimation(sprite, "anim-recall", 300);
    }
    sprite.classList.add("is-fainted");
    team.active = event.index;
    logEvent(event.side === "player"
      ? `Turn ${turn}: You sent out ${event.species}!`
      : `Turn ${turn}: 🔴 ${trainer} sent out ${event.species}!`);
    renderBattleUI();
    await sendOutAnimation(uiSide(event.side));
  } else if (event.type === "miss") {
    logEvent(`Turn ${turn}: ${event.species} used ${event.move}, but it missed!`);
    await playAnimation(spriteFor(uiSide(event.side)), `anim-lunge-${uiSide(event.side)}`, 320);
    showBanner("Missed!", "immune");
    await sleep(350);
  } else if (event.type === "move") {
    const m = event.multiplier;
    const effStr = event.status ? "" : m > 1.0 ? " Super effective!" : (m === 0 ? " No effect!" : (m < 1.0 ? " Not very effective..." : ""));
    const dmgStr = event.status ? "" : ` (${event.damage} dmg)`;
    logEvent(`Turn ${turn}: ${event.species} used ${event.move}!${effStr}${dmgStr}`, m > 1.0 && !event.status ? "damage" : "");
    await attackAnimation(uiSide(event.side), event.status ? 1 : m);

    const target = activeMon(event.target);
    target.hp = event.hp;
    const prefix = event.target === "player" ? "player" : "opp";
    updateHpBar(`${prefix}-hp-bar`, `${prefix}-hp-text`, target.hp, target.maxHp);
    await sleep(350);
  } else if (event.type === "tera") {
    logEvent(`Turn ${turn}: ${event.species} terastallized into the ${capitalize(event.teraType)} type!`);
    showBanner("Terastallized!", "super");
    await sleep(350);
  } else if (event.type === "faint") {
    view[event.side].team[event.index].fainted = true;
    logEvent(`💥 ${event.species} fainted!`, "faint");
    await faintAnimation(uiSide(event.side));
    renderTeamDots(event.side === "player" ? "player-team-dots" : "opp-team-dots", view[event.side].team);
  }
}

async function submitAction(action) {
  if (appState.busy || battleOver()) return;
  setBusy(true);

  const turn = appState.battle.turn;
  let result;
  try {
    result = await api(`/api/battle/${appState.battle.battleId}/action`, action);
  } catch (err) {
    setBusy(false);
    setMessage(`⚠️ ${err.message}`);
    return;
  }

  if (action.type === "switch" && !appState.battle.mustSwitch) {
    logEvent(`Turn ${turn}: You recalled ${activeMon("player").species}!`);
  }
  appState.battle = result.state;
  for (const event of result.events) {
    await playEvent(event, turn);
  }

  // Resync with the authoritative server state after the animations
  appState.view = structuredClone(result.state);
  renderBattleUI();
  if (result.state.over) {
    endBattle(result.state.winner);
  } else {
    setBusy(false);
  }
}

function openSwitchModal() {
  if (appState.busy || battleOver()) return;
  const forced = appState.battle.mustSwitch;
  document.getElementById("close-switch-btn").classList.toggle("hidden", forced);
  const grid = document.getElementById("bench-grid");
  grid.innerHTML = "";
  const legal = new Set(appState.battle.legal.switches);

  appState.view.player.team.forEach((mon, idx) => {
    if (idx === appState.view.player.active) return;

    const pct = Math.max(0, Math.min(100, (mon.hp / mon.maxHp) * 100));
    const hpClass = pct <= 20 ? "danger" : (pct <= 50 ? "warning" : "");
    const card = document.createElement("div");
    card.className = `bench-card ${legal.has(idx) ? '' : 'disabled'}`;
    card.innerHTML = `
      <div class="bench-sprite-wrap"></div>
      <div class="bench-info">
        <div class="bench-name">${mon.species}</div>
        <div class="hp-bar-outer bench-hp"><div class="hp-bar-inner ${hpClass}" style="width:${pct}%"></div></div>
        <div class="bench-hp-text">${mon.fainted ? "Fainted" : `${mon.hp} / ${mon.maxHp} HP`}</div>
      </div>
    `;
    card.querySelector(".bench-sprite-wrap").appendChild(spriteImg(mon.species, "bench-sprite", { animated: false }));
    if (legal.has(idx)) {
      card.addEventListener("click", () => submitAction({ type: "switch", index: idx }));
    }
    grid.appendChild(card);
  });

  showPanel("party");
  setMessage(forced ? `${activeMon("player").species} fainted! Choose your next Pokémon.` : "Choose a Pokémon.");
}

function closeSwitchModal() {
  if (appState.busy || battleOver() || appState.battle.mustSwitch) return;
  setBusy(false);
}

function endBattle(winner) {
  const playerWon = winner === "player";
  const title = appState.daily.boss.title;
  setBusy(false);

  const turns = appState.battle.turn - 1;
  const survivors = appState.battle.player.team.filter(m => !m.fainted).length;
  if (playerWon) {
    logEvent(`🏆 VICTORY! You defeated ${title}!`, "faint");
  } else if (winner === "draw") {
    logEvent(`🤝 DRAW! The battle hit the turn limit.`, "faint");
  } else {
    logEvent(`💀 DEFEAT! ${title} proved victorious...`, "faint");
  }

  document.getElementById("result-title").textContent = playerWon ? "🏆 Victory!" : (winner === "draw" ? "🤝 Draw" : "💀 Defeat");
  document.getElementById("result-detail").textContent = playerWon
    ? `You conquered Daily Red ${appState.dateStr} in ${turns} turns with ${survivors} Pokémon standing.`
    : `${title}'s team held out on turn ${turns}.`;
  const overlay = document.getElementById("result-overlay");
  overlay.classList.toggle("won", playerWon);
  overlay.classList.remove("hidden");
}

function backToDraft() {
  document.getElementById("result-overlay").classList.add("hidden");
  document.getElementById("battle-section").classList.add("hidden");
  document.getElementById("draft-section").classList.remove("hidden");
  updateUI();
}

// ----------------------------------------------------
// INITIALIZATION
// ----------------------------------------------------

function showDraftError(message) {
  const grid = document.getElementById("draft-grid");
  const note = document.createElement("p");
  note.className = "draft-error";
  note.textContent = `⚠️ ${message}`;
  grid.prepend(note);
}

async function loadDaily() {
  const grid = document.getElementById("draft-grid");
  try {
    appState.daily = await api(`/api/daily/${appState.dateStr}`);
  } catch (err) {
    grid.innerHTML = "";
    showDraftError(`Couldn't reach the Daily Red engine (${err.message}). Start it with: python -m arena.web`);
    return;
  }

  const odds = appState.daily.odds;
  const oddsBadge = document.getElementById("daily-odds-badge");
  if (oddsBadge) {
    oddsBadge.textContent = `⚡ Odds: ${Math.round(odds.winRate)}% (${odds.difficulty})`;
    oddsBadge.title = `Engine win rate over ${odds.matches} simulated battles`;
  }

  grid.innerHTML = "";
  appState.daily.pool.forEach(mon => {
    grid.appendChild(renderCard(mon));
  });
  updateUI();
}

function init() {
  const dateBadge = document.getElementById("daily-date-badge");
  if (dateBadge) {
    dateBadge.textContent = `📅 ${appState.dateStr}`;
  }

  const startBtn = document.getElementById("start-battle-btn");
  if (startBtn) {
    startBtn.addEventListener("click", startBattle);
  }

  const switchBtn = document.getElementById("open-switch-btn");
  if (switchBtn) {
    switchBtn.addEventListener("click", openSwitchModal);
  }

  const closeSwitchBtn = document.getElementById("close-switch-btn");
  if (closeSwitchBtn) {
    closeSwitchBtn.addEventListener("click", closeSwitchModal);
  }

  document.getElementById("fight-btn")?.addEventListener("click", () => {
    if (appState.busy || battleOver()) return;
    showPanel("fight");
  });
  document.getElementById("fight-back-btn")?.addEventListener("click", closeSwitchModal);
  document.getElementById("run-btn")?.addEventListener("click", () => {
    setMessage("No! There's no running from a Trainer battle!");
  });

  const playAgainBtn = document.getElementById("play-again-btn");
  if (playAgainBtn) {
    playAgainBtn.addEventListener("click", backToDraft);
  }

  const field = document.getElementById("battlefield");
  if (field) {
    field.style.setProperty("--battle-bg", `url("${BATTLE_BACKGROUND}")`);
  }

  updateUI();
  loadDaily();
}

document.addEventListener("DOMContentLoaded", init);
