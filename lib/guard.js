// Guard: safe shutdown, one copy only, decrypt fallback, resend support and automatic cleanup.
const fs = require('fs');
const os = require('os');
const path = require('path');

const ROOT = path.join(__dirname, '..');
const DATA = path.join(ROOT, 'data');
const LOGS = ['driver_err.log', 'soundsticker.log', 'antidelete.log', 'send_times.log'];
const MAX_LOG = 2 * 1024 * 1024, KEEP_LOG = 200 * 1024;
const sleepSync = ms => Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms);

/* ---------- one copy only: two copies on the same sessions corrupt them ---------- */
const alive = pid => {
  try { process.kill(pid, 0); } catch { return false; }
  try { return fs.readFileSync(`/proc/${pid}/cmdline`, 'utf8').includes('driver.js'); } catch { return false; }
};
function lock() {
  const file = path.join(DATA, 'driver.lock');
  try { fs.mkdirSync(DATA, { recursive: true }); } catch {}
  let pid = 0;
  try { pid = Number(fs.readFileSync(file, 'utf8')); } catch {}
  const wait = Number(process.env.NEXA_LOCK_WAIT_MS) || 8000;          // an old copy may still be closing safely
  for (let t = 0; pid && pid !== process.pid && alive(pid) && t < wait; t += 200) sleepSync(200);
  if (pid && pid !== process.pid && alive(pid)) {
    console.error(`\nANOTHER COPY OF THE BOT IS ALREADY RUNNING (pid ${pid}). Stop it first: pkill -f "node driver.js"\n`);
    process.exit(1);
  }
  try { fs.writeFileSync(file, String(process.pid)); } catch {}
  process.on('exit', () => { try { if (Number(fs.readFileSync(file, 'utf8')) === process.pid) fs.rmSync(file); } catch {} });
}

/* ---------- automatic cleanup: old logs, leftover temp files, the database journal ---------- */
function housekeeping(sessions, db, log) {
  let freed = 0;
  for (const name of LOGS) {
    const f = path.join(ROOT, name);
    try {
      const size = fs.statSync(f).size;
      if (size > MAX_LOG) {                                           // keep only the newest part
        const fd = fs.openSync(f, 'r'), buf = Buffer.alloc(KEEP_LOG);
        fs.readSync(fd, buf, 0, KEEP_LOG, size - KEEP_LOG); fs.closeSync(fd);
        fs.writeFileSync(f, buf);
        freed += size - KEEP_LOG;
      }
    } catch {}
  }
  try {
    const tmp = os.tmpdir();
    for (const n of fs.readdirSync(tmp)) {
      if (!n.startsWith('nexa_')) continue;
      const f = path.join(tmp, n);
      try { const st = fs.statSync(f); if (st.isFile() && Date.now() - st.mtimeMs > 30 * 60 * 1000) { fs.rmSync(f); freed += st.size; } } catch {}
    }
  } catch {}
  for (const S of sessions.values()) { if (S.caught?.size > 20000) S.caught.clear(); }
  try { db()?.exec('PRAGMA wal_checkpoint(TRUNCATE)'); } catch {}
  if (freed > 1048576) { try { log('info', 'Cleanup', [`${(freed / 1048576).toFixed(1)} MB of old logs and temp files removed`]); } catch {} }
  return freed;
}

/* ---------- once for the whole bot ---------- */
function install({ sessions, db, log }) {
  lock();
  let stopping = false;
  const stop = async sig => {                                          // finish the last key writes before exiting
    if (stopping) return;
    stopping = true;
    setTimeout(() => process.exit(0), 6000).unref();
    try { log('info', 'Shutting down safely', [sig, `${sessions.size} session(s)`]); } catch {}
    for (const S of sessions.values()) {
      S.removed = true;                                                // no reconnect while closing
      clearTimeout(S.pairTimer); clearTimeout(S.askTimer);
      try { S.sock?.end?.(undefined); } catch {}
    }
    await new Promise(r => setTimeout(r, 1500));
    try { db()?.exec('PRAGMA wal_checkpoint(TRUNCATE)'); } catch {}
    process.exit(0);
  };
  for (const sig of ['SIGINT', 'SIGTERM', 'SIGHUP']) process.on(sig, () => stop(sig));
  setTimeout(() => housekeeping(sessions, db, log), 60 * 1000).unref();
  setInterval(() => housekeeping(sessions, db, log), 30 * 60 * 1000).unref();
}

/* ---------- once for every WhatsApp socket ---------- */
function protectDecrypt(sock, log) {
  const repo = sock.signalRepository;
  if (!repo || typeof repo.decryptMessage !== 'function' || repo.__guarded) return;
  const original = repo.decryptMessage.bind(repo);
  let said = 0;
  try {
    repo.decryptMessage = async function (opts) {
      try { return await original(opts); }
      catch (first) {                                                  // known Baileys bug: the session sits under the other identity (LID or phone number)
        let alt = null;
        try {
          const jid = String(opts?.jid || '');
          if (jid.endsWith('@lid')) alt = await repo.lidMapping?.getPNForLID?.(jid);
          else if (jid.endsWith('@s.whatsapp.net')) alt = await repo.lidMapping?.getLIDForPN?.(jid);
        } catch {}
        if (!alt || alt === opts.jid) throw first;
        try {
          const out = await original({ ...opts, jid: alt });
          if (Date.now() - said > 60000) { said = Date.now(); try { log('info', 'Decrypt fallback', ['a message was read using the other identity form']); } catch {} }
          return out;
        } catch { throw first; }                                       // always report the first error
      }
    };
    repo.__guarded = true;
  } catch {}
}

function attach(S, F, sock, log) {
  S.sent ||= new Map();                                                // lets WhatsApp ask us to resend a reply that failed to open
  try {
    const send = sock.sendMessage.bind(sock);
    sock.sendMessage = async (...a) => {
      const r = await send(...a);
      if (r?.key?.id && r.message) {
        S.sent.set(r.key.id, r);
        if (S.sent.size > 800) S.sent.delete(S.sent.keys().next().value);
      }
      return r;
    };
  } catch {}
  protectDecrypt(sock, log);
}

module.exports = { install, attach, housekeeping, protectDecrypt };
