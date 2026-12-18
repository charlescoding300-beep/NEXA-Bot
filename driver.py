// Nexa driver: runs ANY Baileys fork and talks to the Python core over WebSocket.
// Every WhatsApp session has its OWN socket, listeners, message cache and group cache.
// Install another fork with:  npm i <fork-name>   (auto-detected on next start)
const fs = require('fs');
const path = require('path');
const WebSocket = require('ws');
const pino = require('pino');

const CORE = process.env.NEXA_CORE;
const FORK = process.env.NEXA_FORK || 'auto';
const SESSIONS = process.env.NEXA_SESSIONS || path.join(__dirname, 'sessions');
const BOT_START = Math.floor(Date.now() / 1000);
fs.mkdirSync(SESSIONS, { recursive: true });

/* ---------- never crash, keep logs quiet ---------- */
process.on('uncaughtException', e => log('err', 'Driver error (avoided a crash)', [String(e?.message || e)]));
process.on('unhandledRejection', e => log('err', 'Driver promise error', [String(e?.message || e)]));
process.on('SIGTERM', () => process.exit(0));
process.on('SIGINT', () => process.exit(0));

// libsignal repeats the same Bad MAC stack / session dumps; count them instead of flooding the log
const origErr = console.error.bind(console), origInfo = console.info.bind(console), origWarn = console.warn.bind(console);
let badMac = 0, badMacAt = Date.now(), dumps = 0, dumpsAt = Date.now();
const isDump = a => typeof a[0] === 'string' && (/^(Closing|Opening) session:$/.test(a[0]) ||
  ['Session already closed', 'Decrypted message with closed session.',
   'Closing open session in favor of incoming prekey bundle',
   'Failed to decrypt message with any known session...'].includes(a[0]));
const noteDump = () => {
  dumps++;
  if (Date.now() - dumpsAt >= 60000) {
    if (dumps) log('warn', 'libsignal', [`${dumps} repetitive messages summarized in the last minute`]);
    dumps = 0; dumpsAt = Date.now();
  }
};
console.info = (...a) => isDump(a) ? noteDump() : origInfo(...a);
console.warn = (...a) => isDump(a) ? noteDump() : origWarn(...a);
console.error = (...a) => {
  if (!a.some(v => typeof v === 'string' && v.includes('Bad MAC'))) return origErr(...a);
  badMac++;
  if (Date.now() - badMacAt >= 60000) {
    log('warn', 'Bad MAC errors', [`${badMac} decrypt errors in the last minute (stacks rate-limited)`]);
    badMac = 0; badMacAt = Date.now();
  }
};

/* ---------- core connection (auto-reconnect, queued sends) ---------- */
let ws, queue = [];
function connect() {
  ws = new WebSocket(CORE, { perMessageDeflate: false });
  ws.on('open', () => { queue.forEach(m => ws.send(m)); queue = []; announce(); });
  ws.on('message', d => handle(JSON.parse(d)).catch(e => emit({ type: 'error', message: e.message })));
  ws.on('close', () => setTimeout(connect, 2000));
  ws.on('error', () => {});
}
function log(kind, title, lines = []) { emit({ type: 'log', kind, title, lines }); }   // printed by the core in the boxed style
function emit(obj) {
  const s = JSON.stringify(obj);
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(s);
  else { queue.push(s); if (queue.length > 5000) queue.shift(); }
}

/* ---------- fork detection ---------- */
function findForks() {
  const nm = path.join(__dirname, 'node_modules');
  const names = [];
  if (!fs.existsSync(nm)) return names;
  for (const e of fs.readdirSync(nm)) {
    if (e.startsWith('@')) {
      for (const s of fs.readdirSync(path.join(nm, e))) names.push(`${e}/${s}`);
    } else names.push(e);
  }
  return names.filter(n => /baileys/i.test(n));
}

