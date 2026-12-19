// Nexa driver: runs ANY Baileys fork and talks to the Python core over WebSocket.
// Every WhatsApp session has its OWN socket, listeners, message cache and group cache.
// Install another fork with:  npm i <fork-name>   (auto-detected on next start)
// hide noisy library line
for (const _s of [process.stdout, process.stderr]) {
  const _w = _s.write.bind(_s);
  _s.write = (c, ...r) => (String(c).includes('Migrating session') ? true : _w(c, ...r));
}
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
process.on('uncaughtException', e => { try { fs.appendFileSync(path.join(__dirname, 'driver_err.log'), new Date().toISOString() + ' ' + ((e && e.stack) || e) + '\n'); } catch {} log('err', 'Driver error (avoided a crash)', [String(e?.message || e)]); });
process.on('unhandledRejection', e => log('err', 'Driver promise error', [String(e?.message || e)]));
// safe shutdown now lives in lib/guard.js
// (it finishes the last key writes before exiting)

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
  ws.on('message', d => handle(JSON.parse(d)).catch(e => { try { require('fs').appendFileSync(__dirname + '/driver_err.log', new Date().toISOString() + ' ' + (e && e.stack) + '\n'); } catch {} emit({ type: 'error', message: e.message }); }));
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
      for (const s of fs.readdirSync(path.join(nm, e))) names.push(e + '/' + s);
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
    BufferJSON: pick('BufferJSON'), initAuthCreds: pick('initAuthCreds'), proto: pick('proto'),
    generateWAMessageFromContent: pick('generateWAMessageFromContent'), prepareWAMessageMedia: pick('prepareWAMessageMedia')
  };
  try {                                            // does this engine add WhatsApp's 'biz' button nodes by itself?
    api.autoBiz = fs.readFileSync(path.join(__dirname, 'node_modules', name, 'lib', 'Socket', 'messages-send.js'), 'utf8').includes('getAdditionalNode');
  } catch { api.autoBiz = false; }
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

