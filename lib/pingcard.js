'use strict';
const sharp = require('sharp');
const { execFile } = require('child_process');
const fs = require('fs/promises');
const path = require('path');
const crypto = require('crypto');

const W = 640, H = 360, FRAMES = 16, FPS = 14;

function fmtUptime(sec) {
  sec = Math.max(0, Math.floor(sec));
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
  if (h) return `${h}h ${m}m`;
  if (m) return `${m}m ${s}s`;
  return `${s}s`;
}

function run(cmd, args) {
  return new Promise((resolve, reject) => {
    execFile(cmd, args, { timeout: 8000 }, (err, stdout, stderr) =>
      err ? reject(new Error(`${err.message} ${stderr || ''}`)) : resolve());
  });
}

async function renderLabel(file, text, { size = 26, color = 'white', w = 420, h = 60 } = {}) {
  await run('convert', [
    '-size', `${w}x${h}`, 'xc:none',
    '-gravity', 'West', '-fill', color,
    '-font', 'DejaVu-Sans-Bold', '-weight', '900',
    '-pointsize', String(size),
    '-annotate', '+0+0', text,
    'PNG32:' + file,
  ]);
}

function ekgWave(width, t, baseline) {
  const period = 90, speed = 40;
  const shift = (t * speed) % period;
  const pts = [];
  for (let x = 0; x <= width; x += 3) {
    const px = ((x + shift) % period + period) % period;
    let y = 0;
    if (px > 28 && px <= 34) y = -6 * ((px - 28) / 6);
    else if (px > 34 && px <= 38) y = -6 + 46 * ((px - 34) / 4);
    else if (px > 38 && px <= 42) y = 40 - 60 * ((px - 38) / 4);
    else if (px > 42 && px <= 46) y = -20 + 20 * ((px - 42) / 4);
    else if (px > 50 && px <= 58) y = -10 * Math.sin(((px - 50) / 8) * Math.PI);
    pts.push(`${x},${(baseline + y).toFixed(1)}`);
  }
  return pts.join(' ');
}

function backgroundSvg({ healthPct }, t) {
  const health = Math.max(0, Math.min(100, Math.round(healthPct || 0)));
  const needleDeg = -110 + (health / 100) * 220;
  const arcLen = (320 * (health / 100)).toFixed(1);

  const starSeed = [[40,40],[580,30],[120,300],[480,310],[300,20],[20,200],[610,180],
                     [200,330],[350,300],[60,120],[560,250],[260,60],[420,50],[150,180],[500,140],[90,260]];
  let stars = '';
  starSeed.forEach(([x, y], i) => {
    const op = (0.25 + 0.55 * Math.abs(Math.sin(t + i))).toFixed(2);
    stars += `<circle cx="${x}" cy="${y}" r="${(1 + (i % 3) * 0.5).toFixed(1)}" fill="#fff" opacity="${op}"/>`;
  });

  let ticks = '';
  for (let i = 0; i <= 10; i++) {
    const ang = -110 + i * 22;
    ticks += `<line x1="85" y1="24" x2="85" y2="34" stroke="rgba(255,255,255,0.5)" stroke-width="2" transform="rotate(${ang} 85 85)"/>`;
  }

  const wavePts = ekgWave(584, t, 49);
  const dotX = (584 * ((t * 0.9) % 1)).toFixed(1);

  return `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">
  <defs>
    <radialGradient id="bg" cx="30%" cy="20%" r="85%">
      <stop offset="0%" stop-color="#241236"/><stop offset="55%" stop-color="#0c0a1a"/><stop offset="100%" stop-color="#070512"/>
    </radialGradient>
    <linearGradient id="needleGrad" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#ffffff"/><stop offset="100%" stop-color="#ffb8e0"/>
    </linearGradient>
  </defs>
  <rect x="2" y="2" width="${W-4}" height="${H-4}" rx="22" fill="url(#bg)" stroke="#ff78c8" stroke-width="2"/>
  ${stars}
  <circle cx="24" cy="28" r="4" fill="#ff7ec8"/>
  <rect x="33" y="152" width="78" height="26" rx="13" fill="rgba(255,126,200,0.14)" stroke="#ff7ec8" stroke-width="1"/>
  <g transform="translate(420,28)">
    <circle cx="85" cy="85" r="68" fill="none" stroke="rgba(255,255,255,0.12)" stroke-width="9"/>
    <circle cx="85" cy="85" r="68" fill="none" stroke="#ff7ec8" stroke-width="9" stroke-linecap="round" stroke-dasharray="${arcLen} 320" transform="rotate(-200 85 85)"/>
    ${ticks}
    <line x1="85" y1="85" x2="85" y2="22" stroke="url(#needleGrad)" stroke-width="6" stroke-linecap="round" transform="rotate(${needleDeg.toFixed(1)} 85 85)"/>
    <circle cx="85" cy="85" r="8" fill="#fff"/>
  </g>
  <g transform="translate(28,188)">
    <rect width="112" height="26" rx="10" fill="rgba(255,255,255,0.06)" stroke="rgba(255,126,200,0.28)"/>
    <rect x="120" width="90" height="26" rx="10" fill="rgba(255,255,255,0.06)" stroke="rgba(255,126,200,0.28)"/>
    <rect x="218" width="110" height="26" rx="10" fill="rgba(255,255,255,0.06)" stroke="rgba(255,126,200,0.28)"/>
  </g>
  <rect x="28" y="232" width="584" height="98" rx="14" fill="rgba(255,126,200,0.05)" stroke="rgba(255,126,200,0.18)"/>
  <polyline points="${wavePts}" fill="none" stroke="#ff9ed4" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" opacity="0.95" transform="translate(28,232)"/>
  <circle cx="${(28 + parseFloat(dotX)).toFixed(1)}" cy="81" r="5" fill="#fff" opacity="0.9"/>
</svg>`;
}