async function importFork(name) {
  let mod;
  try { mod = require(name); } catch { mod = await import(name); }   // supports ESM-only forks
  const pick = k => mod[k] ?? mod.default?.[k];
  const make = mod.makeWASocket ?? mod.default?.default ?? mod.default ?? mod;
  const api = {
    name, make,
    useMultiFileAuthState: pick('useMultiFileAuthState'),
    makeCacheableSignalKeyStore: pick('makeCacheableSignalKeyStore'),
    DisconnectReason: pick('DisconnectReason') || { loggedOut: 401, restartRequired: 515, connectionReplaced: 440 },
    fetchLatestBaileysVersion: pick('fetchLatestBaileysVersion'),
    fetchLatestWaWebVersion: pick('fetchLatestWaWebVersion'),
    Browsers: pick('Browsers'), downloadMediaMessage: pick('downloadMediaMessage'),
    BufferJSON: pick('BufferJSON'), initAuthCreds: pick('initAuthCreds'), proto: pick('proto')
  };
  if (typeof make !== 'function' || !api.useMultiFileAuthState) throw new Error('not a Baileys-compatible export');
  return api;
}

let forks = [], found = [];
async function detect() {
  found = findForks();
  const order = FORK !== 'auto' ? [FORK, ...found.filter(f => f !== FORK)] : found;
  forks = [];
  for (const n of order) {
    try { forks.push(await importFork(n)); }
    catch (e) { log('warn', 'Engine skipped', [n, e.message]); }
  }
  if (!forks.length) emit({ type: 'error', message: 'No working Baileys fork found. Run: npm i @whiskeysockets/baileys' });
}
function announce() { emit({ type: 'driver_ready', found, active: forks[0]?.name || 'none' }); }

// Which device WhatsApp is told we are. Default = Ubuntu/Chrome (the standard Baileys pairing example);
// set NEXA_BROWSER=macos or windows in .env to try another one.
function pickBrowser(F) {
  const kind = (process.env.NEXA_BROWSER || 'ubuntu').toLowerCase();
  const B = F.Browsers || {};
  if (kind === 'macos' || kind === 'mac') return B.macOS ? B.macOS('Chrome') : ['Mac OS', 'Chrome', '14.4.1'];
  if (kind === 'windows') return B.windows ? B.windows('Chrome') : ['Windows', 'Chrome', '10.0.22631'];
  return B.ubuntu ? B.ubuntu('Chrome') : ['Ubuntu', 'Chrome', '22.04.4'];
}

// WhatsApp web version: fetched once and reused (no network call on every session start)
let waVersion = null, waVersionAt = 0, waVersionWarned = false;
async function getVersion(F) {
  // manual override, e.g. NEXA_WA_VERSION=2.3000.1052579624 in .env
  const forced = (process.env.NEXA_WA_VERSION || '').split('.').map(Number);
  if (forced.length === 3 && forced.every(Number.isFinite)) return forced;
  if (waVersion && Date.now() - waVersionAt < 6 * 3600 * 1000) return waVersion;
  // WhatsApp refuses linking from an old Web version, so ask WhatsApp itself first
  for (const name of ['fetchLatestWaWebVersion', 'fetchLatestBaileysVersion']) {
    if (!F[name]) continue;
    try {
      const r = await F[name]();
      if (r?.version && !r.error) {
        waVersion = r.version; waVersionAt = Date.now();
        log(r.isLatest === false ? 'warn' : 'info', 'WhatsApp Web version', [`${waVersion.join('.')}  (from ${name}${r.isLatest === false ? ', may be outdated' : ''})`]);
        if (r.isLatest !== false) return waVersion;
      }
    } catch (e) { log('warn', 'Version lookup failed', [`${name}: ${e.message}`]); }
  }
  if (!waVersion && !waVersionWarned) {
    waVersionWarned = true;
    log('warn', 'WhatsApp Web version', ['Could not fetch the live version.', 'Using the library default (linking may be refused).']);
  }
  return waVersion || undefined;
}

function makeTtlCache(ttl = 3600000, max = 5000) {      // retry counters live outside the socket
  const m = new Map();
  return {
    get(k) { const h = m.get(k); if (!h) return undefined; if (Date.now() > h.exp) { m.delete(k); return undefined; } return h.v; },
    set(k, v) { if (m.size >= max) m.delete(m.keys().next().value); m.set(k, { v, exp: Date.now() + ttl }); },
    del(k) { m.delete(k); }, flushAll() { m.clear(); }
  };
}

