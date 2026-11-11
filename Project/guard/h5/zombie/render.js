// 渲染层：水墨风全部程序化绘制，不依赖任何图片素材。
import { CFG, WAVES, TALENTS, talentCost } from './config.js';
import { stats } from './sim.js';

const W = CFG.world.w;
const H = CFG.world.h;
const TAU = Math.PI * 2;
const FONT = '"Songti SC","STSong","Noto Serif CJK SC",serif';

const CARD = { w: 400, h: 122, x: (W - 400) / 2, y0: Math.round(H * 0.30), gap: 146 };

export function cardRects() {
  return [0, 1, 2].map(i => ({ x: CARD.x, y: CARD.y0 + i * CARD.gap, w: CARD.w, h: CARD.h }));
}

// 右上角控制方式按钮：mode 固定在原位（摇杆/感应切换），zero 只在感应模式出现（重新归零）。
const BTN = { w: 62, h: 28, y: 78, gap: 8, right: W - 26 };
export function modeRects(mode) {
  const modeRect = { x: BTN.right - BTN.w, y: BTN.y, w: BTN.w, h: BTN.h };
  const zero = mode === 'tilt'
    ? { x: BTN.right - BTN.w * 2 - BTN.gap, y: BTN.y, w: BTN.w, h: BTN.h }
    : null;
  return { mode: modeRect, zero };
}

// 标题页三条局外天赋的整行点击区（点整行就买，别做小按钮不好按）
const META_ROW = { w: W - 76, h: 46, x: 38, gap: 54 };
export function metaRects() {
  const y0 = Math.round(H * 0.50);
  return TALENTS.map((t, i) => ({ id: t.id, x: META_ROW.x, y: y0 + i * META_ROW.gap, w: META_ROW.w, h: META_ROW.h }));
}

// 结算页两个去处：再来一局 / 回标题修行
const END_BTN = { w: 140, h: 44, gap: 20 };
export function endRects() {
  const y = Math.round(H * 0.36) + 176;
  const x0 = (W - END_BTN.w * 2 - END_BTN.gap) / 2;
  return [
    { x: x0, y, w: END_BTN.w, h: END_BTN.h },
    { x: x0 + END_BTN.w + END_BTN.gap, y, w: END_BTN.w, h: END_BTN.h },
  ];
}

const BRANCH = {
  gun: { name: '枪', color: '#1C1B19' },
  art: { name: '术', color: '#A63226' },
  surv: { name: '生', color: '#3F5B52' },
};

function paperTexture() {
  const c = document.createElement('canvas');
  c.width = W; c.height = H;
  const g = c.getContext('2d');
  g.fillStyle = CFG.paper;
  g.fillRect(0, 0, W, H);
  // 纸纹：淡墨颗粒
  for (let i = 0; i < 2600; i++) {
    const x = Math.random() * W, y = Math.random() * H;
    const a = 0.02 + Math.random() * 0.05;
    g.fillStyle = `rgba(60,52,40,${a})`;
    g.fillRect(x, y, 1 + Math.random() * 1.5, 1 + Math.random() * 1.5);
  }
  // 纤维
  g.strokeStyle = 'rgba(70,60,45,0.045)';
  g.lineWidth = 1;
  for (let i = 0; i < 90; i++) {
    g.beginPath();
    const x = Math.random() * W, y = Math.random() * H;
    g.moveTo(x, y);
    g.quadraticCurveTo(x + (Math.random() - 0.5) * 90, y + (Math.random() - 0.5) * 90,
      x + (Math.random() - 0.5) * 160, y + (Math.random() - 0.5) * 160);
    g.stroke();
  }
  return c;
}

