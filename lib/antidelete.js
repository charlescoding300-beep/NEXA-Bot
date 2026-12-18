// Anti-delete: "antidelete on/off". Deleted messages go to the linked user's own chat.
const fs = require('fs');
const path = require('path');
const pino = require('pino');

const TZ = process.env.NEXA_TZ || undefined;
const SESSIONS = process.env.NEXA_SESSIONS || path.join(__dirname, '..', 'sessions');
const NA = 'NOT AVAILABLE';
const MAX = 5000;
const CMD = /^[^a-z0-9]{0,2}\s*anti[\s-]?delete(?:\s+(on|off))?$/i;
const note = t => { try { fs.appendFileSync(path.join(__dirname, '..', 'antidelete.log'), new Date().toISOString() + ' ' + t + '\n'); } catch {} };

const KINDS = {
  conversation: 'MESSAGE', extendedTextMessage: 'MESSAGE', imageMessage: 'PHOTO', videoMessage: 'VIDEO',
  ptvMessage: 'VIDEO NOTE', audioMessage: 'AUDIO', documentMessage: 'DOCUMENT', stickerMessage: 'STICKER',
  contactMessage: 'CONTACT', contactsArrayMessage: 'CONTACT LIST', locationMessage: 'LOCATION',
  liveLocationMessage: 'LIVE LOCATION', pollCreationMessage: 'POLL', pollCreationMessageV2: 'POLL',
  pollCreationMessageV3: 'POLL', eventMessage: 'EVENT'
};
const SKIP = ['protocolMessage', 'reactionMessage', 'encReactionMessage', 'pollUpdateMessage',
  'senderKeyDistributionMessage', 'messageContextInfo', 'keepInChatMessage', 'pinInChatMessage', 'albumMessage'];
const MEDIA = ['imageMessage', 'videoMessage', 'ptvMessage', 'audioMessage', 'documentMessage', 'stickerMessage'];

const clean = j => (j ? String(j).replace(/:\d+(?=@)/, '') : null);
const num = v => (v && typeof v.toNumber === 'function' ? v.toNumber() : Number(v) || 0);
const size = v => { const n = num(v); return !n ? null : n >= 1048576 ? (n / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1024)) + ' KB'; };
const clock = s => `${Math.floor(num(s) / 60)}:${String(num(s) % 60).padStart(2, '0')}`;
const span = s => [[Math.floor(s / 86400), 'D'], [Math.floor(s % 86400 / 3600), 'H'], [Math.floor(s % 3600 / 60), 'M']]
  .filter(p => p[0]).map(p => p.join('')).concat(`${s % 60}S`).join(' ');