/* ---------- ack timing (real WhatsApp round trip) ---------- */
const waiters = new Map(), seen = new Map();
function markAck(key) {
  const now = performance.now(), w = waiters.get(key);
  if (w) { waiters.delete(key); w(now); }
  else { seen.set(key, now); if (seen.size > 200) seen.delete(seen.keys().next().value); }
}
function waitAck(key, ms = 8000) {
  return new Promise(res => {
    if (seen.has(key)) { const t = seen.get(key); seen.delete(key); return res(t); }
    const to = setTimeout(() => { waiters.delete(key); res(null); }, ms);
    waiters.set(key, t => { clearTimeout(to); res(t); });
  });
}

/* ---------- sessions: each one fully private ---------- */
const sessions = new Map();      // id -> S { sock, cache, groupCache, retries, starting, connected, removed, ... }
const sessDir = id => path.join(SESSIONS, id);

function unwrap(m) {
  let x = m || {};
  for (let i = 0; i < 4; i++) {
    x = x.ephemeralMessage?.message || x.viewOnceMessage?.message || x.viewOnceMessageV2?.message ||
        x.documentWithCaptionMessage?.message || x;
  }
  return x;
}
function textOf(m) {
  const x = unwrap(m.message);
  return x.conversation || x.extendedTextMessage?.text || x.imageMessage?.caption || x.videoMessage?.caption ||
         x.documentMessage?.caption || x.buttonsResponseMessage?.selectedButtonId ||
         x.listResponseMessage?.singleSelectReply?.selectedRowId || x.templateButtonReplyMessage?.selectedId || '';
}
function ctxInfo(m) {                      // @tags and the replied-to message, for commands like kick / hidetag
  const x = unwrap(m.message);
  const ci = (x.extendedTextMessage || x.imageMessage || x.videoMessage || x.documentMessage || x.audioMessage || x.stickerMessage)?.contextInfo;
  if (!ci) return {};
  const q = ci.quotedMessage ? unwrap(ci.quotedMessage) : null;
  return {
    mentioned: ci.mentionedJid || [], quotedSender: ci.participant || null, quotedId: ci.stanzaId || null,
    quotedText: q ? (q.conversation || q.extendedTextMessage?.text || q.imageMessage?.caption || q.videoMessage?.caption || '') : ''
  };
}
/* ---------- session storage: SQLite (data/sessions.db) when available, otherwise one folder per number ---------- */
const DB_FILE = process.env.NEXA_DB || path.join(path.dirname(SESSIONS), 'data', 'sessions.db');
let db = null, q = null;
try {
  fs.mkdirSync(path.dirname(DB_FILE), { recursive: true });
  const { DatabaseSync } = require('node:sqlite');
  db = new DatabaseSync(DB_FILE);
  db.exec('PRAGMA journal_mode = WAL; PRAGMA synchronous = NORMAL;' +
          'CREATE TABLE IF NOT EXISTS auth (id TEXT NOT NULL, k TEXT NOT NULL, v TEXT NOT NULL, PRIMARY KEY (id, k)) WITHOUT ROWID;' +
          'CREATE TABLE IF NOT EXISTS meta (id TEXT PRIMARY KEY, fork TEXT)');
  q = {
    get: db.prepare('SELECT v FROM auth WHERE id = ? AND k = ?'),
    put: db.prepare('INSERT OR REPLACE INTO auth (id, k, v) VALUES (?, ?, ?)'),
    del: db.prepare('DELETE FROM auth WHERE id = ? AND k = ?'),
    delAll: db.prepare('DELETE FROM auth WHERE id = ?'),
    ids: db.prepare("SELECT DISTINCT id FROM auth WHERE k = 'creds'"),
    setFork: db.prepare('INSERT OR REPLACE INTO meta (id, fork) VALUES (?, ?)'),
    getFork: db.prepare('SELECT fork FROM meta WHERE id = ?'),
    delMeta: db.prepare('DELETE FROM meta WHERE id = ?'),
  };
  log('sys', 'Session storage', ['SQLite database', DB_FILE]);
} catch (e) { db = null; q = null; log('warn', 'Session storage', [`SQLite not available (${e.message})`, 'Sessions are saved as files instead.']); }

