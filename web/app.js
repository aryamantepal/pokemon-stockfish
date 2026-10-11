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

  appState.battle.playerActiveIdx = 0;
  appState.battle.redActiveIdx = 0;
  appState.battle.turn = 1;
  appState.battle.isOver = false;

  // Toggle screens
  document.getElementById("draft-section").classList.add("hidden");
  document.getElementById("battle-section").classList.remove("hidden");

  // Log battle start
  logEvent(`⚔️ Battle Started! Champion Red challenges you!`);
  logEvent(`🔴 Red sent out ${appState.battle.redTeam[0].species}!`);
  logEvent(`⚡ You sent out ${appState.battle.playerTeam[0].species}!`);

  renderBattleUI();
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

  // Player display
  document.getElementById("player-name").textContent = pMon.species;
  document.getElementById("player-level").textContent = `Lv. ${pMon.level}`;
  renderTypePills("player-type-tags", pMon.types);
  updateHpBar("player-hp-bar", "player-hp-text", pMon.currentHp, pMon.maxHp);
  renderTeamDots("player-team-dots", b.playerTeam);

  // Turn number
  document.getElementById("current-turn-num").textContent = b.turn;

  // Render player moves
  renderMoveButtons(pMon);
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
    .map(m => `<div class="dot ${m.isFainted ? 'fainted' : 'alive'}"></div>`)
    .join("");
}

function renderMoveButtons(activeMon) {
  const grid = document.getElementById("move-buttons-grid");
  grid.innerHTML = "";

  activeMon.moves.forEach(mName => {
    const data = MOVE_DATA[mName] || { type: "normal", power: 70 };
    const btn = document.createElement("button");
    btn.className = "move-btn";
    btn.innerHTML = `
      <span class="move-btn-name">${mName}</span>
      <span class="type-pill type-${data.type}">${data.type} &bull; ${data.power}</span>
    `;
    btn.addEventListener("click", () => handlePlayerMove(mName));
    grid.appendChild(btn);
  });
}

