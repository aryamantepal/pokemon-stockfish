/**
 * Daily Red 🔴 — Client Application
 * Full interactive daily drafting, real-time battle loop, and Red AI.
 */

// Type Chart Multipliers
const TYPE_CHART = {
  normal: { rock: 0.5, ghost: 0.0, steel: 0.5 },
  fire: { fire: 0.5, water: 0.5, grass: 2.0, ice: 2.0, bug: 2.0, rock: 0.5, dragon: 0.5, steel: 2.0 },
  water: { fire: 2.0, water: 0.5, grass: 0.5, ground: 2.0, rock: 2.0, dragon: 0.5 },
  electric: { water: 2.0, electric: 0.5, grass: 0.5, ground: 0.0, flying: 2.0, dragon: 0.5 },
  grass: { fire: 0.5, water: 2.0, grass: 0.5, poison: 0.5, ground: 2.0, flying: 0.5, bug: 0.5, rock: 2.0, dragon: 0.5, steel: 0.5 },
  ice: { fire: 0.5, water: 0.5, grass: 2.0, ice: 0.5, ground: 2.0, flying: 2.0, dragon: 2.0, steel: 0.5 },
  fighting: { normal: 2.0, ice: 2.0, poison: 0.5, flying: 0.5, psychic: 0.5, bug: 0.5, rock: 2.0, ghost: 0.0, dark: 2.0, steel: 2.0, fairy: 0.5 },
  poison: { grass: 2.0, poison: 0.5, ground: 0.5, rock: 0.5, ghost: 0.5, steel: 0.0, fairy: 2.0 },
  ground: { fire: 2.0, electric: 2.0, grass: 0.5, poison: 2.0, flying: 0.0, bug: 0.5, rock: 2.0, steel: 2.0 },
  flying: { electric: 0.5, grass: 2.0, fighting: 2.0, bug: 2.0, rock: 0.5, steel: 0.5 },
  psychic: { fighting: 2.0, poison: 2.0, psychic: 0.5, dark: 0.0, steel: 0.5 },
  bug: { fire: 0.5, grass: 2.0, fighting: 0.5, poison: 0.5, flying: 0.5, psychic: 2.0, ghost: 0.5, dark: 2.0, steel: 0.5, fairy: 0.5 },
  rock: { fire: 2.0, ice: 2.0, fighting: 0.5, ground: 0.5, flying: 2.0, bug: 2.0, steel: 0.5 },
  ghost: { normal: 0.0, psychic: 2.0, ghost: 2.0, dark: 0.5 },
  dragon: { dragon: 2.0, steel: 0.5, fairy: 0.0 },
  dark: { fighting: 0.5, psychic: 2.0, ghost: 2.0, dark: 0.5, fairy: 0.5 },
  steel: { fire: 0.5, water: 0.5, electric: 0.5, ice: 2.0, rock: 2.0, steel: 0.5, fairy: 2.0 },
  fairy: { fire: 0.5, fighting: 2.0, poison: 0.5, dragon: 2.0, dark: 2.0, steel: 0.5 },
};

function getTypeMultiplier(atkType, defTypes) {
  const atk = atkType.toLowerCase();
  if (!TYPE_CHART[atk]) return 1.0;
  let mult = 1.0;
  for (const dt of defTypes) {
    if (TYPE_CHART[atk][dt.toLowerCase()] !== undefined) {
      mult *= TYPE_CHART[atk][dt.toLowerCase()];
    }
  }
  return mult;
}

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