// Same format as Baileys' own file storage, but in one SQLite database.
async function sqliteAuthState(F, id) {
  const { BufferJSON, initAuthCreds, proto } = F;
  const read = k => { const r = q.get.get(id, k); return r ? JSON.parse(r.v, BufferJSON.reviver) : null; };
  const creds = read('creds') || initAuthCreds();
  return {
    state: {
      creds,
      keys: {
        get: async (type, ids) => {
          const out = {};
          for (const i of ids) {
            let v = read(`${type}-${i}`);
            if (type === 'app-state-sync-key' && v) v = proto.Message.AppStateSyncKeyData.fromObject(v);
            out[i] = v;
          }
          return out;
        },
        set: async data => {
          db.exec('BEGIN');
          try {
            for (const type in data) for (const i in data[type]) {
              const v = data[type][i], k = `${type}-${i}`;
              if (v) q.put.run(id, k, JSON.stringify(v, BufferJSON.replacer)); else q.del.run(id, k);
            }
            db.exec('COMMIT');
          } catch (e) { db.exec('ROLLBACK'); throw e; }
        }
      }
    },
    saveCreds: async () => { q.put.run(id, 'creds', JSON.stringify(creds, BufferJSON.replacer)); }
  };
}
async function authStateFor(F, id) {
  const legacy = fs.existsSync(path.join(sessDir(id), 'creds.json'));          // older sessions keep working from their folder
  if (db && !legacy && F.BufferJSON && F.initAuthCreds && F.proto) return sqliteAuthState(F, id);
  return F.useMultiFileAuthState(sessDir(id));
}
function rememberFork(id, name) {
  try { if (db) q.setFork.run(id, name); else fs.writeFileSync(path.join(sessDir(id), '.fork'), name); } catch {}
}
function recalledFork(id) {
  try { const r = db && q.getFork.get(id); if (r?.fork) return r.fork; } catch {}
  try { return fs.readFileSync(path.join(sessDir(id), '.fork'), 'utf8').trim(); } catch { return null; }
}
function knownSessions() {
  const ids = new Set();
  try { if (db) for (const r of q.ids.all()) ids.add(r.id); } catch {}
  try { for (const d of fs.readdirSync(SESSIONS, { withFileTypes: true })) if (d.isDirectory()) ids.add(d.name); } catch {}
  return [...ids];
}
function wipe(id) {
  try { if (db) { q.delAll.run(id); q.delMeta.run(id); } } catch {}
  fs.rmSync(sessDir(id), { recursive: true, force: true });
}

/* One pairing = ONE code request. Nothing here ever asks again by itself: if the person does not link in time,
   or WhatsApp refuses, or the connection drops, the session is deleted and the person must ask for a new code. */
const PAIR_TIMEOUT_MS = Number(process.env.NEXA_PAIR_TIMEOUT_MS) || 120000;
function abortPairing(S, reason) {
  if (S.removed) return;
  S.removed = true;
  clearTimeout(S.pairTimer); clearTimeout(S.askTimer);
  try { S.sock?.end?.(undefined); } catch {}
  sessions.delete(S.id); wipe(S.id);
  emit({ type: 'pair_error', number: S.id, message: `${reason}. Request a new code.` });
  emit({ type: 'status', session: S.id, state: 'logged out, removed' });
}