function when(sec) {
  const o = { weekday: 'short', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit', second: '2-digit', hour12: true };
  const d = new Date(sec * 1000);
  try { return d.toLocaleString('en-GB', { ...o, timeZone: TZ }).toUpperCase(); }
  catch { return d.toLocaleString('en-GB', o).toUpperCase(); }
}

function unwrap(message) {
  let x = message || {}, once = false;
  for (let i = 0; i < 6; i++) {
    const v = x.viewOnceMessage || x.viewOnceMessageV2 || x.viewOnceMessageV2Extension;
    if (v) once = true;
    const inner = (v || x.ephemeralMessage || x.documentWithCaptionMessage)?.message;
    if (!inner) break;
    x = inner;
  }
  return { x, once };
}
const typeOf = x => Object.keys(KINDS).find(k => x[k]) || Object.keys(x).find(k => x[k] && !SKIP.includes(k));
const textOf = x => x.conversation || x.extendedTextMessage?.text || x.imageMessage?.caption ||
  x.videoMessage?.caption || x.documentMessage?.caption || '';

/* ---------- names: kept in the session folder, removed with it on unpair ---------- */
const namesFile = S => path.join(SESSIONS, S.id, 'antidelete_names.json');
function names(S) {
  if (!S.names) { try { S.names = JSON.parse(fs.readFileSync(namesFile(S), 'utf8')); } catch { S.names = {}; } }
  return S.names;
}
function learn(S, c) {
  const ids = [c.id, c.lid, c.phoneNumber, c.jid].map(clean).filter(Boolean);
  if (!ids.length) return;
  const map = names(S);
  const rec = Object.assign({}, ...ids.map(i => map[i]));
  if (c.name) rec.name = c.name;
  if (c.notify || c.verifiedName) rec.notify = c.notify || c.verifiedName;
  const pn = ids.find(i => i.endsWith('@s.whatsapp.net'));
  if (pn) rec.pn = pn;
  let changed = false;
  for (const i of ids) if (JSON.stringify(map[i]) !== JSON.stringify(rec)) { map[i] = rec; changed = true; }
  if (!changed || S.saveTimer) return;
  S.saveTimer = setTimeout(() => {
    S.saveTimer = null;
    if (S.removed) return;
    try { fs.mkdirSync(path.dirname(namesFile(S)), { recursive: true }); fs.writeFileSync(namesFile(S), JSON.stringify(S.names)); } catch {}
  }, 3000);
}

/* ---------- on / off + saved messages: everything lives in each linked number's own session folder ---------- */
const onFile = S => path.join(SESSIONS, S.id, 'antidelete_on');
const msgFile = S => path.join(SESSIONS, S.id, 'antidelete_msgs.jsonl');
function setOn(S, on) {
  S.on = on;
  if (on) {
    fs.mkdirSync(path.dirname(onFile(S)), { recursive: true });
    fs.writeFileSync(onFile(S), '1');
  } else {                                                    // off = stop, and forget what was saved
    fs.rmSync(onFile(S), { force: true });
    fs.rmSync(msgFile(S), { force: true });
    S.kept.clear(); S.lines = 0;
  }
}
const enc = (k, v) => k === 'jpegThumbnail' || k === 'streamingSidecar' ? undefined
  : v instanceof Uint8Array ? { type: 'Buffer', data: Buffer.from(v).toString('base64') }
  : v && v.type === 'Buffer' && Array.isArray(v.data) ? { type: 'Buffer', data: Buffer.from(v.data).toString('base64') } : v;
const dec = (k, v) => {
  if (v && typeof v === 'object') {
    if (v.type === 'Buffer' && typeof v.data === 'string') return Buffer.from(v.data, 'base64');
    if ('low' in v && 'high' in v && 'unsigned' in v) return v.high * 4294967296 + (v.low >>> 0);
  }
  return v;
};
function save(S, entry) {
  if (S.removed) return;
  try {
    fs.mkdirSync(path.dirname(msgFile(S)), { recursive: true });
    fs.appendFileSync(msgFile(S), JSON.stringify(entry, enc) + '\n');
  } catch {}
  if (++S.lines > MAX * 2) {                                  // keep the file small
    try {
      const tmp = msgFile(S) + '.tmp';
      fs.writeFileSync(tmp, [...S.kept.values()].map(e => JSON.stringify(e, enc)).join('\n') + '\n');
      fs.renameSync(tmp, msgFile(S));
      S.lines = S.kept.size;
    } catch {}
  }
}
function restore(S) {
  try {
    for (const line of fs.readFileSync(msgFile(S), 'utf8').split('\n')) {
      if (!line) continue;
      S.lines++;
      try {
        const e = JSON.parse(line, dec);
        if (e.gone) S.kept.delete(e.gone); else S.kept.set(e.key.id, e);
      } catch {}
    }
    while (S.kept.size > MAX) S.kept.delete(S.kept.keys().next().value);
  } catch {}
}
function forget(S, id) {                                      // handled once: never alert twice, even after a restart
  S.caught.add(id);
  S.kept.delete(id);
  if (S.on) save(S, { gone: id });
}

async function who(S, sock, raw, md) {
  const ids = raw.map(clean).filter(Boolean);
  const all = p => [p.id, p.lid, p.jid, p.phoneNumber].map(clean).filter(Boolean);
  const part = md?.participants?.find(p => all(p).some(i => ids.includes(i)));
  if (part) ids.push(...all(part));
  const map = names(S);
  const rec = Object.assign({}, ...ids.map(i => map[i]));
  let pn = ids.find(i => i.endsWith('@s.whatsapp.net')) || rec.pn;
  const lid = ids.find(i => i.endsWith('@lid'));
  if (!pn && lid) { try { pn = clean(await sock.signalRepository?.lidMapping?.getPNForLID?.(lid)); } catch {} }
  if (pn) { ids.push(pn); Object.assign(rec, map[pn]); }
  const jid = pn || lid || ids[0] || null;
  return { ids, jid, saved: rec.name, notify: rec.notify, number: pn ? '+' + pn.split('@')[0] : null,
    tag: jid ? '@' + jid.split('@')[0] : 'UNKNOWN' };
}

/* ---------- build the report and send it ---------- */
async function report(S, F, sock, orig, delKey, delTs, log) {
  const chat = orig.key.remoteJid;
  const { x, once } = unwrap(orig.message);
  const type = typeOf(x);
  const c = x[type];
  const isStatus = chat === 'status@broadcast', isChannel = chat.endsWith('@newsletter'), isGroup = chat.endsWith('@g.us');
  const mentions = new Set();
  const tag = p => { if (p.jid) mentions.add(p.jid); return p.tag; };
  const label = type === 'audioMessage' && c.ptt ? 'VOICE NOTE'
    : type === 'videoMessage' && c.gifPlayback ? 'GIF' : KINDS[type] || 'MESSAGE';
  const L = ['🎀 CAUGHT YOU 🎀', `${/^[AE]/.test(label) ? 'AN' : 'A'} ${label} WAS DELETED 💗`, ''];

  let md;
  if (isGroup) {
    md = S.groupCache.get(chat);
    if (!md?.participants || !md.subject) { try { md = await sock.groupMetadata(chat); } catch {} }
    if (md?.linkedParent || md?.isCommunity) {
      let parent = md;
      if (md.linkedParent) { try { parent = await sock.groupMetadata(md.linkedParent); } catch { parent = null; } }
      L.push('📍 FROM: COMMUNITY', `🏘️ COMMUNITY: ${parent?.subject || NA}`,
        `👥 SUB-GROUP: ${md.subject || NA}${md.isCommunityAnnounce ? ' (ANNOUNCEMENTS)' : ''}`,
        `🆔 COMMUNITY ID: ${md.linkedParent || chat}`, `🆔 GROUP ID: ${chat}`);
    } else L.push('📍 FROM: GROUP', `👥 GROUP: ${md?.subject || NA}`, `🆔 GROUP ID: ${chat}`);
  } else if (isChannel) {
    let n;
    try { n = await sock.newsletterMetadata('jid', chat); } catch {}
    const t = n?.thread_metadata || n || {};
    L.push('📍 FROM: CHANNEL', `📢 CHANNEL: ${t.name?.text || t.name || NA}`, `🆔 CHANNEL ID: ${chat}`,
      `👥 FOLLOWERS: ${t.subscribers_count ?? t.subscribers ?? NA}`);
  } else L.push(isStatus ? '📍 FROM: STATUS' : '📍 FROM: PRIVATE CHAT');

  L.push('');
  if (isChannel) L.push('👤 POSTED BY: CHANNEL ADMINS', '🗑️ DELETED BY: CHANNEL ADMINS');
  else {
    const k = orig.key, mine = !!k.fromMe;
    const s = await who(S, sock, mine ? [sock.user.id, sock.user.lid] : isGroup || isStatus
      ? [k.participant, k.participantAlt, k.participantPn]
      : [k.remoteJid, k.remoteJidAlt, k.senderPn], md);
    L.push(`👤 ${isStatus ? 'POSTED' : 'SENT'} BY: ${tag(s)}${mine ? ' (YOU)' : ''}`, `📒 SAVED AS: ${s.saved || NA}`,
      `📛 PROFILE NAME: ${orig.pushName || (mine ? sock.user.name : s.notify) || NA}`, `📱 NUMBER: ${s.number || NA}`);
    if (mine && !isGroup && !isStatus) {
      const p = await who(S, sock, [k.remoteJid, k.remoteJidAlt], md);
      L.push(`💬 CHAT WITH: ${tag(p)}${p.saved ? ` (${p.saved})` : ''}`);
    }
    let by = 'SENDER';
    if (delKey.fromMe) by = mine ? 'YOU' : 'YOU (ADMIN)';
    else if (isGroup && delKey.participant) {
      const d = await who(S, sock, [delKey.participant, delKey.participantAlt, delKey.participantPn], md);
      if (!d.ids.some(i => s.ids.includes(i))) by = `ADMIN ${tag(d)}${d.saved ? ` (${d.saved})` : ''}`;
    }
    L.push(`🗑️ DELETED BY: ${by}`);
  }

  L.push('', `🖼️ TYPE: ${label}`);
  const info = [];
  if (c?.width && c?.height) info.push(`${c.width}x${c.height}`);
  if (c?.seconds) info.push(clock(c.seconds));
  if (size(c?.fileLength)) info.push(size(c.fileLength));
  if (info.length) L.push(`📐 ${info.join(' · ')}`);
  if (type === 'documentMessage') L.push(`📎 NAME: ${c.fileName || c.title || NA}`, `📃 PAGES: ${c.pageCount || NA}`);
  if (c?.mimetype) L.push(`🧩 FORMAT: ${c.mimetype}`);
  if (type === 'stickerMessage') L.push(`✨ ANIMATED: ${c.isAnimated ? 'YES' : 'NO'}`);
  const bold = t => String(t ?? '').split('\n').map(l => l.trim() ? `*${l.trim()}*` : '');
  const B = [];                                              // the deleted content itself: bold, with a little space around it
  if (type === 'conversation') B.push('💬 MESSAGE:', ...bold(c));
  if (type === 'extendedTextMessage') B.push('💬 MESSAGE:', ...bold(c.text));
  if (c?.caption) B.push('📝 CAPTION:', ...bold(c.caption));
  if (type === 'contactMessage' || type === 'contactsArrayMessage') {
    for (const v of c.contacts || [c]) {
      const tel = [...String(v.vcard || '').matchAll(/TEL[^:\n]*:(.+)/g)].map(t => t[1].trim()).join(', ');
      B.push('👤 CONTACT:', ...bold(`${v.displayName || NA} · ${tel || NA}`));
    }
  }
  if (type === 'locationMessage' || type === 'liveLocationMessage') {
    if (c.name) B.push(`📌 PLACE: ${c.name}`);
    if (c.address) B.push(`🏠 ADDRESS: ${c.address}`);
    B.push(`🗺️ MAP: https://maps.google.com/?q=${c.degreesLatitude},${c.degreesLongitude}`);
  }
  if (type?.startsWith('pollCreation')) B.push('📊 POLL:', ...bold(c.name), ...(c.options || []).flatMap((o, i) => bold(`${i + 1}. ${o.optionName}`)));
  if (type === 'eventMessage') B.push('📅 EVENT:', ...bold(c.name || NA), `📝 ABOUT: ${c.description || NA}`,
    `⏰ STARTS: ${c.startTime ? when(num(c.startTime)) : NA}`, `📌 PLACE: ${c.location?.name || NA}`);
  if (!KINDS[type]) B.push('💬 MESSAGE:', ...bold(c?.text || c?.contentText || c?.body?.text || c?.selectedDisplayText || type));
  if (B.length) L.push('', ...B, '');

  const ci = c?.contextInfo || {};
  L.push(`🔁 FORWARDED: ${ci.isForwarded ? (ci.forwardingScore >= 5 ? 'YES (MANY TIMES)' : 'YES') : 'NO'}`,
    `👁️ VIEW-ONCE: ${once || c?.viewOnce ? 'YES' : 'NO'}`);
  if (ci.quotedMessage) {
    const q = unwrap(ci.quotedMessage).x;
    const p = await who(S, sock, [ci.participant], md);
    L.push(`↩️ REPLY TO: ${tag(p)} “${textOf(q) || KINDS[typeOf(q)] || 'MESSAGE'}”`);
  }
  if (ci.mentionedJid?.length) {
    const people = [];
    for (const j of ci.mentionedJid) { mentions.add(j); people.push(tag(await who(S, sock, [j], md))); }
    L.push(`🏷️ MENTIONED: ${people.join(', ')}`);
  }

  const sent = num(orig.messageTimestamp), gone = delTs || Math.floor(Date.now() / 1000);
  L.push('', `🕐 SENT: ${when(sent)}`, `🕑 DELETED: ${when(gone)}`, `⏳ STAYED UP: ${span(Math.max(0, gone - sent))}`);
  if (isStatus) L.push(`⏰ WOULD EXPIRE: ${when(sent + 86400)}`);
  L.push(`🔢 MSG ID: ${orig.key.id}`);

  const to = clean(sock.user.id);
  const text = L.join('\n');
  const m = [...mentions];
  const send = async content => {                  // deleting an alert must not raise another alert
    const r = await sock.sendMessage(to, content);
    if (r?.key?.id) S.caught.add(r.key.id);
    return r;
  };
  try {
    if (MEDIA.includes(type)) {
      const file = await F.downloadMediaMessage({ key: orig.key, message: { [type]: c } }, 'buffer', {},
        { logger: pino({ level: 'silent' }), reuploadRequest: sock.updateMediaMessage });
      const cap = { caption: text, mentions: m };
      if (type === 'imageMessage') return await send({ image: file, ...cap });
      if (type === 'videoMessage') return await send({ video: file, gifPlayback: !!c.gifPlayback, mimetype: c.mimetype, ...cap });
      if (type === 'documentMessage') return await send({ document: file, mimetype: c.mimetype, fileName: c.fileName || 'file', ...cap });
      if (type === 'audioMessage') await send({ audio: file, ptt: !!c.ptt, mimetype: c.mimetype });
      else if (type === 'stickerMessage') await send({ sticker: file });
      else await send({ video: file, ptv: true });
    } else if (type === 'contactMessage' || type === 'contactsArrayMessage') {
      await send({ contacts: { displayName: c.displayName, contacts: c.contacts || [c] } });
    } else if (type === 'locationMessage') {
      await send({ location: c });
    }
  } catch (e) {
    log('warn', 'Anti-delete: file failed', [e.message]);
    return send({ text: `${text}\n\n⚠️ FILE COULD NOT BE SENT`, mentions: m });
  }
  return send({ text, mentions: m });
}

/* ---------- one call per socket ---------- */
function attach(S, F, sock, log) {
  if (!S.kept) {                                              // first time for this number since the bot started
    S.kept = new Map(); S.caught = new Set(); S.lines = 0;
    S.on = fs.existsSync(onFile(S));
    if (S.on) restore(S);
  }
  const contacts = list => { for (const c of list || []) learn(S, c); };
  sock.ev.on('contacts.upsert', contacts);
  sock.ev.on('contacts.update', contacts);
  sock.ev.on('messaging-history.set', h => contacts(h.contacts));

  const deleted = (id, delKey, delTs) => {
    if (S.caught.has(id)) return;
    const orig = S.kept.get(id);
    note(`delete seen id=${id} saved=${!!orig} on=${S.on}`);
    if (!orig || !S.on) return;
    forget(S, id);
    report(S, F, sock, orig, delKey, delTs, log)
      .then(() => note(`alert sent ${id}`))
      .catch(e => { note(`FAILED ${e.stack || e}`); log('warn', 'Anti-delete failed', [e.message]); });
  };

  sock.ev.on('messages.upsert', ({ messages, type }) => {
    for (const m of messages) {
      try {
        if (!m?.message || !m.key?.remoteJid) continue;
        const { x } = unwrap(m.message);
        const p = x.protocolMessage;
        if (p) {                                                  // type 0 = delete for everyone
          if ((p.type ?? 0) === 0 && p.key?.id) {
            if (type === 'append' && m.key.fromMe) forget(S, p.key.id);   // the bot's own deletes
            else deleted(p.key.id, m.key, num(m.messageTimestamp));
          }
          continue;
        }
        if (!typeOf(x)) continue;
        const cmd = m.key.fromMe && type === 'notify' && textOf(x).trim().match(CMD);
        if (cmd) {                                                // only the linked user can switch it
          if (cmd[1]) setOn(S, cmd[1].toLowerCase() === 'on');
          const state = S.on ? 'ON ✅' : 'OFF ❌';
          note(`command: anti-delete ${state}`);
          sock.sendMessage(m.key.remoteJid, { text: `🎀 ANTI-DELETE IS ${state}${cmd[1] ? '' : '\nUse: antidelete on / antidelete off'}` }, { quoted: m })
            .catch(e => note(`reply failed ${e.message}`));
          continue;
        }
        if (!S.on || (m.key.fromMe && type === 'append') || S.caught.has(m.key.id)) continue;   // off, or sent by the bot itself
        if (!m.key.fromMe && m.pushName) learn(S, { id: m.key.participant || m.key.remoteJid,
          phoneNumber: m.key.participant ? m.key.participantAlt : m.key.remoteJidAlt, notify: m.pushName });
        const entry = { key: m.key, message: m.message, pushName: m.pushName, messageTimestamp: m.messageTimestamp };
        S.kept.set(m.key.id, entry);
        if (S.kept.size > MAX) S.kept.delete(S.kept.keys().next().value);
        save(S, entry);
      } catch (e) { log('warn', 'Anti-delete', [e.message]); }
    }
  });
  sock.ev.on('messages.update', ups => {                         // 1 = revoked
    for (const u of ups) if (u.update?.messageStubType === 1 && u.key?.id) deleted(u.key.id, u.update.key || u.key, 0);
  });
}

module.exports = { attach };