// Full move dictionary
const MOVE_DATA = {
  "Earthquake": { type: "ground", power: 100, acc: 1.0, cat: "physical" },
  "Outrage": { type: "dragon", power: 120, acc: 1.0, cat: "physical" },
  "Stone Edge": { type: "rock", power: 100, acc: 0.8, cat: "physical" },
  "Crunch": { type: "dark", power: 80, acc: 1.0, cat: "physical" },
  "Aura Sphere": { type: "fighting", power: 80, acc: 1.0, cat: "special" },
  "Flash Cannon": { type: "steel", power: 80, acc: 1.0, cat: "special" },
  "Shadow Ball": { type: "ghost", power: 80, acc: 1.0, cat: "special" },
  "Sludge Bomb": { type: "poison", power: 90, acc: 1.0, cat: "special" },
  "Extreme Speed": { type: "normal", power: 80, acc: 1.0, cat: "physical" },
  "Meteor Mash": { type: "steel", power: 90, acc: 0.9, cat: "physical" },
  "Zen Headbutt": { type: "psychic", power: 80, acc: 0.9, cat: "physical" },
  "Draco Meteor": { type: "dragon", power: 130, acc: 0.9, cat: "special" },
  "Flamethrower": { type: "fire", power: 90, acc: 1.0, cat: "special" },
  "Bullet Punch": { type: "steel", power: 40, acc: 1.0, cat: "physical" },
  "X-Scissor": { type: "bug", power: 80, acc: 1.0, cat: "physical" },
  "Waterfall": { type: "water", power: 80, acc: 1.0, cat: "physical" },
  "Ice Fang": { type: "ice", power: 65, acc: 0.95, cat: "physical" },
  "Moonblast": { type: "fairy", power: 95, acc: 1.0, cat: "special" },
  "Psychic": { type: "psychic", power: 90, acc: 1.0, cat: "special" },
  "Surf": { type: "water", power: 90, acc: 1.0, cat: "special" },
  "Ice Beam": { type: "ice", power: 90, acc: 1.0, cat: "special" },
  "Flare Blitz": { type: "fire", power: 120, acc: 1.0, cat: "physical" },
  "Close Combat": { type: "fighting", power: 120, acc: 1.0, cat: "physical" },
  "Ice Shard": { type: "ice", power: 40, acc: 1.0, cat: "physical" },
  "Night Slash": { type: "dark", power: 70, acc: 1.0, cat: "physical" },
  "Thunderbolt": { type: "electric", power: 90, acc: 1.0, cat: "special" },
  // Red's Moves
  "Volt Tackle": { type: "electric", power: 120, acc: 1.0, cat: "physical" },
  "Iron Tail": { type: "steel", power: 100, acc: 0.75, cat: "physical" },
  "Quick Attack": { type: "normal", power: 40, acc: 1.0, cat: "physical" },
  "Air Slash": { type: "flying", power: 75, acc: 0.95, cat: "special" },
  "Solar Beam": { type: "grass", power: 120, acc: 1.0, cat: "special" },
  "Focus Blast": { type: "fighting", power: 120, acc: 0.70, cat: "special" },
  "Hydro Cannon": { type: "water", power: 150, acc: 0.90, cat: "special" },
  "Blizzard": { type: "ice", power: 110, acc: 0.70, cat: "special" },
  "Giga Drain": { type: "grass", power: 75, acc: 1.0, cat: "special" },
  "Earth Power": { type: "ground", power: 90, acc: 1.0, cat: "special" },
  "Body Slam": { type: "normal", power: 85, acc: 1.0, cat: "physical" },
  "Heavy Slam": { type: "steel", power: 100, acc: 1.0, cat: "physical" },
};