// ULTRA: each session keeps its own group info; one shared fetch per group, never one per reply
async function groupInfo(S, jid) {
  const hit = S.groupCache.get(jid);
  if (hit?.participants) return hit;
  S.metaWait ||= new Map();
  if (!S.metaWait.has(jid)) {
    const job = S.sock.groupMetadata(jid)
      .then(md => { if (S.metaWait.get(jid) === job) S.groupCache.set(jid, md); return md; })   // never cache an outdated answer
      .catch(() => undefined)
      .finally(() => { if (S.metaWait.get(jid) === job) S.metaWait.delete(jid); });
    S.metaWait.set(jid, job);
  }
  return S.metaWait.get(jid);
}

async function startSession(id, pairNumber, forkIdx = 0) {
  let S = sessions.get(id);
  if (!S) {
    S = { id, sock: null, cache: new Map(), groupCache: new Map(), retries: 0, starting: false,
          connected: false, removed: false, forkIdx, pairNumber: pairNumber || null, asked: false,
          retryCache: makeTtlCache() };
    sessions.set(id, S);
  }
  if (S.starting || S.connected || S.removed) return;      // never open two sockets for one number
  S.starting = true;
  S.forkIdx = forkIdx;
  if (pairNumber) S.pairNumber = pairNumber;
  const F = forks[forkIdx];
  if (!F) { S.starting = false; return emit({ type: 'status', session: id, state: 'no working fork' }); }

  try {
    const { state, saveCreds } = await authStateFor(F, id);
    if (!state.creds.registered && !S.pairNumber) {          // leftover of a failed pairing
      sessions.delete(id); wipe(id);
      return emit({ type: 'status', session: id, state: 'logged out, removed' });
    }
    const logger = pino({ level: 'silent' });
    const opts = {
      auth: { creds: state.creds, keys: F.makeCacheableSignalKeyStore ? F.makeCacheableSignalKeyStore(state.keys, logger) : state.keys },
      logger,
      browser: pickBrowser(F),
      printQRInTerminal: false,
      markOnlineOnConnect: false,
      syncFullHistory: false,
      keepAliveIntervalMs: 25000,
      connectTimeoutMs: 60000,
      defaultQueryTimeoutMs: 15000,
      retryRequestDelayMs: 2000,
      maxMsgRetryCount: 5,
      msgRetryCounterCache: S.retryCache,
      cachedGroupMetadata: async jid => groupInfo(S, jid)   // group replies skip a metadata fetch
    };
    const version = await getVersion(F);
    if (version) opts.version = version;

    const sock = F.make(opts);
    S.sock = sock;
    rememberFork(id, F.name);                                  // remember which fork this number uses
    emit({ type: 'status', session: id, state: 'connecting' });

    /* pairing code: requested ONCE, the moment WhatsApp says the socket is ready (first qr event).
       Never repeated and never refreshed in the background. */
    const askCode = async () => {
      if (S.asked || !S.pairNumber || state.creds.registered) return;
      S.asked = true;                                    // set once, never reset
      clearTimeout(S.askTimer);
      try {
        const code = await sock.requestPairingCode(S.pairNumber);
        emit({ type: 'pairing_code', number: S.pairNumber, code });
        S.pairTimer = setTimeout(() => abortPairing(S, 'The code was not entered in time'), PAIR_TIMEOUT_MS);
      } catch (e) {
        abortPairing(S, `WhatsApp refused the pairing request: ${e.message}`);
      }
    };
    if (state.creds.registered && pairNumber) {          // a NEW pairing request for a number that is already linked
      emit({ type: 'pair_error', number: pairNumber, message: 'this number is already linked' });
      S.pairNumber = null;
    } else if (S.pairNumber && !S.asked) S.askTimer = setTimeout(askCode, 10000);   // only if WhatsApp never says "ready"

    sock.ev.on('creds.update', saveCreds);

    sock.ev.on('messages.update', ups => {                // WhatsApp server acknowledgements
      for (const u of ups) {
        const st = u.update?.status;
        if (u.key?.fromMe && (st >= 2 || ['SERVER_ACK', 'DELIVERY_ACK', 'READ'].includes(st))) markAck(`${id}:${u.key.id}`);
      }
    });

    // this session's PRIVATE listener
    sock.ev.on('messages.upsert', ({ messages, type }) => {
      if (type !== 'notify') return;
      for (const m of messages) {
        if (!m?.message || !m.key || m.key.remoteJid === 'status@broadcast') continue;
        const ts = Number(m.messageTimestamp) || 0;
        if (ts && ts < BOT_START - 15) continue;              // old backlog, ignore
        S.cache.set(m.key.id, m);
        if (S.cache.size > 500) S.cache.delete(S.cache.keys().next().value);
        emit({
          type: 'message', session: id, id: m.key.id, jid: m.key.remoteJid,
          sender: m.key.participant || m.key.remoteJid,
          senderAlt: m.key.participantPn || m.key.participantAlt || null,
          isGroup: m.key.remoteJid.endsWith('@g.us'), fromMe: !!m.key.fromMe,
          text: textOf(m), hasImage: !!unwrap(m.message).imageMessage, ts, ...ctxInfo(m)
        });
      }
    });

    /* group info kept warm per session */
    const putGroup = g => g?.id && S.groupCache.set(g.id, { ...(S.groupCache.get(g.id) || {}), ...g });
    sock.ev.on('groups.upsert', gs => gs.forEach(putGroup));
    sock.ev.on('groups.update', us => us.forEach(putGroup));
    sock.ev.on('group-participants.update', async u => {
      S.groupCache.delete(u.id);
      S.metaWait?.delete(u.id);
      emit({ type: 'group_changed', session: id, jid: u.id });
      await groupInfo(S, u.id);
    });

    sock.ev.on('connection.update', ({ connection, lastDisconnect, qr }) => {
      if (qr) askCode();
      if (connection === 'open') {
        S.connected = true; S.starting = false; S.retries = 0; S.pairNumber = null;
        clearTimeout(S.pairTimer); clearTimeout(S.askTimer);
        sock.groupFetchAllParticipating?.().then(all => Object.values(all).forEach(putGroup)).catch(() => {});
        emit({ type: 'status', session: id, state: 'connected', me: { id: sock.user?.id, lid: sock.user?.lid } });
      }
      if (connection === 'close') {
        S.connected = false; S.starting = false;
        if (S.removed) return;
        const code = lastDisconnect?.error?.output?.statusCode;
        const DR = F.DisconnectReason;
        if (code === DR.loggedOut) {                       // a logged-in session is only deleted when WhatsApp logs it out
          S.removed = true; clearTimeout(S.pairTimer); clearTimeout(S.askTimer); sessions.delete(id); wipe(id);
          return emit({ type: 'status', session: id, state: 'logged out, removed' });
        }
        if (S.pairNumber && code !== DR.restartRequired) {   // still pairing and the connection ended: stop, do NOT retry
          return abortPairing(S, `WhatsApp closed the connection (code ${code ?? '?'}) before the number was linked`);
        }
        if (S.pairNumber && code === DR.restartRequired) {   // WhatsApp ACCEPTED the code: give the final reconnect time to finish
          clearTimeout(S.pairTimer);
          S.pairTimer = setTimeout(() => abortPairing(S, 'WhatsApp did not finish linking'), Math.max(PAIR_TIMEOUT_MS, 30000));
        }
        S.retries++;
        const base = Math.min(1000 * 2 ** S.retries, 30000);
        let delay = (code === 403 || S.retries > 20) ? Math.max(600000, base) : base;
        if (code === DR.restartRequired) delay = 1500;     // right after pairing: reconnect once the new login is saved to disk
        if (code === DR.connectionReplaced) delay = Math.max(15000, base);   // two copies fighting
        emit({ type: 'status', session: id, state: `reconnecting (code ${code ?? '?'})` });
        setTimeout(() => startSession(id, null, S.forkIdx), delay);
      }
    });
  } catch (e) {
    // this fork failed for this session -> fall back to the next installed fork
    S.starting = false;
    if (S.pairNumber) return abortPairing(S, `Could not start (${F.name}: ${e.message})`);   // never retry a pairing on another fork
    emit({ type: 'error', message: `${F.name} failed (${e.message}), trying next fork` });
    startSession(id, null, forkIdx + 1);
  }
}