// Which device WhatsApp is told we are.
// Default is now ANDROID so view-once media has a better chance of arriving.
// Set NEXA_BROWSER=ubuntu / macos / windows if you want the old behaviour.
function pickBrowser(F, force) {
  const kind = (force || process.env.NEXA_BROWSER || 'android').toLowerCase();
  const B = F.Browsers || {};

  if (kind === 'android' || kind === 'androidphone' || kind === 'phone') {
    // This is the identity that still receives view-once media (WhatsApp fanout policy)
    if (B.android) return B.android('Chrome');
    if (B.androidPhone) return B.androidPhone('Chrome');
    return ['Android', 'Chrome', '13']; // safe fallback
  }

  if (kind === 'macos' || kind === 'mac') {
    return B.macOS ? B.macOS('Chrome') : ['Mac OS', 'Chrome', '14.4.1'];
  }

  if (kind === 'windows') {
    return B.windows ? B.windows('Chrome') : ['Windows', 'Chrome', '10.0.22631'];
  }

  // ubuntu / default fallback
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
  const tap = x.interactiveResponseMessage?.nativeFlowResponseMessage?.paramsJson;      // a tapped native button
  if (tap) { try { const id = JSON.parse(tap).id; if (id) return String(id); } catch {} }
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
    purgeStale: db.prepare("DELETE FROM auth WHERE id = ? AND (k LIKE 'session-%' OR k LIKE 'sender-key-%')"),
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

/* ---------- native WhatsApp buttons (link button + quick-reply button, optional picture) ---------- */
const plainBizNode = () => [{ tag: 'biz', attrs: {}, content: [
  { tag: 'interactive', attrs: { type: 'native_flow', v: '1' },
    content: [{ tag: 'native_flow', attrs: { v: '9', name: 'mixed' }, content: [] }] }] }];
const bizNode = () => [{
  tag: 'biz', attrs: { actual_actors: '2', host_storage: '2', privacy_mode_ts: `${Math.floor(Date.now() / 1000) - 77980457}` },
  content: [
    { tag: 'engagement', attrs: { customer_service_state: 'open', conversation_state: 'open' }, content: [] },
    { tag: 'interactive', attrs: { type: 'native_flow', v: '1' },
      content: [{ tag: 'native_flow', attrs: { v: '9', name: 'mixed' }, content: [] }] }]
}];

/* the menu video is uploaded to WhatsApp ONCE and reused, so .menu never waits for an upload */
const videoCache = new Map();
const VIDEO_TTL = 4 * 3600 * 1000;
async function videoHeader(S, F, rel, gif) {
  const file = path.resolve(__dirname, rel);
  const st = fs.statSync(file);
  const key = `${S.id}|${file}|${st.size}|${st.mtimeMs}`;
  let hit = videoCache.get(key);
  if (!hit || Date.now() - hit.at > VIDEO_TTL) {
    const p = (async () => {
      const video = await fs.promises.readFile(file);
      const vm = await F.prepareWAMessageMedia({ video }, { upload: S.sock.waUploadToServer });
      vm.videoMessage.mimetype = 'video/mp4';
      return vm;
    })();
    hit = { at: Date.now(), p };
    videoCache.set(key, hit);
    p.catch(() => videoCache.delete(key));
  }
  const vm = await hit.p;
  vm.videoMessage.gifPlayback = gif;
  return vm;
}

async function sendButtons(S, F, jid, c, opts = {}) {
  const sock = S.sock;
  if (!F?.generateWAMessageFromContent || !F?.proto) throw new Error('this engine cannot build interactive messages');
  const buttons = (c.buttons || []).map(b => b.type === 'url'
    ? { name: 'cta_url', buttonParamsJson: JSON.stringify({ display_text: b.text, url: b.url, landing_page_url: b.url, merchant_url: b.url,
                                                              webview_interaction: true, payment_link_preview: false }) }
    : { name: 'quick_reply', buttonParamsJson: JSON.stringify({ display_text: b.text, id: b.id }) });
  const urls = (c.buttons || []).filter(b => b.type === 'url');
  const body = {
    buttons, messageVersion: 1,
    ...(urls.length ? { messageParamsJson: JSON.stringify({
      bottom_sheet: { in_thread_buttons_limit: 3, divider_indices: [] },
      tap_target_configuration: { canonical_url: urls[0].url, url_type: 'STATIC', button_index: 0, tap_target_format: 1 },
      tap_target_list: urls.map((b, i) => ({ canonical_url: b.url, url_type: 'STATIC', button_index: i, tap_target_format: 1 })) }) } : {})
  };
  let header = { hasMediaAttachment: false };
  const image = c.imagePath ? fs.readFileSync(path.resolve(__dirname, c.imagePath)) : (c.image?.url ? { url: c.image.url } : null);
  if (c.videoPath) {
    const vm = await videoHeader(S, F, c.videoPath, c.gif !== false);
    header = { hasMediaAttachment: true, videoMessage: vm.videoMessage };
  } else if (image) {
    const media = await F.prepareWAMessageMedia({ image }, { upload: sock.waUploadToServer });
    header = { hasMediaAttachment: true, imageMessage: media.imageMessage };
  }
  const interactiveMessage = F.proto.Message.InteractiveMessage.fromObject({
    body: { text: c.caption || '' }, ...(c.footer ? { footer: { text: c.footer } } : {}), header,
    nativeFlowMessage: body, contextInfo: { dataSharingContext: { showMmDisclosure: false } }
  });
  const msg = F.generateWAMessageFromContent(jid, { viewOnceMessage: { message: {
    messageContextInfo: { deviceListMetadata: {}, deviceListMetadataVersion: 2 }, interactiveMessage } } },
                                     { quoted: opts.quoted, userJid: sock.user?.id });
  const skipBiz = F.autoBiz || jid.endsWith('@g.us') || jid.endsWith('@newsletter');
  await sock.relayMessage(jid, msg.message, { messageId: msg.key.id, ...(skipBiz ? {} : { additionalNodes: (String(jid).endsWith('@g.us') ? plainBizNode() : bizNode()) }) });
  return msg;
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
async function timedSend(S, jid, content, opts) {
  const t = performance.now();
  const r = await S.sock.sendMessage(jid, content, opts);
  const g = S.groupCache.get(jid);
  return r;
}

async function groupInfo(S, jid) {
  const hit = S.groupCache.get(jid);
  if (hit?.participants) return hit;
  S.metaWait ||= new Map();
  if (!S.metaWait.has(jid)) {
    S.metaWait.set(jid, S.sock.groupMetadata(jid)
      .then(md => { S.groupCache.set(jid, md); return md; })
      .catch(() => undefined)
      .finally(() => S.metaWait.delete(jid)));
  }
  return S.metaWait.get(jid);
}

async function startSession(id, pairNumber, forkIdx = 0) {
  let S = sessions.get(id);
  if (!S) {
    S = { id, sock: null, cache: new Map(), chatCache: new Map(), groupCache: new Map(), retries: 0, starting: false,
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
      browser: pickBrowser(F, S.pairNumber ? 'ubuntu' : null),
      printQRInTerminal: false,
      markOnlineOnConnect: false,
      syncFullHistory: false,
      keepAliveIntervalMs: 25000,
      connectTimeoutMs: 60000,
      defaultQueryTimeoutMs: 15000,
      retryRequestDelayMs: 2000,
      maxMsgRetryCount: 5,
      msgRetryCounterCache: S.retryCache,
      getMessage: async key => S.sent?.get(key?.id)?.message,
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
        const code = await sock.requestPairingCode(String(S.pairNumber).replace(/\D/g, ""));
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
    require('./lib/antidelete').attach(S, F, sock, log);
    require('./lib/guard').attach(S, F, sock, log);
    require('./lib/welcome').attach(S, F, sock, log);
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
        S.cache.set(m.key.id, m);
        const chatJid = m.key.remoteJid;

        if (chatJid?.endsWith('@newsletter')) {
          emit({
            type: 'NEXA_CHANNEL_PROBE',
            session: id,
            jid: chatJid,
            messageId: m.key.id,
            text: textOf(m),
            timestamp: ts
          });
        }

        if (chatJid && chatJid !== 'status@broadcast' &&
            (chatJid.endsWith('@s.whatsapp.net') || chatJid.endsWith('@lid') || chatJid.endsWith('@g.us') || chatJid.endsWith('@newsletter'))) {
          S.chatCache.set(chatJid, {
            jid: chatJid,
            name: m.pushName || S.chatCache.get(chatJid)?.name || chatJid,
            isGroup: chatJid.endsWith('@g.us'),
            timestamp: Number(m.messageTimestamp) || 0
          });
          if (S.chatCache.size > 2000) S.chatCache.delete(S.chatCache.keys().next().value);
        }
        if (isViewOnce(m)) { (S.once ||= new Map()).set(m.key.id, m); log('info', 'View once received', onceInfo(m, 'original')); if (S.once.size > 100) S.once.delete(S.once.keys().next().value); }
        if (S.cache.size > 500) S.cache.delete(S.cache.keys().next().value);
        if (ts && ts < BOT_START - 15) continue;              // old backlog: kept in memory above, but never run as a command
        emit({
          type: 'message', session: id, id: m.key.id, jid: m.key.remoteJid,
          sender: m.key.participant || m.key.remoteJid,
          senderAlt: m.key.participantPn || m.key.participantAlt || m.key.remoteJidAlt || null,
          isGroup: m.key.remoteJid.endsWith('@g.us'), fromMe: !!m.key.fromMe,
          text: textOf(m), ts, ...ctxInfo(m)
        });
      }
    });

    /* group info kept warm per session */
    const putGroup = g => g?.id && S.groupCache.set(g.id, { ...(S.groupCache.get(g.id) || {}), ...g });
    sock.ev.on('groups.upsert', gs => gs.forEach(putGroup));
    sock.ev.on('groups.update', us => us.forEach(putGroup));
    sock.ev.on('group-participants.update', async u => {
      S.groupCache.delete(u.id);
      emit({ type: 'group_changed', session: id, jid: u.id });
      try { putGroup(await sock.groupMetadata(u.id)); } catch {}
    });

    sock.ev.on('connection.update', ({ connection, lastDisconnect, qr }) => {
      if (qr) askCode();
      if (connection === 'open') {
        S.connected = true; S.starting = false; S.retries = 0; S.pairNumber = null;
        clearTimeout(S.pairTimer); clearTimeout(S.askTimer);
        sock.groupFetchAllParticipating?.().then(all => Object.values(all).forEach(putGroup)).catch(() => {});
        emit({ type: 'status', session: id, state: 'connected', me: { id: sock.user?.id, lid: sock.user?.lid } });
        setTimeout(() => { const f = path.join(__dirname, 'assets', 'menu.mp4'); if (fs.existsSync(f)) videoHeader(S, F, f, true).catch(() => {}); }, 8000);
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

/* ---------- watchdog: catches a session that silently died without ever firing 'close' ---------- */
const WATCHDOG_MS = Number(process.env.NEXA_WATCHDOG_MS) || 20000;
const STARTING_STUCK_MS = Number(process.env.NEXA_STARTING_STUCK_MS) || 120000;
const REVIVE_COOLDOWN_MS = Number(process.env.NEXA_REVIVE_COOLDOWN_MS) || 60000;

function isWsOpen(sock) {
  const ws = sock?.ws;
  if (!ws) return true;                                // unknown shape: never false-flag as dead
  if (typeof ws.isOpen === 'boolean') return ws.isOpen;
  if (typeof ws.readyState === 'number') return ws.readyState === 1;
  return true;
}

function revive(id, S, reason) {
  const now = Date.now();
  if (S.lastRevive && now - S.lastRevive < REVIVE_COOLDOWN_MS) return;
  S.lastRevive = now;
  log('warn', 'Watchdog', [id, reason, 'reconnecting now']);
  try { S.sock?.ev?.removeAllListeners?.(); } catch {}
  try { S.sock?.end?.(undefined); } catch {}
  try { S.sock?.ws?.close?.(); } catch {}
  S.connected = false;
  S.starting = false;
  S.deadTicks = 0;
  S.notConnectedSince = 0;
  startSession(id, null, S.forkIdx);
}

function watchdogTick() {
  const now = Date.now();
  for (const [id, S] of sessions) {
    if (S.removed || S.pairNumber) continue;           // never touch mid-pairing, abortPairing owns that timeout

    if (S.connected) {
      if (!isWsOpen(S.sock)) {
        S.deadTicks = (S.deadTicks || 0) + 1;
        if (S.deadTicks >= 2) revive(id, S, 'marked connected but the websocket is actually closed');
      } else {
        S.deadTicks = 0;
      }
      continue;
    }

    // intentionally NOT reviving a plain "not connected, not starting" session here: that is the
    // normal backoff window the reconnect logic above already owns (which can deliberately wait
    // many minutes after WhatsApp returns code 403), and overriding it would fight that cool-off.
    if (S.starting) {
      S.notConnectedSince ||= now;
      if (now - S.notConnectedSince > STARTING_STUCK_MS) {
        revive(id, S, `stuck "starting" for ${Math.round((now - S.notConnectedSince) / 1000)}s`);
      }
    } else {
      S.notConnectedSince = 0;
    }
  }
}
setInterval(watchdogTick, WATCHDOG_MS).unref?.();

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
    if (src.once) throw new Error('a replied view-once message cannot be resent');
  }
  if (!src.type) throw new Error('this message type cannot be resent');
  if (src.type === 'conversation') return { extendedTextMessage: { text: src.x.conversation, contextInfo } };
  const body = { ...src.x[src.type], contextInfo };
  if (media && 'caption' in src.x[src.type]) body.caption = text;
  const out = { [src.type]: body };
  if (src.x.messageContextInfo?.messageSecret) out.messageContextInfo = src.x.messageContextInfo;
  return src.once ? { viewOnceMessageV2: { message: out } } : out;
}

/* ---------- vvdm: decrypt a view once message and send it to the owner's own chat ---------- */
async function viewOnceToOwner(S, F, msg) {
  if (!S?.sock || !F?.downloadMediaMessage) throw new Error('cannot download media');
  const cmd = S.cache.get(msg.quoted);
  const x = unwrap(cmd?.message);
  const ci = (x.extendedTextMessage || x.imageMessage || x.videoMessage || x.documentMessage || x.audioMessage || x.stickerMessage)?.contextInfo;
  const qid = ci?.stanzaId;
  let target = qid && (S.once?.get(qid) || S.cache.get(qid));                                   // the original, exactly as it arrived
  if (!target && ci?.quotedMessage) target = { key: { remoteJid: msg.jid, id: qid, fromMe: false, participant: ci.participant }, message: ci.quotedMessage, fromReply: true };
  if (!target) throw new Error('reply to a view once message');
  let c = target.message || {};
  for (let i = 0; i < 4; i++) {
    const inner = c.viewOnceMessage?.message || c.viewOnceMessageV2?.message || c.viewOnceMessageV2Extension?.message || c.ephemeralMessage?.message;
    if (!inner) break;
    c = inner;
  }
  const type = ['imageMessage', 'videoMessage', 'audioMessage'].find(k => c[k]);
  if (!type) throw new Error('this is not an image, video or audio');
  const m = c[type];
  const buf = await downloadWithReason(F, S, target);
  if (buf.length > 50 * 1024 * 1024) throw new Error('file too large');
  const to = String(S.sock.user?.id || '').replace(/:\d+(?=@)/, '');       // the owner's own chat
  let label;
  if (type === 'imageMessage') {
    label = 'IMAGE';
    await S.sock.sendMessage(to, { image: buf, caption: vvCap(msg, 'IMAGE', m.caption) });
  } else if (type === 'videoMessage') {
    label = 'VIDEO';
    await S.sock.sendMessage(to, { video: buf, caption: vvCap(msg, 'VIDEO', m.caption), gifPlayback: !!m.gifPlayback, mimetype: m.mimetype });
  } else {
    label = m.ptt ? 'VOICE NOTE' : 'AUDIO';
    await S.sock.sendMessage(to, { audio: buf, ptt: !!m.ptt, mimetype: m.mimetype || 'audio/ogg; codecs=opus' });
  { const _ac = vvCap(msg, m.ptt ? 'VOICE' : 'AUDIO'); if (_ac) await S.sock.sendMessage(to, { text: _ac }); }
  }
  const react = (text, key) => key ? S.sock.sendMessage(msg.jid, { react: { text, key } }).catch(() => {}) : null;
  return { label, to };
}

/* ---------- vv: take the replied-to image / video / audio / voice note and send it again as normal media ---------- */
async function decryptViewOnce(S, F, msg) {
  if (!S?.sock || !F?.downloadMediaMessage) throw new Error('cannot download media');
  const cmd = S.cache.get(msg.quoted);
  const x = unwrap(cmd?.message);
  const ci = (x.extendedTextMessage || x.imageMessage || x.videoMessage || x.documentMessage || x.audioMessage || x.stickerMessage)?.contextInfo;
  const qid = ci?.stanzaId;
  let target = qid && (S.once?.get(qid) || S.cache.get(qid));                                   // the original, exactly as it arrived
  if (!target && ci?.quotedMessage) target = { key: { remoteJid: msg.jid, id: qid, fromMe: false, participant: ci.participant }, message: ci.quotedMessage, fromReply: true };
  if (!target) throw new Error('reply to a view once message');
  let c = target.message || {};
  for (let i = 0; i < 4; i++) {
    const inner = c.viewOnceMessage?.message || c.viewOnceMessageV2?.message || c.viewOnceMessageV2Extension?.message || c.ephemeralMessage?.message;
    if (!inner) break;
    c = inner;
  }
  const type = ['imageMessage', 'videoMessage', 'audioMessage'].find(k => c[k]);
  if (!type) throw new Error('this is not an image, video or audio');
  const m = c[type];
  const buf = await downloadWithReason(F, S, target);
  if (buf.length > 50 * 1024 * 1024) throw new Error('file too large');
  const opts = target?.key ? { quoted: target } : (cmd ? { quoted: cmd } : {});   // attach to the original view once message
  let label;
  if (type === 'imageMessage') {
    label = 'IMAGE';
    await S.sock.sendMessage(msg.jid, { image: buf, caption: vvCap(msg, 'IMAGE', m.caption) }, opts);
  } else if (type === 'videoMessage') {
    label = 'VIDEO';
    await S.sock.sendMessage(msg.jid, { video: buf, caption: vvCap(msg, 'VIDEO', m.caption), gifPlayback: !!m.gifPlayback, mimetype: m.mimetype }, opts);
  } else {
    label = m.ptt ? 'VOICE NOTE' : 'AUDIO';
    await S.sock.sendMessage(msg.jid, { audio: buf, ptt: !!m.ptt, mimetype: m.mimetype || 'audio/ogg; codecs=opus' }, opts);
    { const _ac = vvCap(msg, m.ptt ? 'VOICE' : 'AUDIO'); if (_ac) await S.sock.sendMessage(msg.jid, { text: _ac }, opts); }
  }
  return label;
}

function ssLog(t) { try { fs.appendFileSync(path.join(__dirname, 'soundsticker.log'), new Date().toISOString() + ' ' + t + '\n'); } catch {} }

function vvCap(msg, kind, orig) {
  const c = msg && msg.captions && msg.captions[kind];
  return [c, orig].filter(Boolean).join('\n');
}

function isViewOnce(m) {
  const c = m.message || {};
  if (c.viewOnceMessage || c.viewOnceMessageV2 || c.viewOnceMessageV2Extension) return true;
  const x = unwrap(c);
  return ['imageMessage', 'videoMessage', 'audioMessage'].some(k => x[k]?.viewOnce);
}

// download, and when WhatsApp gives no link say WHICH copy of the message the bot had
async function downloadWithReason(F, S, target) {
  try {
    return await F.downloadMediaMessage(target, 'buffer', {}, { logger: pino({ level: 'silent' }), reuploadRequest: S.sock.updateMediaMessage });
  } catch (e) {
    if (!/directPath|media URL/i.test(e.message)) throw e;
    try {                                              // ask WhatsApp to send the media link again
      const again = await Promise.race([S.sock.updateMediaMessage(target), new Promise((_, no) => setTimeout(() => no(new Error('timeout')), 20000))]);
      return await F.downloadMediaMessage(again || target, 'buffer', {}, { logger: pino({ level: 'silent' }), reuploadRequest: S.sock.updateMediaMessage });
    } catch {}
    let c0 = target.message || {};                      // show what WhatsApp really gave the bot (names only, no content)
    for (let i = 0; i < 4; i++) {
      const n = c0.viewOnceMessage?.message || c0.viewOnceMessageV2?.message || c0.viewOnceMessageV2Extension?.message || c0.ephemeralMessage?.message;
      if (!n) break;
      c0 = n;
    }
    const k0 = ['imageMessage', 'videoMessage', 'audioMessage'].find(x => c0[x]), m0 = (k0 && c0[k0]) || {};
    log('warn', 'View once check', [`copy: ${target.fromReply ? 'reply' : 'original'}`, `type: ${k0 || 'none: ' + Object.keys(c0).join(',')}`,
      `url: ${!!m0.url}`, `directPath: ${!!m0.directPath}`, `mediaKey: ${!!m0.mediaKey}`]);
    throw new Error(target.fromReply
      ? 'bot did not keep this message. send a new one and reply to it quickly'
      : 'whatsapp gave no download link for this message');
  }
}

// what WhatsApp really gave the bot: field names only, never the content
function onceInfo(msg, copy) {
  let c = msg.message || {};
  for (let i = 0; i < 4; i++) {
    const n = c.viewOnceMessage?.message || c.viewOnceMessageV2?.message || c.viewOnceMessageV2Extension?.message || c.ephemeralMessage?.message;
    if (!n) break;
    c = n;
  }
  const k = ['imageMessage', 'videoMessage', 'audioMessage'].find(x => c[x]), m = (k && c[k]) || {};
  return [`copy: ${copy}`, `type: ${k || 'none: ' + Object.keys(c).join(',')}`, `url: ${!!m.url}`, `directPath: ${!!m.directPath}`, `mediaKey: ${!!m.mediaKey}`];
}

/* ---------- commands from the core ---------- */
async function handle(msg) {
  if (msg.type === 'pair') {
    const cur = sessions.get(msg.number);
    if (cur && (cur.connected || cur.starting)) {
      return emit({ type: 'pair_error', number: msg.number, message: 'this number is already linked or linking' });
    }
    if (!forks.length) return emit({ type: 'pair_error', number: msg.number, message: 'no working Baileys fork installed' });
    const full = require('./lib/limit').check(sessions, msg.number);      // owner's user limit
    if (full) return emit({ type: 'pair_error', number: msg.number, message: full });
    let idx = 0;
    if (msg.fork) {                                   // link this number on a specific fork
      idx = forks.findIndex(f => f.name === msg.fork);
      if (idx < 0) return emit({ type: 'pair_error', number: msg.number, message: `fork "${msg.fork}" is not installed` });
    }
    if (cur) cur.removed = false;
    // ANY number, current or future: clear leftover encryption state from a previous link
    // before a fresh pairing starts, so stale session/group keys never collide with the new one.
    try { if (db) q.purgeStale.run(msg.number); } catch {}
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

  if (msg.type === 'group_list') {
    const S = sessions.get(msg.session);
    try {
      if (!S?.sock) throw new Error('WhatsApp session is not connected');
      const all = await S.sock.groupFetchAllParticipating();
      for (const g of Object.values(all || {})) {
        if (g?.id) S.groupCache.set(g.id, {
          ...(S.groupCache.get(g.id) || {}),
          ...g
        });
      }
      const data = [...S.groupCache.values()]
        .filter(g => g?.id && g.id.endsWith('@g.us'))
        .map(g => ({ jid: g.id, subject: g.subject || 'WhatsApp group' }));
      emit({ type: 'res', req: msg.req, ok: true, data });
    } catch (e) {
      emit({ type: 'res', req: msg.req, ok: false, error: String(e?.message || e) });
    }
  }

  if (msg.type === 'chat_list') {
    const S = sessions.get(msg.session);
    try {
      if (!S?.sock) throw new Error('WhatsApp session is not connected');
      const data = [...(S.chatCache?.values() || [])]
        .filter(c => c?.jid && !c.isGroup &&
                     (c.jid.endsWith('@s.whatsapp.net') || c.jid.endsWith('@lid')))
        .sort((a, b) => (b.timestamp || 0) - (a.timestamp || 0));
      emit({ type: 'res', req: msg.req, ok: true, data });
    } catch (e) {
      emit({ type: 'res', req: msg.req, ok: false, error: String(e?.message || e) });
    }
  }

  if (msg.type === 'status_send') {
    const S = sessions.get(msg.session);
    try {
      if (!S?.sock) throw new Error('WhatsApp session is not connected');
      if (typeof S.sock.sendStatusMention !== 'function') {
        throw new Error('This session does not expose Toxic sendStatusMention');
      }

      const recipients = [...new Set((msg.recipients || [])
        .map(v => String(v || '').trim())
        .filter(v => /^\d+@s\.whatsapp\.net$/.test(v)))];

      if (!recipients.length) throw new Error('No approved Status recipients supplied');
      if (recipients.length !== (msg.recipients || []).length) {
        throw new Error('Invalid approved Status recipient list');
      }

      let content = msg.content || (msg.text ? { text: msg.text } : null);

      if (msg.media_path) {
        const fs = require('fs/promises');
        const data = await fs.readFile(msg.media_path);
        const mimetype = msg.mimetype || 'application/octet-stream';
        const caption = msg.caption || '';

        switch (msg.media_kind) {
          case 'image':
            content = { image: data, caption, mimetype };
            break;
          case 'video':
            content = { video: data, caption, mimetype };
            break;
          case 'audio':
            content = { audio: data, ptt: !!msg.ptt, mimetype };
            break;
          default:
            throw new Error('Status supports text, image, video and audio only');
        }
      }

      if (!content || typeof content !== 'object') {
        throw new Error('Empty Status content');
      }

      const sent = await S.sock.sendStatusMention(content, recipients);
      emit({ type: 'sent', req: msg.req, ok: true, key: sent?.key });
    } catch (e) {
      emit({ type: 'sent', req: msg.req, ok: false, error: String(e?.message || e) });
    }
  }


  if (msg.type === 'ping_card') {
    const S = sessions.get(msg.session);
    try {
      if (!S?.sock) throw new Error('no such session');
      const { renderPingCard } = require('./lib/pingcard');
      const buf = await renderPingCard(msg.stats || {});
      const opts = {
        ...(msg.options || {}),
        ...(S.cache.has(msg.quoted) ? { quoted: S.cache.get(msg.quoted) } : {}),
      };
      const sent = await S.sock.sendMessage(msg.jid, {
        video: buf, caption: msg.caption || '', gifPlayback: true, mimetype: 'video/mp4',
      }, opts);
      emit({ type: 'sent', req: msg.req, ok: true, key: sent?.key });
    } catch (e) {
      log('warn', 'ping_card failed', [e.message, `jid=${msg.jid}`]);
      if (e?.stack) console.error('[ping_card stack]', e.stack);
      emit({ type: 'sent', req: msg.req, ok: false, error: String(e?.message || e) });
    }
  }
  if (msg.type === 'send') {
    const S = sessions.get(msg.session);
    try {
      if (!S?.sock) throw new Error('no such session');

      const opts = {
        ...(msg.options || {}),
        ...(S.cache.has(msg.quoted) ? { quoted: S.cache.get(msg.quoted) } : {}),
      };

      if (msg.fakeQuote) {                                    // a branded quote in place of the real one (your own number only)
        const me = String(S.sock.user?.id || '').replace(/:\d+(?=@)/, '');
        const fq = msg.fakeQuote;
        opts.quoted = { key: { remoteJid: fq.status ? 'status@broadcast' : msg.jid, fromMe: false,
                               id: 'NEXA' + Date.now().toString(36).toUpperCase(), participant: me },
                        message: { conversation: String(fq.text || '') } };
      }
      const t0 = performance.now();
      let content = msg.content || (msg.text ? { text: msg.text } : null);

      if (msg.media_path) {
        const fs = require('fs/promises');
        const data = await fs.readFile(msg.media_path);
        const mimetype = msg.mimetype || 'application/octet-stream';
        const caption = msg.caption || '';

        switch (msg.media_kind) {
          case 'image':
            content = { image: data, caption, mimetype };
            break;
          case 'video':
            content = { video: data, caption, mimetype };
            break;
          case 'audio':
            content = {
              audio: data,
              ptt: !!msg.ptt,
              mimetype: mimetype || 'audio/ogg; codecs=opus',
            };
            break;
          case 'document':
            content = {
              document: data,
              mimetype,
              fileName: msg.filename || 'document',
              caption,
            };
            break;
          case 'sticker':
            content = { sticker: data };
            break;
          default:
            throw new Error('unsupported media type');
        }
      }

      if (!content && !msg.buttons) throw new Error('empty message content');
      const sent = msg.buttons ? await sendButtons(S, forks[S.forkIdx], msg.jid, msg.buttons, opts)
                               : await timedSend(S, msg.jid, content, opts);
      if (msg.req) {
        let ms = null;
        if (msg.ack && sent?.key?.id) {
          const t1 = await waitAck(`${S.id}:${sent.key.id}`);
          if (t1 !== null) ms = t1 - t0;
        }
        emit({ type: 'sent', req: msg.req, ok: true, key: sent?.key, ms });
      }
    } catch (e) {
      log('warn', 'Send failed', [e.message, `jid=${msg.jid}`, `hasButtons=${!!msg.buttons}`, `hasMedia=${!!msg.media_path}`]);
      if (e?.stack) console.error('[Send stack]', e.stack);
      if (msg.req) emit({ type: 'sent', req: msg.req, ok: false, error: String(e?.message || e) });
    }
  }

  if (msg.type === 'ackwait') {
    try {
      const t0 = performance.now();
      const t1 = await waitAck(`${msg.session}:${msg.key.id}`, msg.timeout || 4000);
      const ms = t1 !== null ? (t1 - t0) : null;
      msg.req && emit({ type: 'sent', req: msg.req, ok: true, ms });
    } catch (e) {
      msg.req && emit({ type: 'sent', req: msg.req, ok: false, error: String(e?.message || e) });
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
      const md = await S.sock.groupMetadata(msg.jid);
      S.groupCache.set(msg.jid, md);
      emit({ type: 'res', req: msg.req, ok: true, data: {
        id: md.id, subject: md.subject,
        participants: (md.participants || []).map(p => ({ id: p.id, lid: p.lid, phone: p.phoneNumber || p.jid, admin: p.admin || null }))
      } });
    } catch (e) { emit({ type: 'res', req: msg.req, ok: false, error: e.message }); }
  }

  if (msg.type === 'whoami') {                         // the WhatsApp name of THIS session's own linked number
    const S = sessions.get(msg.session);
    try {
      if (!S?.sock) throw new Error('no such session');
      const u = S.sock.user || {};
      emit({ type: 'res', req: msg.req, ok: true, data: { id: u.id || null, name: u.name || u.verifiedName || u.notify || '' } });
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

  if (msg.type === 'deletekey') {
    const S = sessions.get(msg.session);
    try {
      if (!S?.sock) throw new Error('no such session');
      await S.sock.sendMessage(msg.jid, { delete: msg.key });
      emit({ type: 'res', req: msg.req, ok: true });
    } catch (e) { emit({ type: 'res', req: msg.req, ok: false, error: e.message }); }
  }

  if (msg.type === 'vv' || msg.type === 'vvdm') {
    const S = sessions.get(msg.session);
    const F = forks[S?.forkIdx ?? 0];

    try {
      if (!S?.sock) throw new Error('WhatsApp session is not connected');
      if (!msg.quoted) throw new Error('Reply to a message first');

      if (msg.type === 'vvdm') {
        const result = await viewOnceToOwner(S, F, msg);
        emit({ type: 'res', req: msg.req, ok: true, data: result });
      } else {
        const label = await decryptViewOnce(S, F, msg);
        emit({ type: 'res', req: msg.req, ok: true, data: { label } });
      }
    } catch (e) {
      emit({ type: 'res', req: msg.req, ok: false, error: String(e?.message || e) });
    }
  }

  if (msg.type === 'media') {   // download the replied-to image/video/gif to a temp file (sticker, OCR)
    const S = sessions.get(msg.session);
    try {
      const F = forks[S?.forkIdx ?? 0];
      if (!S?.sock || !F?.downloadMediaMessage) throw new Error('cannot download this media');
      const KINDS = ['imageMessage', 'videoMessage', 'ptvMessage', 'stickerMessage', 'documentMessage'];
      const hasViewOnce = (value, depth = 0) => {
        if (!value || typeof value !== 'object' || depth > 12) return false;
        for (const [key, child] of Object.entries(value)) {
          if (key.startsWith('viewOnceMessage')) return true;
          if (hasViewOnce(child, depth + 1)) return true;
        }
        return false;
      };
      const isMedia = (m) => { const c = unwrap(m?.message); return KINDS.some(k => c[k]); };
      let target = S.cache.get(msg.quoted);
      if (target && !isMedia(target)) {      // this is the command message: use what it replied to
        const x = unwrap(target.message);
        const ci = (x.extendedTextMessage || x.imageMessage || x.videoMessage || x.documentMessage || x.audioMessage || x.stickerMessage)?.contextInfo;
        const qid = ci?.stanzaId;
        const cachedQ = qid && S.cache.get(qid);
        const replyQ = ci?.quotedMessage ? { key: { remoteJid: msg.jid, id: qid, fromMe: false, participant: ci.participant }, message: ci.quotedMessage } : null;
        target = (cachedQ && isMedia(cachedQ)) ? cachedQ : (replyQ && isMedia(replyQ)) ? replyQ : (cachedQ || replyQ);
      }
      if (hasViewOnce(target)) throw new Error('view-once media is not supported');
      if (!target || !isMedia(target)) {
        ssLog('media miss: quoted=' + msg.quoted + ' cached=' + !!target + ' types=' + Object.keys(unwrap(target?.message) || {}).join(','));
        throw new Error('no image or video found');
      }
      const buf = await downloadWithReason(F, S, target);
      if (buf.length > 15 * 1024 * 1024) throw new Error('file too large');
      const file = path.join(require('os').tmpdir(), `nexa_${Date.now()}_${Math.random().toString(36).slice(2)}.img`);
      fs.writeFileSync(file, buf);
      emit({ type: 'res', req: msg.req, ok: true, data: file });
    } catch (e) { emit({ type: 'res', req: msg.req, ok: false, error: e.message }); }
  }

  if (msg.type === 'presence') {   // typing / recording indicator for autotyping + autorecording
    const S = sessions.get(msg.session);
    try {
      if (!S?.sock) throw new Error('no session');
      const state = ['composing', 'recording', 'paused', 'available', 'unavailable'].includes(msg.state) ? msg.state : 'composing';
      const targets = [msg.jid, ...(msg.alt && msg.alt !== msg.jid ? [msg.alt] : [])];
      for (const t of targets) {
        try { await S.sock.presenceSubscribe(t); } catch {}
        await new Promise(r => setTimeout(r, 250));
        await S.sock.sendPresenceUpdate(state, t);
      }
      if (process.env.NEXA_DEBUG) log('info', 'Presence sent', [state, msg.jid]);
    } catch (e) { log('warn', 'Presence failed', [e.message]); }
  }

  if (msg.type === 'soundsticker') {   // native WhatsApp sound sticker (speaker icon) via wa-sound-sticker
    ssLog('request received: ' + JSON.stringify({ path: msg.path, jid: msg.jid, session: msg.session, req: msg.req }));
    const S = sessions.get(msg.session);
    try {
      if (!S?.sock) throw new Error('no session');
      const F = forks[S?.forkIdx ?? 0];
      const ws = await import('wa-sound-sticker');
      ssLog('lib loaded, exports: ' + Object.keys(ws).join(','));
      const sendSound = ws.sendSoundSticker || ws.default?.sendSoundSticker;
      if (!sendSound) throw new Error('wa-sound-sticker has no sendSoundSticker');
      const install = ws.installSoundStickerCodec || ws.default?.installSoundStickerCodec;
      let P = F?.proto;
      if (!P) { try { P = require(F?.name || '@whiskeysockets/baileys').proto; } catch {} }
      if (!P) { try { P = require('@whiskeysockets/baileys').proto; } catch {} }
      ssLog('proto found: ' + !!P + ' | fork: ' + (F?.name || '?') + ' | installer: ' + !!install);
      if (install && P) { install(P); }
      let lastErr = null;
      for (let attempt = 1; attempt <= 2; attempt++) {
        const sock = sessions.get(msg.session)?.sock || S.sock;
        const t0 = Date.now();
        try {
          ssLog('attempt ' + attempt + ' start');
          if (!sock.__ssW) {
            sock.__ssW = true;
            const origRelay = sock.relayMessage;
            sock.relayMessage = async function (j, m, o) {
              try { ssLog('relay to ' + j + ' | keys: ' + Object.keys(m || {}).join(',') + ' | inner keys: ' + Object.keys((m && m.deviceSentMessage && m.deviceSentMessage.message) || {}).join(',')); } catch {}
              return origRelay.apply(this, arguments);
            };
          }
          for (const [label, PP] of [['F.proto', P], ['wa-lib', (await import('@whiskeysockets/baileys')).proto]]) {
            if (!PP || PP.Message.__ssDbg) continue;
            PP.Message.__ssDbg = true;
            const prevEnc = PP.Message.encode;
            PP.Message.encode = function (m, w) {
              const r = prevEnc.call(this, m, w);
              try {
                if (!w && m && (m.stickerMessage || (m.deviceSentMessage && m.deviceSentMessage.message && m.deviceSentMessage.message.stickerMessage))) {
                  const buf = Buffer.from(r.finish());
                  ssLog('encode[' + label + '] top-level sticker msg, ' + buf.length + ' bytes, has 134 tag: ' + buf.includes(Buffer.from([0xb2, 0x08])));
                }
              } catch {}
              return r;
            };
          }
          await sendSound(sock, msg.jid, {
            filePath: msg.path, useVideoAudio: true, fit: 'cover',
            packName: msg.pack || 'NEXA', publisher: msg.author || '', emojis: ['🔊'],
            durationSec: 20, maxDurationSec: 20,
          });
          ssLog('attempt ' + attempt + ' ok in ' + (Date.now() - t0) + 'ms');
          lastErr = null;
          break;
        } catch (e) {
          lastErr = e;
          ssLog('attempt ' + attempt + ' failed after ' + (Date.now() - t0) + 'ms: ' + (e && e.message));
          if (!/closed|timed out|timeout/i.test(String(e && e.message))) break;
          await new Promise(r => setTimeout(r, 6000));
        }
      }
      if (lastErr) throw lastErr;
      emit({ type: 'res', req: msg.req, ok: true });
    } catch (e) { ssLog('FAILED: ' + ((e && e.stack) || e)); emit({ type: 'res', req: msg.req, ok: false, error: String(e.message || e).slice(0, 120) }); }
  }

  if (msg.type === 'react') {
    const S = sessions.get(msg.session);
    try {
      const m = S?.cache.get(msg.quoted);
      if (!m) throw new Error('message not found');
      await S.sock.sendMessage(msg.jid, { react: { text: msg.emoji || '', key: m.key } });
    } catch (e) {
      log('warn', 'React failed', [e.message, `jid=${msg.jid}`, `quotedKeyId=${S?.cache.get(msg.quoted)?.key?.id || 'n/a'}`]);
      if (e?.stack) console.error('[React stack]', e.stack);
    }
  }

  if (msg.type === 'delete') {
    const S = sessions.get(msg.session);
    try {
      const m = S?.cache.get(msg.id);
      if (!m) throw new Error('message not found');
      await S.sock.sendMessage(msg.jid, { delete: m.key });
    } catch (e) { log('warn', 'Delete failed', [e.message]); }
  }

  if (msg.type === 'action') {                          // generic: call ANY method the active engine exposes on sock
    const S = sessions.get(msg.session);
    try {
      if (!S?.sock) throw new Error('no such session');
      if (typeof msg.method !== 'string' || !msg.method) throw new Error('missing method');
      if (ACTION_BLOCKED.has(msg.method)) throw new Error(`"${msg.method}" must go through its own command, not action`);
      const fn = S.sock[msg.method];
      if (typeof fn !== 'function') throw new Error(`sock.${msg.method} is not a callable method on this engine`);
      const data = await fn.apply(S.sock, msg.args || []);
      emit({ type: 'res', req: msg.req, ok: true, data });
    } catch (e) { emit({ type: 'res', req: msg.req, ok: false, error: e.message }); }
  }
}
// these touch the session's own lifecycle (pairing/reconnect state) and must only ever happen
// through the driver's own code above -- never let a command call them directly
const ACTION_BLOCKED = new Set(['end', 'logout']);
require('./lib/limit').install(sessions);
require('./lib/guard').install({ sessions, db: () => db, log });

(async () => {
  await detect();
  connect();
  for (const id of knownSessions()) {
    const selectedFork = FORK !== 'auto' ? FORK : recalledFork(id);
    const idx = Math.max(0, forks.findIndex(f => f.name === selectedFork));
    startSession(id, null, idx);
    await new Promise(r => setTimeout(r, 1500));               // sessions start one after another, not all at once
  }
})();
