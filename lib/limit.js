const fs = require('fs');
const path = require('path');

const DATA = path.join(__dirname, '..', 'data');
const LIMIT = path.join(DATA, 'user_limit.json');
const COUNT = path.join(DATA, 'user_count.json');

function readLimit() {
  try {
    const j = JSON.parse(fs.readFileSync(LIMIT, 'utf8'));
    if (j.max === null || j.max === undefined || j.max === 'unlimited' || j.unlimited) return null;
    const n = Math.floor(Number(j.max));
    return Number.isFinite(n) && n >= 0 ? n : null;
  } catch { return null; }
}

const linked = (sessions, except) => [...sessions.values()].filter(S => !S.removed && S.id !== except).length;

function check(sessions, number) {
  const max = readLimit();
  if (max === null) return null;
  const n = linked(sessions, number);
  return n >= max ? `THE BOT IS FULL: ${n} OF ${max} NUMBERS ARE LINKED. THE OWNER CAN RAISE THE LIMIT.` : null;
}

function publish(sessions) {
  try { fs.mkdirSync(DATA, { recursive: true }); fs.writeFileSync(COUNT, JSON.stringify({ linked: linked(sessions), at: Date.now() })); } catch {}
}

function install(sessions) {
  publish(sessions);
  setInterval(() => publish(sessions), 10000).unref();
}

module.exports = { check, install, readLimit };