// Candidate Pokémon roster matching pkmn_engine/daily.py
const CANDIDATE_POOL = [
  { species: "Garchomp", types: ["dragon", "ground"], hp: 357, atk: 359, def: 226, spa: 176, spd: 206, spe: 303, moves: ["Earthquake", "Outrage", "Stone Edge", "Crunch"] },
  { species: "Tyranitar", types: ["rock", "dark"], hp: 341, atk: 367, def: 256, spa: 206, spd: 236, spe: 141, moves: ["Stone Edge", "Crunch", "Earthquake", "Ice Fang"] },
  { species: "Lucario", types: ["fighting", "steel"], hp: 281, atk: 319, def: 176, spa: 329, spd: 176, spe: 279, moves: ["Aura Sphere", "Flash Cannon", "Psychic", "Close Combat"] },
  { species: "Gengar", types: ["ghost", "poison"], hp: 261, atk: 149, def: 156, spa: 359, spd: 186, spe: 319, moves: ["Shadow Ball", "Sludge Bomb", "Thunderbolt", "Psychic"] },
  { species: "Dragonite", types: ["dragon", "flying"], hp: 323, atk: 367, def: 226, spa: 216, spd: 236, spe: 196, moves: ["Extreme Speed", "Outrage", "Earthquake", "Flamethrower"] },
  { species: "Metagross", types: ["steel", "psychic"], hp: 301, atk: 369, def: 296, spa: 206, spd: 216, spe: 176, moves: ["Meteor Mash", "Zen Headbutt", "Earthquake", "Bullet Punch"] },
  { species: "Salamence", types: ["dragon", "flying"], hp: 331, atk: 369, def: 196, spa: 256, spd: 196, spe: 299, moves: ["Draco Meteor", "Flamethrower", "Earthquake", "Outrage"] },
  { species: "Scizor", types: ["bug", "steel"], hp: 281, atk: 359, def: 236, spa: 131, spd: 196, spe: 166, moves: ["Bullet Punch", "X-Scissor", "Close Combat", "Night Slash"] },
  { species: "Gyarados", types: ["water", "flying"], hp: 331, atk: 349, def: 194, spa: 140, spd: 236, spe: 201, moves: ["Waterfall", "Ice Fang", "Earthquake", "Outrage"] },
  { species: "Gardevoir", types: ["psychic", "fairy"], hp: 277, atk: 149, def: 166, spa: 349, spd: 266, spe: 196, moves: ["Moonblast", "Psychic", "Shadow Ball", "Thunderbolt"] },
  { species: "Milotic", types: ["water"], hp: 331, atk: 140, def: 194, spa: 236, spd: 286, spe: 198, moves: ["Surf", "Ice Beam", "Recover", "Moonblast"] },
  { species: "Infernape", types: ["fire", "fighting"], hp: 293, atk: 287, def: 178, spa: 287, spd: 178, spe: 315, moves: ["Flare Blitz", "Close Combat", "Stone Edge", "Flamethrower"] },
  { species: "Weavile", types: ["dark", "ice"], hp: 281, atk: 339, def: 166, spa: 112, spd: 206, spe: 349, moves: ["Ice Shard", "Night Slash", "Ice Beam", "X-Scissor"] },
  { species: "Magnezone", types: ["electric", "steel"], hp: 281, atk: 158, def: 266, spa: 359, spd: 216, spe: 140, moves: ["Thunderbolt", "Flash Cannon", "Volt Tackle", "Body Slam"] },
];

function getChampionRedTeam() {
  return [
    { species: "Red's Pikachu", types: ["electric"], hp: 211, maxHp: 211, level: 88, atk: 250, def: 120, spa: 240, spd: 140, spe: 290, moves: ["Volt Tackle", "Iron Tail", "Quick Attack", "Thunderbolt"] },
    { species: "Red's Charizard", types: ["fire", "flying"], hp: 260, maxHp: 260, level: 84, atk: 180, def: 178, spa: 280, spd: 190, spe: 270, moves: ["Flamethrower", "Air Slash", "Solar Beam", "Focus Blast"] },
    { species: "Red's Blastoise", types: ["water"], hp: 270, maxHp: 270, level: 84, atk: 185, def: 240, spa: 220, spd: 245, spe: 180, moves: ["Hydro Cannon", "Blizzard", "Flash Cannon", "Focus Blast"] },
    { species: "Red's Venusaur", types: ["grass", "poison"], hp: 275, maxHp: 275, level: 84, atk: 175, def: 200, spa: 260, spd: 240, spe: 195, moves: ["Giga Drain", "Sludge Bomb", "Earth Power", "Solar Beam"] },
    { species: "Red's Snorlax", types: ["normal"], hp: 420, maxHp: 420, level: 82, atk: 280, def: 160, spa: 140, spd: 280, spe: 110, moves: ["Body Slam", "Heavy Slam", "Crunch", "Earthquake"] },
    { species: "Red's Lapras", types: ["water", "ice"], hp: 370, maxHp: 370, level: 80, atk: 170, def: 180, spa: 220, spd: 215, spe: 145, moves: ["Ice Beam", "Surf", "Thunderbolt", "Psychic"] },
  ];
}

