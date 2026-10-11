/**
 * Daily Red 🔴 — Client Application
 * Deterministic daily drafting and puzzle controller.
 */

// Candidate Pokémon roster matching pkmn_engine/daily.py
const CANDIDATE_POOL = [
  { species: "Garchomp", types: ["dragon", "ground"], hp: 357, atk: 359, def: 226, spa: 176, spd: 206, spe: 303, moves: ["Earthquake", "Outrage"] },
  { species: "Tyranitar", types: ["rock", "dark"], hp: 341, atk: 367, def: 256, spa: 206, spd: 236, spe: 141, moves: ["Stone Edge", "Crunch"] },
  { species: "Lucario", types: ["fighting", "steel"], hp: 281, atk: 319, def: 176, spa: 329, spd: 176, spe: 279, moves: ["Aura Sphere", "Flash Cannon"] },
  { species: "Gengar", types: ["ghost", "poison"], hp: 261, atk: 149, def: 156, spa: 359, spd: 186, spe: 319, moves: ["Shadow Ball", "Sludge Bomb"] },
  { species: "Dragonite", types: ["dragon", "flying"], hp: 323, atk: 367, def: 226, spa: 216, spd: 236, spe: 196, moves: ["Extreme Speed", "Outrage"] },
  { species: "Metagross", types: ["steel", "psychic"], hp: 301, atk: 369, def: 296, spa: 206, spd: 216, spe: 176, moves: ["Meteor Mash", "Zen Headbutt"] },
  { species: "Salamence", types: ["dragon", "flying"], hp: 331, atk: 369, def: 196, spa: 256, spd: 196, spe: 299, moves: ["Draco Meteor", "Flamethrower"] },
  { species: "Scizor", types: ["bug", "steel"], hp: 281, atk: 359, def: 236, spa: 131, spd: 196, spe: 166, moves: ["Bullet Punch", "X-Scissor"] },
  { species: "Gyarados", types: ["water", "flying"], hp: 331, atk: 349, def: 194, spa: 140, spd: 236, spe: 201, moves: ["Waterfall", "Ice Fang"] },
  { species: "Gardevoir", types: ["psychic", "fairy"], hp: 277, atk: 149, def: 166, spa: 349, spd: 266, spe: 196, moves: ["Moonblast", "Psychic"] },
  { species: "Milotic", types: ["water"], hp: 331, atk: 140, def: 194, spa: 236, spd: 286, spe: 198, moves: ["Surf", "Ice Beam"] },
  { species: "Infernape", types: ["fire", "fighting"], hp: 293, atk: 287, def: 178, spa: 287, spd: 178, spe: 315, moves: ["Flare Blitz", "Close Combat"] },
  { species: "Weavile", types: ["dark", "ice"], hp: 281, atk: 339, def: 166, spa: 112, spd: 206, spe: 349, moves: ["Ice Shard", "Night Slash"] },
  { species: "Magnezone", types: ["electric", "steel"], hp: 281, atk: 158, def: 266, spa: 359, spd: 216, spe: 140, moves: ["Thunderbolt", "Flash Cannon"] },
];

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

// Application State
const appState = {
  dateStr: getTodayDateString(),
  candidates: [],
  selectedSpecies: new Set(),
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
      <div class="moves-label">Signature Moves:</div>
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
      return; // Cap at 6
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

function init() {
  // Update Date Badge
  const dateBadge = document.getElementById("daily-date-badge");
  if (dateBadge) {
    dateBadge.textContent = `📅 ${appState.dateStr}`;
  }

  // Generate candidates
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
    startBtn.addEventListener("click", () => {
      alert(`Team locked with 6 Pokémon: ${Array.from(appState.selectedSpecies).join(", ")}!\nReady for Battle Arena!`);
    });
  }

  updateUI();
}

document.addEventListener("DOMContentLoaded", init);