export function createRenderer(canvas) {
  const ctx = canvas.getContext('2d');
  let paper = null;
  let dpr = 1, scale = 1, ox = 0, oy = 0, cw = 0, ch = 0;
  const fx = [];
  const floats = [];
  const lashes = [];
  let shake = 0;
  let banner = null;
  let hurtT = 0;

  function resize() {
    cw = canvas.clientWidth || window.innerWidth;
    ch = canvas.clientHeight || window.innerHeight;
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(cw * dpr);
    canvas.height = Math.round(ch * dpr);
    // 自适应屏幕宽度：画幅宽度直接对齐屏幕，不再左右留黑边；纵向多出来的部分补纸。
    // 屏幕特别扁（横屏/平板）时退回等比，最多裁掉画幅上下各 5%，余量同样由纸纹盖住。
    scale = Math.min(cw / W, ch / (H * 0.95));
    ox = (cw - W * scale) / 2;
    oy = (ch - H * scale) / 2;
  }

  function toLogical(clientX, clientY) {
    const r = canvas.getBoundingClientRect();
    return { x: (clientX - r.left - ox) / scale, y: (clientY - r.top - oy) / scale };
  }

  function splat(x, y, n, big) {
    for (let i = 0; i < n; i++) {
      const a = Math.random() * Math.PI * 2;
      const sp = (big ? 90 : 45) + Math.random() * (big ? 190 : 110);
      fx.push({
        x, y,
        vx: Math.cos(a) * sp,
        vy: Math.sin(a) * sp,
        r: (big ? 2.5 : 1.5) + Math.random() * (big ? 4 : 2.4),
        life: 0.35 + Math.random() * 0.45,
        max: 0.8,
      });
    }
  }

  function consume(world) {
    for (const e of world.events) {
      if (e.type === 'hit') {
        splat(e.x, e.y, e.crit ? 7 : 3, !!e.crit);
        floats.push({ x: e.x, y: e.y, vy: -42, life: 0.65, text: Math.round(e.dmg), crit: e.crit });
      } else if (e.type === 'kill') {
        splat(e.x, e.y, e.boss ? 34 : 9, true);
        if (e.boss) { shake = 16; banner = { text: '尸王已斩', t: 2.2 }; }
      } else if (e.type === 'hurt') {
        hurtT = 1;
        shake = 10;
      } else if (e.type === 'guard') {
        floats.push({ x: e.x, y: e.y - 18, vy: -34, life: 0.5, text: '护', crit: false });
      } else if (e.type === 'wave') {
        banner = { text: WAVES[e.n] ? WAVES[e.n].name : '', t: 2.0 };
      } else if (e.type === 'upgrade') {
        banner = { text: '得其一法', t: 1.4 };
      } else if (e.type === 'chain') {
        lashes.push({ x: e.x, y: e.y, x2: e.x2, y2: e.y2, life: 0.18 });
      } else if (e.type === 'spit') {
        splat(e.x + Math.cos(e.a) * 10, e.y + Math.sin(e.a) * 10, 3, false);
      } else if (e.type === 'blast') {
        shake = 12;
        splat(e.x, e.y, 14, true);
      } else if (e.type === 'roar') {
        shake = 9;
        banner = { text: '尸王怒吼', t: 1.2 };
      }
    }
    world.events.length = 0;
  }

  function stepFx(dt) {
    for (let i = fx.length - 1; i >= 0; i--) {
      const p = fx[i];
      p.life -= dt;
      if (p.life <= 0) { fx.splice(i, 1); continue; }
      p.x += p.vx * dt; p.y += p.vy * dt;
      p.vx *= 0.9; p.vy *= 0.9;
    }
    for (let i = floats.length - 1; i >= 0; i--) {
      const f = floats[i];
      f.life -= dt; f.y += f.vy * dt; f.vy *= 0.94;
      if (f.life <= 0) floats.splice(i, 1);
    }
    for (let i = lashes.length - 1; i >= 0; i--) {
      lashes[i].life -= dt;
      if (lashes[i].life <= 0) lashes.splice(i, 1);
    }
    shake = Math.max(0, shake - dt * 40);
    hurtT = Math.max(0, hurtT - dt * 1.6);
  }

  function inkBlob(x, y, r, shade, phase, wobble, hurt) {
    const rr = r * (0.94 + Math.sin(phase) * 0.06 * wobble);
    ctx.save();
    ctx.translate(x, y);
    const a = hurt > 0 ? 0.95 : 0.86;
    ctx.shadowColor = `rgba(28,27,25,${0.22 * shade})`;
    ctx.shadowBlur = rr * 1.1;
    ctx.fillStyle = `rgba(26,25,23,${a * shade})`;
    ctx.beginPath();
    for (let i = 0; i <= 18; i++) {
      const ang = (i / 18) * Math.PI * 2;
      const k = 1 + Math.sin(ang * 3 + phase * 1.7) * 0.08 + Math.sin(ang * 5 - phase) * 0.04;
      const px = Math.cos(ang) * rr * k, py = Math.sin(ang) * rr * k;
      if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
    }
    ctx.closePath();
    ctx.fill();
    ctx.shadowBlur = 0;
    ctx.shadowColor = 'transparent';
    ctx.fillStyle = `rgba(28,27,25,${0.15 * shade})`;
    ctx.beginPath();
    ctx.arc(Math.sin(phase) * rr * 0.4, Math.cos(phase * 0.8) * rr * 0.4, rr * 0.75, 0, Math.PI * 2);
    ctx.fill();
    // 飞白笔痕
    ctx.strokeStyle = `rgba(244,239,228,${0.10 + 0.1 * hurt})`;
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    ctx.arc(0, 0, rr * 0.55, phase * 0.6, phase * 0.6 + 1.9);
    ctx.stroke();
    // 尸王朱目
    if (r >= 28) {
      ctx.fillStyle = CFG.red;
      ctx.beginPath();
      ctx.arc(-rr * 0.3, -rr * 0.1, rr * 0.09, 0, Math.PI * 2);
      ctx.arc(rr * 0.3, -rr * 0.1, rr * 0.09, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.restore();
  }

  // 各类敌人的辨识特征：盾=铁片护住正面，喷尸=口器，尸爆=引线，精英=朱印
  function drawEnemy(e, p) {
    inkBlob(e.x, e.y, e.r, e.shade, e.phase, e.wobble, e.hurt);
    const ang = Math.atan2(p.y - e.y, p.x - e.x);

    if (e.slowT > 0) {
      ctx.save();
      ctx.strokeStyle = 'rgba(244,239,228,0.5)';
      ctx.lineWidth = 1.4;
      ctx.beginPath();
      ctx.arc(e.x, e.y, e.r * 0.82, 0, TAU);
      ctx.stroke();
      ctx.restore();
    }

    if (e.armor > 0) {
      // 盾尸：正面一块铁片，打侧面才吃满伤害
      ctx.save();
      ctx.translate(e.x, e.y);
      ctx.rotate(ang);
      ctx.strokeStyle = 'rgba(74,68,58,0.92)';
      ctx.lineWidth = Math.max(4, e.r * 0.3);
      ctx.beginPath();
      ctx.arc(0, 0, e.r * 1.14, -0.85, 0.85);
      ctx.stroke();
      ctx.strokeStyle = 'rgba(244,239,228,0.75)';
      ctx.lineWidth = 1.4;
      ctx.beginPath();
      ctx.arc(0, 0, e.r * 1.14, -0.55, 0.55);
      ctx.stroke();
      ctx.restore();
    } else if (e.kind === 'spitter') {
      // 喷尸：朝人的方向露出口器
      ctx.save();
      ctx.translate(e.x, e.y);
      ctx.rotate(ang);
      ctx.fillStyle = 'rgba(166,50,38,0.9)';
      ctx.beginPath();
      ctx.arc(e.r * 0.72, 0, Math.max(2, e.r * 0.2), 0, TAU);
      ctx.fill();
      ctx.strokeStyle = 'rgba(28,27,25,0.5)';
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.moveTo(e.r * 0.45, -3); ctx.lineTo(e.r * 1.05, -6);
      ctx.moveTo(e.r * 0.45, 3); ctx.lineTo(e.r * 1.05, 6);
      ctx.stroke();
      ctx.restore();
    } else if (e.kind === 'bomber') {
      // 尸爆：头顶一根引线，朱点一闪一闪
      const k = 0.6 + 0.4 * Math.sin(e.phase * 2.6);
      ctx.save();
      ctx.strokeStyle = 'rgba(28,27,25,0.65)';
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      ctx.moveTo(e.x, e.y - e.r * 0.85);
      ctx.quadraticCurveTo(e.x + 5, e.y - e.r * 1.35, e.x + 1, e.y - e.r * 1.6);
      ctx.stroke();
      ctx.fillStyle = `rgba(166,50,38,${0.5 + 0.5 * k})`;
      ctx.beginPath();
      ctx.arc(e.x + 1, e.y - e.r * 1.65, 2.4 + k, 0, TAU);
      ctx.fill();
      ctx.restore();
    }

    // 精英：朱印标在肩头
    if (e.elite) {
      const bx = e.x + e.r * 0.95, by = e.y - e.r * 0.5;
      ctx.save();
      ctx.fillStyle = CFG.red;
      ctx.fillRect(bx - 8, by - 8, 16, 16);
      ctx.fillStyle = '#F4EFE4';
      ctx.font = `700 11px ${FONT}`;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(e.eliteMark, bx, by + 1);
      ctx.restore();
    }

    // 残血条
    if (!e.boss && e.hp < e.maxHp - 0.01) {
      const bw = Math.max(20, e.r * 1.9);
      const y = e.y - e.r - 11;
      ctx.fillStyle = 'rgba(244,239,228,0.55)';
      ctx.fillRect(e.x - bw / 2, y, bw, 3);
      ctx.fillStyle = CFG.red;
      ctx.fillRect(e.x - bw / 2, y, bw * Math.max(0, e.hp / e.maxHp), 3);
    }
  }

  function drawHud(world) {
    const s = stats(world);
    ctx.save();
    // 顶部纸带，免得怪压到字上
    const grad = ctx.createLinearGradient(0, 0, 0, 118);
    grad.addColorStop(0, 'rgba(244,239,228,0.94)');
    grad.addColorStop(1, 'rgba(244,239,228,0)');
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, W, 118);
    // 气血
    const bw = 210, bh = 9;
    ctx.fillStyle = 'rgba(28,27,25,0.14)';
    ctx.fillRect(26, 30, bw, bh);
    ctx.fillStyle = CFG.red;
    ctx.fillRect(26, 30, bw * Math.max(0, s.hp / s.maxHp), bh);
    ctx.strokeStyle = 'rgba(28,27,25,0.5)';
    ctx.lineWidth = 1;
    ctx.strokeRect(26, 30, bw, bh);

    // 护盾：薄薄一条压在气血下面
    if (s.shieldMax > 0) {
      ctx.fillStyle = 'rgba(28,27,25,0.10)';
      ctx.fillRect(26, 43, bw, 3);
      ctx.fillStyle = 'rgba(63,91,82,0.85)';
      ctx.fillRect(26, 43, bw * Math.min(1, s.shield / s.shieldMax), 3);
    }

    ctx.font = `13px ${FONT}`;
    ctx.fillStyle = 'rgba(28,27,25,0.75)';
    ctx.textAlign = 'left';
    ctx.fillText(`${s.hp} / ${s.maxHp}`, 26, 58);

    // 波次
    ctx.textAlign = 'right';
    ctx.font = `15px ${FONT}`;
    const waveName = WAVES[s.wave] ? WAVES[s.wave].name : '';
    ctx.fillText(`第 ${s.wave + 1}/${WAVES.length} 波 · ${waveName}`, W - 26, 38);
    ctx.font = `12px ${FONT}`;
    ctx.fillStyle = 'rgba(28,27,25,0.55)';
    ctx.fillText(`斩 ${s.kills} · 攻 ${Math.round(s.dmg)}`, W - 26, 58);

    // 修为
    ctx.textAlign = 'left';
    ctx.fillStyle = 'rgba(28,27,25,0.12)';
    ctx.fillRect(26, 68, bw, 4);
    ctx.fillStyle = 'rgba(28,27,25,0.75)';
    ctx.fillRect(26, 68, bw * Math.min(1, s.xp / s.xpNext), 4);
    ctx.font = `11px ${FONT}`;
    ctx.fillStyle = 'rgba(28,27,25,0.6)';
    ctx.fillText(`境界 ${s.level}`, 26, 86);
    ctx.fillText(`墨钱 ${s.coins} · 枪 ${s.branch.gun} 术 ${s.branch.art} 生 ${s.branch.surv}`, 26, 104);

    // 尸王气血：底部一条长带，避开右上按钮
    const boss = world.enemies.find(e => e.boss);
    if (boss) {
      const y = H - 26;
      ctx.fillStyle = 'rgba(28,27,25,0.16)';
      ctx.fillRect(26, y, W - 52, 7);
      ctx.fillStyle = CFG.red;
      ctx.fillRect(26, y, (W - 52) * Math.max(0, boss.hp / boss.maxHp), 7);
      ctx.strokeStyle = 'rgba(28,27,25,0.55)';
      ctx.lineWidth = 1;
      ctx.strokeRect(26, y, W - 52, 7);
      ctx.font = `11px ${FONT}`;
      ctx.fillStyle = 'rgba(28,27,25,0.6)';
      ctx.textAlign = 'left';
      ctx.fillText('尸王', 26, y - 6);
    }
    ctx.restore();
  }

  function drawStick(stick) {
    if (!stick || !stick.active) return;
    ctx.save();
    ctx.strokeStyle = 'rgba(28,27,25,0.18)';
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.arc(stick.x, stick.y, 46, 0, Math.PI * 2);
    ctx.stroke();
    ctx.fillStyle = 'rgba(28,27,25,0.55)';
    ctx.beginPath();
    ctx.arc(stick.x + stick.dx * 46, stick.y + stick.dy * 46, 15, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
  }

  function drawButton(r, label, on) {
    ctx.save();
    ctx.fillStyle = on ? 'rgba(28,27,25,0.86)' : 'rgba(244,239,228,0.86)';
    ctx.fillRect(r.x, r.y, r.w, r.h);
    ctx.strokeStyle = 'rgba(28,27,25,0.65)';
    ctx.lineWidth = 1;
    ctx.strokeRect(r.x, r.y, r.w, r.h);
    ctx.fillStyle = on ? '#F4EFE4' : 'rgba(28,27,25,0.78)';
    ctx.font = `13px ${FONT}`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(label, r.x + r.w / 2, r.y + r.h / 2 + 1);
    ctx.restore();
  }

  function drawControls(mode) {
    const r = modeRects(mode);
    if (r.zero) drawButton(r.zero, '归零', false);
    drawButton(r.mode, '感应', mode === 'tilt');
  }

  // 底部小圆盘：显示当前感应输入的方向与力度，方便自检有没有反
  function drawTiltPad(vec) {
    const cx = W / 2, cy = H - 72;
    ctx.save();
    ctx.strokeStyle = 'rgba(28,27,25,0.14)';
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.arc(cx, cy, 28, 0, Math.PI * 2);
    ctx.stroke();
    ctx.strokeStyle = 'rgba(28,27,25,0.08)';
    ctx.beginPath();
    ctx.moveTo(cx - 34, cy); ctx.lineTo(cx + 34, cy);
    ctx.moveTo(cx, cy - 34); ctx.lineTo(cx, cy + 34);
    ctx.stroke();
    ctx.fillStyle = 'rgba(166,50,38,0.75)';
    ctx.beginPath();
    ctx.arc(cx + vec.x * 24, cy + vec.y * 24, 6, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
  }

  function drawNotice(notice) {
    if (!notice || notice.t <= 0) return;
    ctx.save();
    ctx.globalAlpha = Math.min(1, notice.t * 2.2);
    ctx.font = `13px ${FONT}`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    const w = ctx.measureText(notice.text).width + 34;
    ctx.fillStyle = 'rgba(28,27,25,0.86)';
    ctx.fillRect(W / 2 - w / 2, H - 172, w, 34);
    ctx.fillStyle = '#F4EFE4';
    ctx.fillText(notice.text, W / 2, H - 155);
    ctx.restore();
  }

  function drawCards(world) {
    ctx.save();
    ctx.textAlign = 'center';
    ctx.fillStyle = '#F4EFE4';
    ctx.font = `20px ${FONT}`;
    ctx.fillText('择一法 · 破此劫', W / 2, H * 0.22);
    ctx.font = `12px ${FONT}`;
    ctx.fillStyle = 'rgba(244,239,228,0.6)';
    ctx.fillText(`境界 ${world.level} · 枪 ${world.branch.gun} 术 ${world.branch.art} 生 ${world.branch.surv}`, W / 2, H * 0.22 + 24);

    const rects = cardRects();
    world.choices.forEach((u, i) => {
      const r = rects[i];
      const lv = world.upgrades[u.id] || 0;
      const br = BRANCH[u.branch] || BRANCH.gun;
      const nextFocus = (world.branch[u.branch] || 0) + 1;
      ctx.save();
      ctx.translate(r.x, r.y);
      // 卡片
      ctx.fillStyle = 'rgba(244,239,228,0.96)';
      ctx.fillRect(0, 0, r.w, r.h);
      ctx.strokeStyle = 'rgba(28,27,25,0.75)';
      ctx.lineWidth = 1.2;
      ctx.strokeRect(0, 0, r.w, r.h);
      // 朱印（序号）
      ctx.fillStyle = CFG.red;
      ctx.fillRect(12, 14, 26, 26);
      ctx.fillStyle = '#F4EFE4';
      ctx.font = `700 15px ${FONT}`;
      ctx.textAlign = 'center';
      ctx.fillText(['壹', '贰', '叁'][i], 25, 33);
      // 名称与描述
      ctx.textAlign = 'left';
      ctx.fillStyle = CFG.ink;
      ctx.font = `700 24px ${FONT}`;
      ctx.fillText(u.name, 54, 40);
      ctx.font = `14px ${FONT}`;
      ctx.fillStyle = 'rgba(28,27,25,0.7)';
      ctx.fillText(u.desc, 54, 70);
      // 分支角标
      ctx.fillStyle = br.color;
      ctx.fillRect(r.w - 44, 14, 28, 22);
      ctx.fillStyle = '#F4EFE4';
      ctx.font = `700 13px ${FONT}`;
      ctx.textAlign = 'center';
      ctx.fillText(br.name, r.w - 30, 30);
      // 等级点
      for (let k = 0; k < u.max; k++) {
        ctx.beginPath();
        ctx.arc(54 + k * 15, 94, 3.4, 0, Math.PI * 2);
        ctx.fillStyle = k < lv ? CFG.red : 'rgba(28,27,25,0.18)';
        ctx.fill();
      }
      // 同线三级触发专注加成，提示一下值得不值得押
      if (nextFocus % 3 === 0) {
        ctx.textAlign = 'right';
        ctx.fillStyle = CFG.red;
        ctx.font = `12px ${FONT}`;
        ctx.fillText('专注加成', r.w - 16, 98);
      }
      ctx.restore();
    });
    ctx.restore();
  }

  function drawEnd(world, meta) {
    ctx.save();
    ctx.textAlign = 'center';
    const win = world.status === 'win';
    ctx.fillStyle = '#F4EFE4';
    ctx.font = `700 52px ${FONT}`;
    ctx.fillText(win ? '尸潮已退' : '墨尽人亡', W / 2, H * 0.36);
    ctx.font = `16px ${FONT}`;
    ctx.fillStyle = 'rgba(244,239,228,0.75)';
    ctx.fillText(`斩敌 ${world.kills} · 境界 ${world.level} · 第 ${world.wave + 1}/${WAVES.length} 波`, W / 2, H * 0.36 + 50);
    ctx.font = `17px ${FONT}`;
    ctx.fillStyle = CFG.red;
    ctx.fillText(`本局墨钱 +${world.coins}`, W / 2, H * 0.36 + 92);
    ctx.font = `12px ${FONT}`;
    ctx.fillStyle = 'rgba(244,239,228,0.55)';
    ctx.fillText(meta ? `共 ${meta.coins} · 回标题页可买天赋` : '', W / 2, H * 0.36 + 120);
    ctx.font = `13px ${FONT}`;
    ctx.fillStyle = 'rgba(244,239,228,0.45)';
    ctx.fillText('一关五波 · 阵亡或通关都从第一波重开', W / 2, H * 0.36 + 150);

    // 两个去处做成按钮，别让玩家只剩「立刻重开」一条路，否则买了天赋也回不去
    const er = endRects();
    const labels = ['再来一局', '回标题修行'];
    er.forEach((r, i) => {
      ctx.fillStyle = i === 0 ? 'rgba(244,239,228,0.92)' : 'rgba(244,239,228,0.10)';
      ctx.fillRect(r.x, r.y, r.w, r.h);
      ctx.strokeStyle = 'rgba(244,239,228,0.7)';
      ctx.lineWidth = 1;
      ctx.strokeRect(r.x, r.y, r.w, r.h);
      ctx.fillStyle = i === 0 ? CFG.ink : 'rgba(244,239,228,0.85)';
      ctx.font = `15px ${FONT}`;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(labels[i], r.x + r.w / 2, r.y + r.h / 2 + 1);
    });
    ctx.restore();
  }

  function drawTalentRow(r, t, meta) {
    const coins = (meta && meta.coins) || 0;
    const lv = (meta && meta[t.id]) || 0;
    const maxed = lv >= t.max;
    const cost = talentCost(lv);
    const can = !maxed && coins >= cost;

    ctx.save();
    ctx.fillStyle = 'rgba(244,239,228,0.7)';
    ctx.fillRect(r.x, r.y, r.w, r.h);
    ctx.strokeStyle = maxed ? 'rgba(28,27,25,0.25)' : can ? 'rgba(28,27,25,0.6)' : 'rgba(28,27,25,0.22)';
    ctx.lineWidth = 1;
    ctx.strokeRect(r.x, r.y, r.w, r.h);

    ctx.textAlign = 'left';
    ctx.textBaseline = 'alphabetic';
    ctx.fillStyle = maxed ? 'rgba(28,27,25,0.4)' : CFG.ink;
    ctx.font = `700 17px ${FONT}`;
    ctx.fillText(t.name, r.x + 14, r.y + 21);
    ctx.font = `11px ${FONT}`;
    ctx.fillStyle = 'rgba(28,27,25,0.5)';
    ctx.fillText(t.desc, r.x + 14, r.y + 37);

    // 等级点
    const dotR = r.x + r.w - 100;
    for (let k = 0; k < t.max; k++) {
      ctx.beginPath();
      ctx.arc(dotR - (t.max - 1 - k) * 8, r.y + 30, 2.4, 0, TAU);
      ctx.fillStyle = k < lv ? CFG.red : 'rgba(28,27,25,0.16)';
      ctx.fill();
    }

    // 价格印
    const bx = r.x + r.w - 42;
    ctx.fillStyle = maxed ? 'rgba(28,27,25,0.12)' : can ? CFG.red : 'rgba(28,27,25,0.16)';
    ctx.fillRect(bx - 22, r.y + 11, 44, 24);
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillStyle = maxed ? 'rgba(28,27,25,0.4)' : can ? '#F4EFE4' : 'rgba(28,27,25,0.45)';
    ctx.font = `12px ${FONT}`;
    ctx.fillText(maxed ? '已满' : String(cost), bx, r.y + 24);
    ctx.restore();
  }

  function drawTitle(t, meta) {
    ctx.save();
    ctx.textAlign = 'center';
    ctx.fillStyle = CFG.ink;
    ctx.font = `700 64px ${FONT}`;
    ctx.fillText('尸潮墨影', W / 2, H * 0.235);
    ctx.strokeStyle = 'rgba(28,27,25,0.5)';
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(W / 2 - 120, H * 0.235 + 32);
    ctx.quadraticCurveTo(W / 2, H * 0.235 + 44, W / 2 + 120, H * 0.235 + 32);
    ctx.stroke();
    ctx.font = `15px ${FONT}`;
    ctx.fillStyle = 'rgba(28,27,25,0.65)';
    ctx.fillText('一杆枪 · 一叠纸 · 一场尸潮', W / 2, H * 0.235 + 74);
    ctx.font = `13px ${FONT}`;
    ctx.fillStyle = 'rgba(28,27,25,0.45)';
    ctx.fillText('自动开火 · 摇杆走位，也可开右上角「感应」倾斜手机', W / 2, H * 0.235 + 108);

    // 局外修习：三条天赋，点整行购买
    const rows = metaRects();
    ctx.textAlign = 'left';
    ctx.font = `13px ${FONT}`;
    ctx.fillStyle = 'rgba(28,27,25,0.55)';
    ctx.fillText('局外修习', rows[0].x, rows[0].y - 14);
    ctx.textAlign = 'right';
    ctx.fillStyle = CFG.red;
    ctx.font = `700 15px ${FONT}`;
    ctx.fillText(`墨钱 ${meta ? meta.coins : 0}`, rows[0].x + rows[0].w, rows[0].y - 12);
    for (let i = 0; i < TALENTS.length; i++) drawTalentRow(rows[i], TALENTS[i], meta);

    // 开战提示
    ctx.textAlign = 'center';
    ctx.font = `700 22px ${FONT}`;
    ctx.fillStyle = `rgba(166,50,38,${0.6 + Math.sin(t * 2) * 0.3})`;
    ctx.fillText('轻触开战', W / 2, H * 0.79);
    ctx.font = `11px ${FONT}`;
    ctx.fillStyle = 'rgba(28,27,25,0.38)';
    ctx.fillText('墨钱在通关或阵亡时入账 · 天赋永久生效', W / 2, H * 0.79 + 26);
    ctx.restore();
  }

  function draw(world, dt, opts) {
    if (!paper) paper = paperTexture();
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cw, ch);
    // 画幅外也铺纸（2026-11-11 用户报"全屏后左右还有黑区"）：屏幕比画幅更高/更宽时，
    // 余量用同一张纸纹铺满，不再露深色底；纸纹是噪声，拉伸看不出接缝。
    ctx.fillStyle = CFG.paper;
    ctx.fillRect(0, 0, cw, ch);

    ctx.save();
    ctx.translate(ox, oy);
    ctx.scale(scale, scale);
    ctx.drawImage(paper, -ox / scale, -oy / scale, cw / scale, ch / scale);
    ctx.beginPath();
    ctx.rect(0, 0, W, H);
    ctx.clip();

    const sh = shake > 0 ? shake : 0;
    ctx.translate((Math.random() - 0.5) * sh, (Math.random() - 0.5) * sh);

    if (world.status === 'title') {
      drawControls(opts.mode || 'stick');
      drawTitle(opts.now, opts.meta);
      drawNotice(opts.notice);
      ctx.restore();
      return;
    }

    consume(world);
    stepFx(dt);

    const p = world.player;

    // 惊墨/尸爆的冲击波：从里往外散的一圈墨
    for (const s of world.pulses) {
      const k = Math.max(0, Math.min(1, s.t * 2));
      ctx.strokeStyle = s.dark ? `rgba(166,50,38,${0.45 * k})` : `rgba(28,27,25,${0.4 * k})`;
      ctx.lineWidth = 1.5 + 3.5 * k;
      ctx.beginPath();
      ctx.arc(s.x, s.y, s.r, 0, TAU);
      ctx.stroke();
    }

    // 墨点（经验）
    for (const g of world.gems) {
      ctx.fillStyle = 'rgba(28,27,25,0.55)';
      ctx.beginPath();
      ctx.arc(g.x, g.y, 4.2, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = 'rgba(166,50,38,0.35)';
      ctx.beginPath();
      ctx.arc(g.x + 1.2, g.y - 1.2, 1.8, 0, Math.PI * 2);
      ctx.fill();
    }

    // 敌人
    for (const e of world.enemies) drawEnemy(e, p);

    // 连笔的跳射痕
    ctx.lineCap = 'round';
    for (const l of lashes) {
      const a = Math.max(0, l.life / 0.18);
      ctx.strokeStyle = `rgba(166,50,38,${0.55 * a})`;
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      ctx.moveTo(l.x, l.y);
      ctx.lineTo(l.x2, l.y2);
      ctx.stroke();
    }

    // 子弹
    ctx.strokeStyle = 'rgba(28,27,25,0.85)';
    for (const b of world.bullets) {
      ctx.lineWidth = b.r * 1.5;
      ctx.beginPath();
      ctx.moveTo(b.x - b.vx * 0.012, b.y - b.vy * 0.012);
      ctx.lineTo(b.x, b.y);
      ctx.stroke();
    }

    // 敌方弹丸（尸液）：墨滴包朱心
    for (const b of world.enemyBullets) {
      ctx.fillStyle = 'rgba(28,27,25,0.8)';
      ctx.beginPath();
      ctx.arc(b.x, b.y, b.r, 0, TAU);
      ctx.fill();
      ctx.fillStyle = 'rgba(166,50,38,0.85)';
      ctx.beginPath();
      ctx.arc(b.x, b.y, b.r * 0.45, 0, TAU);
      ctx.fill();
    }

    // 墨环：绕人一圈的珠子
    if (p.orbit > 0) {
      for (let k = 0; k < p.orbit; k++) {
        const a = world.orbitAngle + (k / p.orbit) * TAU;
        const ox2 = p.x + Math.cos(a) * 62, oy2 = p.y + Math.sin(a) * 62;
        ctx.fillStyle = 'rgba(28,27,25,0.72)';
        ctx.beginPath();
        ctx.arc(ox2, oy2, 6, 0, TAU);
        ctx.fill();
        ctx.fillStyle = 'rgba(166,50,38,0.6)';
        ctx.beginPath();
        ctx.arc(ox2 + 1.5, oy2 - 1.5, 2.2, 0, TAU);
        ctx.fill();
      }
    }

    // 玩家
    ctx.save();
    ctx.translate(p.x, p.y);
    ctx.rotate(p.face);
    ctx.fillStyle = 'rgba(28,27,25,0.92)';
    ctx.beginPath();
    ctx.arc(0, 0, p.r, 0, Math.PI * 2);
    ctx.fill();
    // 枪
    ctx.strokeStyle = 'rgba(28,27,25,0.9)';
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.moveTo(p.r - 2, 0);
    ctx.lineTo(p.r + 12, 0);
    ctx.stroke();
    ctx.restore();
    // 朱红命点
    ctx.fillStyle = CFG.red;
    ctx.beginPath();
    ctx.arc(p.x, p.y, 3, 0, Math.PI * 2);
    ctx.fill();
    // 护盾环
    if (p.shield > 0) {
      const k = p.shieldMax > 0 ? p.shield / p.shieldMax : 0;
      ctx.strokeStyle = `rgba(63,91,82,${0.25 + 0.45 * k})`;
      ctx.lineWidth = 2.4;
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.r + 9, 0, TAU);
      ctx.stroke();
    }
    if (p.invuln > 0) {
      ctx.strokeStyle = `rgba(166,50,38,${0.25 + 0.35 * p.invuln})`;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.r + 8 + (1 - p.invuln) * 8, 0, Math.PI * 2);
      ctx.stroke();
    }

    // 溅墨
    for (const f of fx) {
      ctx.globalAlpha = Math.max(0, f.life / f.max);
      ctx.fillStyle = CFG.ink;
      ctx.beginPath();
      ctx.arc(f.x, f.y, f.r, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.globalAlpha = 1;

    // 伤害数字
    ctx.textAlign = 'center';
    for (const f of floats) {
      ctx.globalAlpha = Math.min(1, f.life * 2.2);
      ctx.fillStyle = f.crit ? CFG.red : 'rgba(28,27,25,0.85)';
      ctx.font = `${f.crit ? 700 : 500} ${f.crit ? 20 : 15}px ${FONT}`;
      ctx.fillText(f.text, f.x, f.y);
    }
    ctx.globalAlpha = 1;

    // 受击红晕
    if (hurtT > 0) {
      ctx.fillStyle = `rgba(166,50,38,${hurtT * 0.16})`;
      ctx.fillRect(0, 0, W, H);
    }

    drawHud(world);
    drawStick(opts.stick);
    if (world.status === 'playing') {
      drawControls(opts.mode || 'stick');
      if (opts.mode === 'tilt') drawTiltPad(opts.tiltVec || { x: 0, y: 0 });
    }
    drawNotice(opts.notice);

    if (banner) {
      banner.t -= dt;
      if (banner.t <= 0) banner = null;
      else {
        ctx.globalAlpha = Math.min(1, banner.t * 1.5);
        ctx.textAlign = 'center';
        ctx.fillStyle = CFG.red;
        ctx.font = `700 30px ${FONT}`;
        ctx.fillText(banner.text, W / 2, 180);
        ctx.globalAlpha = 1;
      }
    }

    const modal = world.status === 'levelup' ? 'cards'
      : (world.status === 'dead' || world.status === 'win') ? 'end' : null;

    ctx.restore();

    // 弹层：遮罩画在画布坐标（不是画幅坐标），整屏盖死——画幅等比缩放后左右/上下会剩一条纸边，
    // 只在 W×H 里铺遮罩就会露白，看着像「浮框背景没铺满全屏」。HUD 也一起压暗，不再透亮。
    if (modal) {
      ctx.fillStyle = modal === 'cards' ? 'rgba(20,18,16,0.42)' : 'rgba(20,18,16,0.5)';
      ctx.fillRect(0, 0, cw, ch);
      ctx.save();
      ctx.translate(ox, oy);
      ctx.scale(scale, scale);
      ctx.beginPath();
      ctx.rect(0, 0, W, H);
      ctx.clip();
      if (modal === 'cards') drawCards(world);
      else drawEnd(world, opts.meta);
      ctx.restore();
    }
  }

  return { resize, draw, toLogical, get scale() { return scale; }, get offset() { return { ox, oy }; } };
}