function logEvent(msg, className = "") {
  const log = document.getElementById("battle-log");
  const entry = document.createElement("div");
  entry.className = `log-entry ${className}`;
  entry.textContent = msg;
  log.appendChild(entry);
  log.scrollTop = log.scrollHeight;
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

function handlePlayerMove(playerMoveName) {
  if (appState.battle.isOver) return;

  const b = appState.battle;
  const pMon = b.playerTeam[b.playerActiveIdx];
  const rMon = b.redTeam[b.redActiveIdx];
  const redMoveName = chooseRedMove(rMon, pMon);

  const pFirst = pMon.spe >= rMon.spe;
  const turnOrder = pFirst
    ? [{ actor: "player", mon: pMon, target: rMon, move: playerMoveName }, { actor: "red", mon: rMon, target: pMon, move: redMoveName }]
    : [{ actor: "red", mon: rMon, target: pMon, move: redMoveName }, { actor: "player", mon: pMon, target: rMon, move: playerMoveName }];

  for (const step of turnOrder) {
    if (step.mon.isFainted || b.isOver) continue;

    const { damage, multiplier } = calculateDamage(step.mon, step.target, step.move);
    step.target.currentHp = Math.max(0, step.target.currentHp - damage);

    let effStr = multiplier > 1.0 ? " Super effective!" : (multiplier < 1.0 && multiplier > 0 ? " Not very effective..." : (multiplier === 0 ? " No effect!" : ""));
    const actorName = step.actor === "player" ? step.mon.species : `Red's ${step.mon.species}`;
    logEvent(`Turn ${b.turn}: ${actorName} used ${step.move}!${effStr} (${damage} dmg)`, multiplier > 1.0 ? "damage" : "");

    if (step.target.currentHp <= 0) {
      step.target.isFainted = true;
      logEvent(`💥 ${step.target.species} fainted!`, "faint");

      if (step.actor === "player") {
        // Red loses a mon
        const nextRedIdx = b.redTeam.findIndex(m => !m.isFainted);
        if (nextRedIdx === -1) {
          endBattle(true);
          return;
        } else {
          b.redActiveIdx = nextRedIdx;
          logEvent(`🔴 Red sent out ${b.redTeam[nextRedIdx].species}!`);
        }
      } else {
        // Player loses a mon
        const nextPlayerIdx = b.playerTeam.findIndex(m => !m.isFainted);
        if (nextPlayerIdx === -1) {
          endBattle(false);
          return;
        } else {
          b.playerActiveIdx = nextPlayerIdx;
          logEvent(`⚡ You sent out ${b.playerTeam[nextPlayerIdx].species}!`);
        }
      }
      break;
    }
  }

  b.turn++;
  renderBattleUI();
}

function handlePlayerSwitch(targetIdx) {
  const b = appState.battle;
  if (b.isOver || targetIdx === b.playerActiveIdx) return;

  const targetMon = b.playerTeam[targetIdx];
  if (targetMon.isFainted) return;

  closeSwitchModal();
  logEvent(`Turn ${b.turn}: You recalled ${b.playerTeam[b.playerActiveIdx].species} and sent out ${targetMon.species}!`);
  b.playerActiveIdx = targetIdx;

  // Red attacks the incoming Pokémon
  const rMon = b.redTeam[b.redActiveIdx];
  const redMoveName = chooseRedMove(rMon, targetMon);
  const { damage, multiplier } = calculateDamage(rMon, targetMon, redMoveName);
  targetMon.currentHp = Math.max(0, targetMon.currentHp - damage);

  let effStr = multiplier > 1.0 ? " Super effective!" : "";
  logEvent(`Turn ${b.turn}: Red's ${rMon.species} used ${redMoveName}!${effStr} (${damage} dmg)`);

  if (targetMon.currentHp <= 0) {
    targetMon.isFainted = true;
    logEvent(`💥 ${targetMon.species} fainted!`, "faint");
    const nextPlayerIdx = b.playerTeam.findIndex(m => !m.isFainted);
    if (nextPlayerIdx === -1) {
      endBattle(false);
      return;
    } else {
      b.playerActiveIdx = nextPlayerIdx;
      logEvent(`⚡ You sent out ${b.playerTeam[nextPlayerIdx].species}!`);
    }
  }

  b.turn++;
  renderBattleUI();
}

function openSwitchModal() {
  const modal = document.getElementById("switch-modal");
  const grid = document.getElementById("bench-grid");
  grid.innerHTML = "";

  appState.battle.playerTeam.forEach((mon, idx) => {
    if (idx === appState.battle.playerActiveIdx) return;

    const card = document.createElement("div");
    card.className = `bench-card ${mon.isFainted ? 'disabled' : ''}`;
    card.innerHTML = `
      <div style="font-weight:700;">${mon.species}</div>
      <div style="font-size:0.8rem; color:var(--text-muted);">${mon.currentHp} / ${mon.maxHp} HP</div>
    `;
    if (!mon.isFainted) {
      card.addEventListener("click", () => handlePlayerSwitch(idx));
    }
    grid.appendChild(card);
  });

  modal.classList.remove("hidden");
}

function closeSwitchModal() {
  document.getElementById("switch-modal").classList.add("hidden");
}

function endBattle(playerWon) {
  appState.battle.isOver = true;
  appState.battle.winner = playerWon ? "player" : "red";
  renderBattleUI();

  if (playerWon) {
    logEvent(`🏆 VICTORY! You defeated Champion Red!`, "faint");
    alert(`🏆 VICTORY! You conquered Daily Red #${appState.dateStr} in ${appState.battle.turn} turns!`);
  } else {
    logEvent(`💀 DEFEAT! Champion Red proved victorious...`, "faint");
    alert(`💀 DEFEAT! Champion Red's team overcame your draft on turn ${appState.battle.turn}.`);
  }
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

  updateUI();
}

document.addEventListener("DOMContentLoaded", init);