/* ---------- silent tag: resend any content with hidden mentions (nothing is downloaded) ---------- */
function openMessage(message) {
  let x = message || {}, once = false;
  for (let i = 0; i < 5; i++) {
    const v = x.viewOnceMessage || x.viewOnceMessageV2 || x.viewOnceMessageV2Extension;
    if (v) once = true;
    const inner = v?.message || x.ephemeralMessage?.message || x.documentWithCaptionMessage?.message;
    if (!inner) break;
    x = inner;
  }
  const type = Object.keys(x).find(k => x[k] && (k === 'conversation' ||
    (/Message(V\d)?$/.test(k) && k !== 'senderKeyDistributionMessage')));
  return { x, type, once: once || !!x[type]?.viewOnce };
}

function hidetagContent(command, mentions, text) {
  const own = openMessage(command);
  const media = own.type && !['conversation', 'extendedTextMessage'].includes(own.type);
  const quoted = own.x[own.type]?.contextInfo?.quotedMessage;
  const contextInfo = { mentionedJid: mentions };
  let src = own;
  if (!media) {
    if (!quoted) {
      if (!text) throw new Error('nothing to send');
      return { extendedTextMessage: { text, contextInfo } };
    }
    src = openMessage(quoted);
    // someone else's view-once is never re-shared
    if (src.once) throw new Error('a replied view-once message cannot be resent');
  }
  if (!src.type) throw new Error('this message type cannot be resent');
  if (src.type === 'conversation') return { extendedTextMessage: { text: src.x.conversation, contextInfo } };
  const body = { ...src.x[src.type], contextInfo };
  if (media && 'caption' in src.x[src.type]) body.caption = text;       // drop the word "tag" from the caption
  const out = { [src.type]: body };
  if (src.x.messageContextInfo?.messageSecret) out.messageContextInfo = src.x.messageContextInfo;   // polls
  return src.once ? { viewOnceMessageV2: { message: out } } : out;
}