async function renderPingCard(stats) {
  const dir = path.join(__dirname, '..', '.pingcard_tmp', `pingcard_${crypto.randomBytes(6).toString('hex')}`);
  await fs.mkdir(dir, { recursive: true });
  try {
    const health = Math.max(0, Math.min(100, Math.round(stats.healthPct || 0)));
    const msLabel = stats.ms == null ? '--ms' : `${Math.round(stats.ms)}ms`;
    const cmdsLabel = stats.cmds == null ? '\u2014' : String(stats.cmds);

    const labels = [
      { file: 'l_header.png', text: 'NEXABOT', x: 40, y: 18, size: 18, w: 200, h: 36 },
      { file: 'l_tag.png', text: 'PING', x: 568, y: 18, size: 14, w: 60, h: 30 },
      { file: 'l_ms.png', text: msLabel, x: 30, y: 78, size: 46, w: 260, h: 70 },
      { file: 'l_sub.png', text: 'RESPONSE LATENCY', x: 33, y: 126, size: 12, w: 260, h: 26 },
      { file: 'l_badge.png', text: 'FAST', x: 50, y: 156, size: 14, w: 90, h: 26 },
      { file: 'l_pct.png', text: `${health}%`, x: 462, y: 108, size: 20, w: 90, h: 30 },
      { file: 'l_health.png', text: 'HEALTH', x: 462, y: 132, size: 10, w: 90, h: 20 },
      { file: 'l_up.png', text: `UP ${fmtUptime(stats.uptimeS)}`, x: 38, y: 192, size: 11, w: 110, h: 22 },
      { file: 'l_cmds.png', text: `CMDS ${cmdsLabel}`, x: 158, y: 192, size: 11, w: 90, h: 22 },
      { file: 'l_ram.png', text: `RAM ${Math.round(stats.ramMb || 0)}MB`, x: 258, y: 192, size: 11, w: 100, h: 22 },
      { file: 'l_footer.png', text: 'NEXABOT SPEED CHECK', x: 230, y: 338, size: 10, w: 200, h: 20, color: '#c9a8c4' },
    ];

    await Promise.all(labels.map(l =>
      renderLabel(path.join(dir, l.file), l.text, { size: l.size, w: l.w, h: l.h, color: l.color || 'white' })
    ));

    const composites = labels.map(l => ({ input: path.join(dir, l.file), left: l.x, top: l.y }));

    for (let i = 0; i < FRAMES; i++) {
      const svg = backgroundSvg(stats, (i / FRAMES) * Math.PI * 2);
      await sharp(Buffer.from(svg)).composite(composites).png()
        .toFile(path.join(dir, `f_${String(i).padStart(3, '0')}.png`));
    }

    const outFile = path.join(dir, 'out.mp4');
    await run('ffmpeg', ['-y', '-framerate', String(FPS), '-i', path.join(dir, 'f_%03d.png'),
      '-vf', 'format=yuv420p', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '24',
      '-movflags', '+faststart', outFile]);

    return await fs.readFile(outFile);
  } finally {
    fs.rm(dir, { recursive: true, force: true }).catch(() => {});
  }
}

module.exports = { renderPingCard };
