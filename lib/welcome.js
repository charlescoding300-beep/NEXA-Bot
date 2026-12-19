// Welcome / goodbye messages: "welcome on|off|set <text>" and "goodbye on|off|set <text>".
// Works for the bot owner (the linked number) and for any group admin. Saved per linked number and per group.
const fs = require('fs');
const path = require('path');

const SESSIONS = process.env.NEXA_SESSIONS || path.join(__dirname, '..', 'sessions');
const CMD = /^[^a-z0-9\s]?\s*(welcome|goodbye)\s+(on|off|set)\b([\s\S]*)$/i;
const DEFAULT = {
  welcome: '🎀 WELCOME TO @group 🎀\n\nHI @user 💗\nYOU ARE MEMBER NUMBER @count 🌸',
  goodbye: '🎀 GOODBYE 🎀\n\n@user LEFT @group 💔\nSEE YOU AROUND 🌸'
};

const clean = j => (j ? String(j).replace(/:\d+(?=@)/, '') : null);
const idOf = p => (typeof p === 'string' ? p : p?.id || p?.phoneNumber || null);
const file = S => path.join(SESSIONS, S.id, 'welcome.json');
function load(S) {
  if (!S.wg) { try { S.wg = JSON.parse(fs.readFileSync(file(S), 'utf8')); } catch { S.wg = {}; } }
  return S.wg;
}
function save(S) {
  if (S.removed) return;
  try { fs.mkdirSync(path.dirname(file(S)), { recursive: true }); fs.writeFileSync(file(S), JSON.stringify(S.wg)); } catch {}
}
function unwrap(message) {
  let x = message || {};
  for (let i = 0; i < 5; i++) {
    const inner = (x.ephemeralMessage || x.viewOnceMessage || x.viewOnceMessageV2 || x.documentWithCaptionMessage)?.message;
    if (!inner) break;
    x = inner;
  }
  return x;
}
const fill = (t, v) => t.replace(/@(user|group|count)\b/gi, (_, k) => v[k.toLowerCase()]);

function attach(S, F, sock, log) {
  const say = (jid, text, quoted) => sock.sendMessage(jid, { text }, quoted ? { quoted } : {});

  async function command(m) {
    const jid = m.key?.remoteJid;
    if (!jid?.endsWith('@g.us') || !m.message) return;
    const x = unwrap(m.message);
    const c = (x.conversation || x.extendedTextMessage?.text || '').trim().match(CMD);
    if (!c) return;
    const kind = c[1].toLowerCase(), sub = c[2].toLowerCase(), rest = c[3];
    if (sub !== 'set' && rest.trim()) return;                      // "welcome on board everyone" is just chatting

    let md = S.groupCache.get(jid);
    if (!md?.participants) { try { md = await sock.groupMetadata(jid); } catch {} }
    const me = [m.key.participant, m.key.participantAlt, m.key.participantPn].map(clean).filter(Boolean);
    const ids = p => [p.id, p.lid, p.jid, p.phoneNumber].map(clean).filter(Boolean);
    const admin = md?.participants?.some(p => p.admin && ids(p).some(i => me.includes(i)));
    const NAME = kind.toUpperCase();
    if (!m.key.fromMe && !admin) return say(jid, '🎀 ONLY GROUP ADMINS OR THE BOT OWNER CAN DO THAT BABE 💗', m);

    const g = (load(S)[jid] ||= {});
    const cfg = (g[kind] ||= { on: false, text: null });
    if (sub === 'on' || sub === 'off') {
      cfg.on = sub === 'on';
      save(S);
      return say(jid, `🎀 ${NAME} IS ${cfg.on ? 'ON ✅' : 'OFF ❌'}${cfg.on && !cfg.text ? '\nUSING THE DEFAULT MESSAGE 🌸' : ''}`, m);
    }
    const text = rest.trim();                                      // exactly as typed: lines, spaces, emojis
    if (!text) {
      return say(jid, `🎀 SEND IT LIKE THIS:\n${kind} set HI @user, ${kind === 'welcome' ? 'WELCOME TO' : 'BYE FROM'} @group 💗\n\n@user = THE MEMBER\n@group = THE GROUP NAME\n@count = THE MEMBER NUMBER`, m);
    }
    cfg.text = text;
    save(S);
    return say(jid, `🎀 ${NAME} MESSAGE SAVED ✅\n\n${text}\n\n${cfg.on ? 'IT IS ON 🌸' : `IT IS OFF. SEND: ${kind} on`}`, m);
  }

  sock.ev.on('messages.upsert', ({ messages, type }) => {
    if (type !== 'notify') return;
    for (const m of messages) command(m).catch(e => log('warn', 'Welcome command failed', [e.message]));
  });

  sock.ev.on('group-participants.update', async ev => {
    try {
      const kind = ev.action === 'add' ? 'welcome' : ev.action === 'remove' ? 'goodbye' : null;
      const cfg = kind && load(S)[ev.id]?.[kind];
      if (!cfg?.on) return;
      const mine = [sock.user?.id, sock.user?.lid].map(clean).filter(Boolean);
      const who = (ev.participants || []).map(idOf).filter(Boolean).map(clean).filter(j => !mine.includes(j));
      if (!who.length) return;
      let md; try { md = await sock.groupMetadata(ev.id); } catch {}
      const text = fill(cfg.text || DEFAULT[kind], {
        user: who.map(j => '@' + j.split('@')[0]).join(' '), group: md?.subject || 'THE GROUP', count: md?.participants?.length ?? ''
      });
      await sock.sendMessage(ev.id, { text, mentions: who });
    } catch (e) { log('warn', 'Welcome/goodbye failed', [e.message]); }
  });
}

module.exports = { attach };