class SeededPRNG {
  constructor(seed) {
    this.seed = seed % 2147483647;
    if (this.seed <= 0) this.seed += 2147483646;
  }
  next() {
    this.seed = (this.seed * 16807) % 2147483647;
    return (this.seed - 1) / 2147483646;
  }
}

function stringToSeed(str) {
  let hash = 0;
  for (let i = 0; i < str.length; i++) {
    hash = (hash << 5) - hash + str.charCodeAt(i);
    hash |= 0;
  }
  return Math.abs(hash);
}

function getTodayDateString() {
  const now = new Date();
  const year = now.getFullYear();
  const month = String(now.getMonth() + 1).padStart(2, "0");
  const day = String(now.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function getDailyCandidates(dateStr) {
  const seed = stringToSeed(dateStr);
  const rng = new SeededPRNG(seed);
  const poolCopy = [...CANDIDATE_POOL];
  const selected = [];

  const count = Math.min(12, poolCopy.length);
  for (let i = 0; i < count; i++) {
    const idx = Math.floor(rng.next() * poolCopy.length);
    selected.push(poolCopy.splice(idx, 1)[0]);
  }
  return selected;
}

// Global Application & Battle State
const appState = {
  dateStr: getTodayDateString(),
  candidates: [],
  selectedSpecies: new Set(),
  
  // Battle runtime
  battle: {
    turn: 1,
    playerTeam: [],
    redTeam: [],
    playerActiveIdx: 0,
    redActiveIdx: 0,
    isOver: false,
    winner: null,
    busy: false,
  }
};

function renderCard(mon) {
  const card = document.createElement("div");
  card.className = "pokemon-card";
  card.dataset.species = mon.species;

  const typePills = mon.types
    .map(t => `<span class="type-pill type-${t}">${t}</span>`)
    .join("");

  const movePills = mon.moves
    .map(m => `<span class="move-mini-tag">${m}</span>`)
    .join("");

  card.innerHTML = `
    <div class="card-top">
      <div class="card-sprite-wrap"></div>
      <h3 class="mon-name">${mon.species}</h3>
      <div class="select-indicator">✓</div>
    </div>
    <div class="type-tags">
      ${typePills}
    </div>
    <div class="stats-summary">
      <span class="stat-item">HP: <strong>${mon.hp}</strong></span>
      <span class="stat-item">ATK: <strong>${mon.atk}</strong></span>
      <span class="stat-item">SPA: <strong>${mon.spa}</strong></span>
      <span class="stat-item">SPE: <strong>${mon.spe}</strong></span>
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

  counter.textContent = `${count} / 6 Selected`;
  battleBtn.disabled = count !== 6;
}

// ----------------------------------------------------
// BATTLE ENGINE LOGIC
// ----------------------------------------------------

function startBattle() {
  // Build player's team from drafted Pokémon
  appState.battle.playerTeam = Array.from(appState.selectedSpecies).map(name => {
    const proto = CANDIDATE_POOL.find(c => c.species === name);
    return {
      ...proto,
      maxHp: proto.hp,
      currentHp: proto.hp,
      level: 100,
      isFainted: false,
    };
  });

  // Load Champion Red's team
  appState.battle.redTeam = getChampionRedTeam().map(m => ({
    ...m,
    currentHp: m.hp,
    isFainted: false,
  }));

  const b = appState.battle;
  b.playerActiveIdx = 0;
  b.redActiveIdx = 0;
  b.turn = 1;
  b.isOver = false;
  b.winner = null;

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

  logEvent(`⚔️ Battle Started! Champion Red challenges you!`);
  logEvent(`🔴 Red sent out ${b.redTeam[0].species}!`);
  logEvent(`⚡ You sent out ${b.playerTeam[0].species}!`);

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
  const b = appState.battle;
  const pMon = b.playerTeam[b.playerActiveIdx];
  const rMon = b.redTeam[b.redActiveIdx];

  // Opponent display
  document.getElementById("opp-name").textContent = rMon.species;
  document.getElementById("opp-level").textContent = `Lv. ${rMon.level}`;
  renderTypePills("opp-type-tags", rMon.types);
  updateHpBar("opp-hp-bar", "opp-hp-text", rMon.currentHp, rMon.maxHp);
  renderTeamDots("opp-team-dots", b.redTeam);
  setSprite(document.getElementById("opp-sprite"), rMon.species);

  // Player display
  document.getElementById("player-name").textContent = pMon.species;
  document.getElementById("player-level").textContent = `Lv. ${pMon.level}`;
  renderTypePills("player-type-tags", pMon.types);
  updateHpBar("player-hp-bar", "player-hp-text", pMon.currentHp, pMon.maxHp);
  renderTeamDots("player-team-dots", b.playerTeam);
  setSprite(document.getElementById("player-sprite"), pMon.species, { back: true });

  // Turn number
  document.getElementById("current-turn-num").textContent = b.turn;

  // Render player moves
  renderMoveButtons(pMon);
  setBusy(b.busy);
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
    .map(m => `<div class="dot ${m.isFainted ? 'fainted' : 'alive'}" title="${m.species}"></div>`)
    .join("");
}

function capitalize(word) {
  return word.charAt(0).toUpperCase() + word.slice(1);
}

// X/Y-style move buttons with Showdown's type and category icons
function renderMoveButtons(activeMon) {
  const grid = document.getElementById("move-buttons-grid");
  grid.innerHTML = "";

  activeMon.moves.forEach(mName => {
    const data = MOVE_DATA[mName] || { type: "normal", power: 70, cat: "physical" };
    const btn = document.createElement("button");
    btn.className = `move-btn type-${data.type}`;
    btn.innerHTML = `
      <span class="move-btn-name">${mName}</span>
      <span class="move-btn-meta">
        <img class="move-icon" alt="${data.type}" src="${SHOWDOWN_ROOT}/sprites/types/${capitalize(data.type)}.png" onerror="this.remove()">
        <img class="move-icon" alt="${data.cat || "physical"}" src="${SHOWDOWN_ROOT}/sprites/categories/${capitalize(data.cat || "physical")}.png" onerror="this.remove()">
        <span class="move-power">${data.power ? `${data.power} BP` : "—"}</span>
      </span>
    `;
    btn.addEventListener("click", () => handlePlayerMove(mName));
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

// Locks the controls while a turn animates; when idle the touch screen shows the command menu
function setBusy(busy) {
  const b = appState.battle;
  b.busy = busy;
  const locked = busy || b.isOver;
  document.querySelectorAll("#move-buttons-grid .move-btn, #ds-menu .ds-btn").forEach(btn => { btn.disabled = locked; });
  if (locked) {
    showPanel(null);
  } else {
    showPanel("menu");
    setMessage(`What will ${b.playerTeam[b.playerActiveIdx].species} do?`);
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

// Damage Calculation
function calculateDamage(attacker, defender, moveName) {
  const move = MOVE_DATA[moveName] || { type: "normal", power: 70, cat: "physical" };
  const atk = move.cat === "physical" ? attacker.atk : attacker.spa;
  const def = move.cat === "physical" ? defender.def : defender.spd;

  const base = ((((2 * attacker.level / 5) + 2) * move.power * atk / Math.max(1, def)) / 50) + 2;
  const stab = attacker.types.includes(move.type) ? 1.5 : 1.0;
  const typeMult = getTypeMultiplier(move.type, defender.types);

  const roll = 0.85 + Math.random() * 0.15;
  const dmg = Math.max(1, Math.floor(base * stab * typeMult * roll));
  return { damage: dmg, multiplier: typeMult };
}

// Red's AI: Evaluates highest expected damage against player active
function chooseRedMove(redMon, playerMon) {
  let bestMove = redMon.moves[0];
  let bestScore = -1;

  for (const m of redMon.moves) {
    const info = MOVE_DATA[m] || { type: "normal", power: 60 };
    const mult = getTypeMultiplier(info.type, playerMon.types);
    const score = info.power * mult;
    if (score > bestScore) {
      bestScore = score;
      bestMove = m;
    }
  }
  return bestMove;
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

// Resolves one attack with animations. Returns true when the defender fainted
// (which ends the turn), and handles sending in the replacement or ending the battle.
async function resolveAttack(actor, attacker, defender, moveName) {
  const b = appState.battle;
  const { damage, multiplier } = calculateDamage(attacker, defender, moveName);
  defender.currentHp = Math.max(0, defender.currentHp - damage);

  const effStr = multiplier > 1.0 ? " Super effective!" : (multiplier < 1.0 && multiplier > 0 ? " Not very effective..." : (multiplier === 0 ? " No effect!" : ""));
  logEvent(`Turn ${b.turn}: ${attacker.species} used ${moveName}!${effStr} (${damage} dmg)`, multiplier > 1.0 ? "damage" : "");

  await attackAnimation(actor === "player" ? "player" : "opp", multiplier);
  if (actor === "player") {
    updateHpBar("opp-hp-bar", "opp-hp-text", defender.currentHp, defender.maxHp);
  } else {
    updateHpBar("player-hp-bar", "player-hp-text", defender.currentHp, defender.maxHp);
  }
  await sleep(350);

  if (defender.currentHp > 0) return false;

  defender.isFainted = true;
  logEvent(`💥 ${defender.species} fainted!`, "faint");
  const defenderSide = actor === "player" ? "opp" : "player";
  await faintAnimation(defenderSide);

  if (actor === "player") {
    const nextRedIdx = b.redTeam.findIndex(m => !m.isFainted);
    if (nextRedIdx === -1) {
      endBattle(true);
      return true;
    }
    b.redActiveIdx = nextRedIdx;
    logEvent(`🔴 Red sent out ${b.redTeam[nextRedIdx].species}!`);
  } else {
    const nextPlayerIdx = b.playerTeam.findIndex(m => !m.isFainted);
    if (nextPlayerIdx === -1) {
      endBattle(false);
      return true;
    }
    b.playerActiveIdx = nextPlayerIdx;
    logEvent(`⚡ You sent out ${b.playerTeam[nextPlayerIdx].species}!`);
  }
  renderBattleUI();
  await sendOutAnimation(defenderSide);
  return true;
}

async function handlePlayerMove(playerMoveName) {
  const b = appState.battle;
  if (b.isOver || b.busy) return;
  setBusy(true);

  const pMon = b.playerTeam[b.playerActiveIdx];
  const rMon = b.redTeam[b.redActiveIdx];
  const redMoveName = chooseRedMove(rMon, pMon);

  const pFirst = pMon.spe >= rMon.spe;
  const turnOrder = pFirst
    ? [{ actor: "player", mon: pMon, target: rMon, move: playerMoveName }, { actor: "red", mon: rMon, target: pMon, move: redMoveName }]
    : [{ actor: "red", mon: rMon, target: pMon, move: redMoveName }, { actor: "player", mon: pMon, target: rMon, move: playerMoveName }];

  for (const step of turnOrder) {
    if (step.mon.isFainted || b.isOver) continue;
    const fainted = await resolveAttack(step.actor, step.mon, step.target, step.move);
    if (fainted) break;
  }

  if (!b.isOver) {
    b.turn++;
    renderBattleUI();
  }
  setBusy(false);
}

async function handlePlayerSwitch(targetIdx) {
  const b = appState.battle;
  if (b.isOver || b.busy || targetIdx === b.playerActiveIdx) return;

  const targetMon = b.playerTeam[targetIdx];
  if (targetMon.isFainted) return;

  setBusy(true);
  logEvent(`Turn ${b.turn}: You recalled ${b.playerTeam[b.playerActiveIdx].species} and sent out ${targetMon.species}!`);

  const playerSprite = spriteFor("player");
  await playAnimation(playerSprite, "anim-recall", 300);
  playerSprite.classList.add("is-fainted");
  b.playerActiveIdx = targetIdx;
  renderBattleUI();
  await sendOutAnimation("player");

  // Red attacks the incoming Pokémon
  const rMon = b.redTeam[b.redActiveIdx];
  const redMoveName = chooseRedMove(rMon, targetMon);
  await resolveAttack("red", rMon, targetMon, redMoveName);

  if (!b.isOver) {
    b.turn++;
    renderBattleUI();
  }
  setBusy(false);
}

function openSwitchModal() {
  if (appState.battle.busy || appState.battle.isOver) return;
  const grid = document.getElementById("bench-grid");
  grid.innerHTML = "";

  appState.battle.playerTeam.forEach((mon, idx) => {
    if (idx === appState.battle.playerActiveIdx) return;

    const pct = Math.max(0, Math.min(100, (mon.currentHp / mon.maxHp) * 100));
    const hpClass = pct <= 20 ? "danger" : (pct <= 50 ? "warning" : "");
    const card = document.createElement("div");
    card.className = `bench-card ${mon.isFainted ? 'disabled' : ''}`;
    card.innerHTML = `
      <div class="bench-sprite-wrap"></div>
      <div class="bench-info">
        <div class="bench-name">${mon.species}</div>
        <div class="hp-bar-outer bench-hp"><div class="hp-bar-inner ${hpClass}" style="width:${pct}%"></div></div>
        <div class="bench-hp-text">${mon.isFainted ? "Fainted" : `${mon.currentHp} / ${mon.maxHp} HP`}</div>
      </div>
    `;
    card.querySelector(".bench-sprite-wrap").appendChild(spriteImg(mon.species, "bench-sprite", { animated: false }));
    if (!mon.isFainted) {
      card.addEventListener("click", () => handlePlayerSwitch(idx));
    }
    grid.appendChild(card);
  });

  showPanel("party");
  setMessage("Choose a Pokémon.");
}

function closeSwitchModal() {
  if (appState.battle.busy || appState.battle.isOver) return;
  setBusy(false);
}

function endBattle(playerWon) {
  const b = appState.battle;
  b.isOver = true;
  b.winner = playerWon ? "player" : "red";
  renderBattleUI();

  const survivors = b.playerTeam.filter(m => !m.isFainted).length;
  if (playerWon) {
    logEvent(`🏆 VICTORY! You defeated Champion Red!`, "faint");
  } else {
    logEvent(`💀 DEFEAT! Champion Red proved victorious...`, "faint");
  }

  document.getElementById("result-title").textContent = playerWon ? "🏆 Victory!" : "💀 Defeat";
  document.getElementById("result-detail").textContent = playerWon
    ? `You conquered Daily Red ${appState.dateStr} in ${b.turn} turns with ${survivors} Pokémon standing.`
    : `Champion Red's team overcame your draft on turn ${b.turn}.`;
  const overlay = document.getElementById("result-overlay");
  overlay.classList.toggle("won", playerWon);
  overlay.classList.remove("hidden");
}

function backToDraft() {
  document.getElementById("result-overlay").classList.add("hidden");
  document.getElementById("battle-section").classList.add("hidden");
  document.getElementById("draft-section").classList.remove("hidden");
}

// ----------------------------------------------------
// INITIALIZATION
// ----------------------------------------------------

function init() {
  const dateBadge = document.getElementById("daily-date-badge");
  if (dateBadge) {
    dateBadge.textContent = `📅 ${appState.dateStr}`;
  }

  appState.candidates = getDailyCandidates(appState.dateStr);

  const grid = document.getElementById("draft-grid");
  if (grid) {
    grid.innerHTML = "";
    appState.candidates.forEach(mon => {
      grid.appendChild(renderCard(mon));
    });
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
    if (appState.battle.busy || appState.battle.isOver) return;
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
}

document.addEventListener("DOMContentLoaded", init);