/* ---------- commands from the core ---------- */
async function handle(msg) {
  if (msg.type === 'pair') {
    const cur = sessions.get(msg.number);
    if (cur && (cur.connected || cur.starting)) {
      return emit({ type: 'pair_error', number: msg.number, message: 'this number is already linked or linking' });
    }
    if (!forks.length) return emit({ type: 'pair_error', number: msg.number, message: 'no working Baileys fork installed' });
    let idx = 0;
    if (msg.fork) {                                   // link this number on a specific fork
      idx = forks.findIndex(f => f.name === msg.fork);
      if (idx < 0) return emit({ type: 'pair_error', number: msg.number, message: `fork "${msg.fork}" is not installed` });
    }
    if (cur) cur.removed = false;
    await startSession(msg.number, msg.number, idx);
  }

  if (msg.type === 'unpair') {
    const S = sessions.get(msg.number);
    if (S) {
      S.removed = true; clearTimeout(S.pairTimer); clearTimeout(S.askTimer);
      if (!S.pairNumber) { try { await S.sock?.logout(); } catch {} }      // a number that never linked has nothing to log out of
      try { S.sock?.end?.(undefined); } catch {}
    }
    sessions.delete(msg.number);
    wipe(msg.number);
    emit({ type: 'status', session: msg.number, state: 'logged out, removed' });
  }

  if (msg.type === 'send') {
    const S = sessions.get(msg.session);
    try {
      if (!S?.sock) throw new Error('no such session');
      const opts = S.cache.has(msg.quoted) ? { quoted: S.cache.get(msg.quoted) } : {};
      const t0 = performance.now();
      const sent = await S.sock.sendMessage(msg.jid, msg.content || { text: msg.text }, opts);
      if (msg.req) {
        let ms = null;
        if (msg.ack && sent?.key?.id) { const t1 = await waitAck(`${S.id}:${sent.key.id}`); if (t1 !== null) ms = t1 - t0; }
        emit({ type: 'sent', req: msg.req, ok: true, key: sent?.key, ms });
      }
    } catch (e) {
      if (msg.req) emit({ type: 'sent', req: msg.req, ok: false });
      else throw e;
    }
  }

  if (msg.type === 'edit') {
    try {
      await sessions.get(msg.session).sock.sendMessage(msg.jid, { text: msg.text, edit: msg.key });
      msg.req && emit({ type: 'sent', req: msg.req, ok: true });
    } catch { msg.req && emit({ type: 'sent', req: msg.req, ok: false }); }
  }

  if (msg.type === 'group_meta') {
    const S = sessions.get(msg.session);
    try {
      const md = await groupInfo(S, msg.jid);                  // answered from memory when we already have it
      if (!md) throw new Error('group info is not available');
      emit({ type: 'res', req: msg.req, ok: true, data: {
        id: md.id, subject: md.subject,
        participants: (md.participants || []).map(p => ({ id: p.id, lid: p.lid, phone: p.phoneNumber || p.jid, admin: p.admin || null }))
      } });
    } catch (e) { emit({ type: 'res', req: msg.req, ok: false, error: e.message }); }
  }

  if (msg.type === 'hidetag') {
    const S = sessions.get(msg.session);
    try {
      const m = S?.cache.get(msg.quoted);
      if (!m) throw new Error('message not found');
      await S.sock.relayMessage(msg.jid, hidetagContent(m.message, msg.mentions, msg.text), {});
      emit({ type: 'res', req: msg.req, ok: true });
    } catch (e) { log('warn', 'Tag failed', [e.message]); emit({ type: 'res', req: msg.req, ok: false, error: e.message }); }
  }

  if (msg.type === 'media') {                              // save a received image to a temp file (used for OCR)
    const S = sessions.get(msg.session);
    try {
      const m = S?.cache.get(msg.quoted), F = forks[S?.forkIdx ?? 0];
      if (!m || !F?.downloadMediaMessage) throw new Error('cannot download this media');
      const buf = await F.downloadMediaMessage(m, 'buffer', {}, { logger: pino({ level: 'silent' }), reuploadRequest: S.sock.updateMediaMessage });
      if (buf.length > 15 * 1024 * 1024) throw new Error('file too large');
      const file = path.join(require('os').tmpdir(), `nexa_${Date.now()}_${Math.random().toString(36).slice(2)}.img`);
      fs.writeFileSync(file, buf);
      emit({ type: 'res', req: msg.req, ok: true, data: file });
    } catch (e) { emit({ type: 'res', req: msg.req, ok: false, error: e.message }); }
  }

  if (msg.type === 'react') {
    const S = sessions.get(msg.session);
    try {
      const m = S?.cache.get(msg.quoted);
      if (!m) throw new Error('message not found');
      await S.sock.sendMessage(msg.jid, { react: { text: msg.emoji || '', key: m.key } });
    } catch (e) { log('warn', 'React failed', [e.message]); }
  }

  if (msg.type === 'delete') {
    const S = sessions.get(msg.session);
    try {
      const m = S?.cache.get(msg.id);
      if (!m) throw new Error('message not found');
      await S.sock.sendMessage(msg.jid, { delete: m.key });
    } catch (e) { log('warn', 'Delete failed', [e.message]); }
  }

  if (msg.type === 'action') {                          // only these WhatsApp actions are allowed
    const S = sessions.get(msg.session);
    try {
      if (!ACTIONS.has(msg.method)) throw new Error(`action ${msg.method} is not allowed`);
      const data = await S.sock[msg.method](...(msg.args || []));
      emit({ type: 'res', req: msg.req, ok: true, data });
    } catch (e) { emit({ type: 'res', req: msg.req, ok: false, error: e.message }); }
  }
}
const ACTIONS = new Set(['groupParticipantsUpdate', 'groupUpdateSubject', 'groupUpdateDescription',
                         'groupSettingUpdate', 'groupInviteCode', 'groupLeave']);

(async () => {
  await detect();
  connect();
  for (const id of knownSessions()) {
    const idx = Math.max(0, forks.findIndex(f => f.name === recalledFork(id)));
    startSession(id, null, idx);
  }
})();

