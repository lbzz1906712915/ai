// 纯逻辑层：不碰 DOM，可直接在 node 里跑测试。
import { CFG, WAVES, ENEMY, ELITES, UPGRADES } from './config.js';

const TAU = Math.PI * 2;

export function mulberry32(seed) {
  let a = seed >>> 0;
  return function () {
    a = (a + 0x6D2B79F5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const clamp = (v, a, b) => (v < a ? a : v > b ? b : v);

export function createWorld(seed = 1, meta = {}) {
  const rng = mulberry32(seed);
  const b = CFG.player;
  const g = CFG.gun;
  const power = 1 + 0.04 * (meta.power || 0);
  const player = {
    x: CFG.world.w / 2,
    y: CFG.world.h * 0.66,
    r: b.r,
    hp: b.maxHp + 8 * (meta.vigor || 0),
    maxHp: b.maxHp + 8 * (meta.vigor || 0),
    speed: b.speed * (1 + 0.02 * (meta.swift || 0)),
    atk: b.atk * power,
    gunAtk: b.gunAtk * power,
    coef: b.coef,
    regen: b.regen,
    pickup: b.pickup,
    invuln: 0,
    skin: b.zones.skin,
    research: b.zones.research,
    gem: b.zones.gem,
    interval: g.interval,
    bulletSpeed: g.bulletSpeed,
    bulletR: g.bulletR,
    bullets: g.bullets,
    pierce: g.pierce,
    critBase: g.critBase,
    critExtra: g.critExtra,
    critMult: g.critMult,
    bonusDmg: g.bonusDmg,
    // 术类与生存类词条
    slowOnHit: 0,
    chain: 0,
    splash: 0,
    orbit: 0,
    nova: 0,
    shield: 0,
    shieldMax: 0,
    shieldRegen: 0,
    face: 0,
    moving: 0,
  };
  return {
    seed,
    rng,
    t: 0,
    status: 'playing',
    wave: 0,
    waveT: 0,
    waveGap: 0,
    spawnAcc: 0,
    bossSpawned: false,
    bossPhase: 0,
    bossDead: false,
    kills: 0,
    coins: 0,
    level: 1,
    xp: 0,
    xpNext: CFG.xp.first,
    upgrades: {},
    branch: { gun: 0, art: 0, surv: 0 },
    choices: [],
    player,
    enemies: [],
    bullets: [],
    enemyBullets: [],
    pulses: [],
    gems: [],
    events: [],
    fireCd: 0,
    novaCd: 6,
    orbitAngle: 0,
    hitFlash: 0,
  };
}

// 复合暴击：实际 = 基础 + (1 - 基础) × 附加
export function critChance(p) {
  return p.critBase + (1 - p.critBase) * p.critExtra;
}

// 距离系数 0.9~1.1：贴脸最狠，远端最软
export function distanceFactor(dist) {
  const d = CFG.distance;
  return clamp(d.near - (dist / d.span) * (d.near - d.far), d.far, d.near);
}

// 分支专注：同一条线每 3 级给一次加成（枪=总伤、术=技能强度、生=减伤）
export function branchBonus(w, key) {
  const lv = w.branch[key] || 0;
  return 1 + CFG.focus[key] * Math.floor(lv / 3);
}

export function shotDamage(p, dist, w) {
  const base = p.coef * (p.atk + p.gunAtk) * (1 + p.skin) * (1 + p.research) * (1 + p.gem) * (1 + p.bonusDmg);
  const gun = w ? branchBonus(w, 'gun') : 1;
  return base * distanceFactor(dist) * gun;
}

function spawnEnemy(w) {
  const wave = WAVES[w.wave];
  if (!wave) return;
  const pool = [];
  for (const k in wave.mix) for (let i = 0; i < wave.mix[k]; i++) pool.push(k);
  const kind = pool[Math.floor(w.rng() * pool.length)] || 'walker';
  const t = ENEMY[kind];
  const side = Math.floor(w.rng() * 4);
  const W = CFG.world.w, H = CFG.world.h;
  const pad = 40;
  let x, y;
  if (side === 0) { x = w.rng() * (W + pad * 2) - pad; y = -pad; }
  else if (side === 1) { x = W + pad; y = w.rng() * (H + pad * 2) - pad; }
  else if (side === 2) { x = w.rng() * (W + pad * 2) - pad; y = H + pad; }
  else { x = -pad; y = w.rng() * (H + pad * 2) - pad; }

  // 精英词缀：一局随机挂一个，数值直接乘在原属性上
  let elite = null;
  if (w.rng() < (wave.elite || 0)) {
    const keys = Object.keys(ELITES);
    elite = keys[Math.floor(w.rng() * keys.length)];
  }
  const m = elite ? ELITES[elite] : { speed: 1, hp: 1, dmg: 1 };

  w.enemies.push({
    kind, x, y,
    r: t.r * (elite ? 1.12 : 1),
    hp: t.hp * wave.hpMul * m.hp,
    maxHp: t.hp * wave.hpMul * m.hp,
    speed: t.speed * wave.speedMul * m.speed * (0.9 + w.rng() * 0.2),
    dmg: t.dmg * m.dmg,
    xp: elite ? t.xp * 2 : t.xp,
    shade: t.shade,
    phase: w.rng() * TAU,
    wobble: 0.85 + w.rng() * 0.3,
    hitCd: 0,
    hurt: 0,
    slowT: 0,
    slow: 0,
    armor: t.armor || 0,
    elite,
    eliteMark: elite ? ELITES[elite].name : '',
    range: t.range || 0,
    shotCd: (t.shotCd || 0) * (0.6 + w.rng() * 0.8),
    shotDmg: t.shotDmg || 0,
    shotSpeed: t.shotSpeed || 0,
    blastR: t.blastR || 0,
  });
}

function spawnBoss(w) {
  const t = ENEMY.boss;
  const wave = WAVES[w.wave];
  w.enemies.push({
    kind: 'boss', x: CFG.world.w / 2, y: -60,
    r: t.r, hp: t.hp * (wave.hpMul / 6.4), maxHp: t.hp * (wave.hpMul / 6.4),
    speed: t.speed, dmg: t.dmg, xp: t.xp, shade: t.shade,
    phase: 0, wobble: 1, hitCd: 0, hurt: 0, slowT: 0, slow: 0, armor: 0,
    elite: null, eliteMark: '', range: 0, shotCd: 0, shotDmg: 0, shotSpeed: 0, blastR: 0,
    boss: true,
  });
}

function addCoins(w, n) {
  w.coins += n;
}

function hurtPlayer(w, dmg) {
  const p = w.player;
  if (p.invuln > 0) return;
  let d = dmg * (1 / branchBonus(w, 'surv'));
  if (p.shield > 0) {
    const absorb = Math.min(p.shield, d);
    p.shield -= absorb;
    d -= absorb;
    if (d <= 0.01) {
      p.invuln = 0.35;
      w.hitFlash = 1;
      w.events.push({ type: 'guard', x: p.x, y: p.y });
      return;
    }
  }
  p.hp -= d;
  p.invuln = CFG.player.invuln;
  w.hitFlash = 1;
  w.events.push({ type: 'hurt', x: p.x, y: p.y });
  if (p.hp <= 0) { p.hp = 0; w.status = 'dead'; }
}

// 对一只敌人结算伤害：护甲、迟滞、击杀分裂与溅射、经验与墨钱都在这里
function damageEnemy(w, e, dmg, crit, atx, aty) {
  const art = branchBonus(w, 'art');
  const real = dmg * (1 - (e.armor || 0));
  e.hp -= real;
  e.hurt = 1;
  const p = w.player;
  if (p.slowOnHit > 0) {
    e.slow = Math.min(0.7, p.slowOnHit * art);
    e.slowT = 1.4;
  }
  w.events.push({ type: 'hit', x: atx, y: aty, dmg: real, crit, elite: !!e.elite });
  if (e.hp > 0) return false;

  // 击杀：分裂词缀先生小怪
  if (e.elite === 'split' && !e.boss) {
    for (let i = 0; i < 2; i++) {
      const t = ENEMY.runner;
      w.enemies.push({
        kind: 'runner', x: e.x + (i ? 14 : -14), y: e.y,
        r: t.r, hp: e.maxHp * 0.25, maxHp: e.maxHp * 0.25,
        speed: t.speed * 1.2, dmg: t.dmg, xp: 1, shade: t.shade,
        phase: w.rng() * TAU, wobble: 1, hitCd: 0, hurt: 0, slowT: 0, slow: 0,
        armor: 0, elite: null, eliteMark: '', range: 0, shotCd: 0, shotDmg: 0, shotSpeed: 0, blastR: 0,
      });
    }
  }
  const idx = w.enemies.indexOf(e);
  if (idx >= 0) w.enemies.splice(idx, 1);
  if (e.boss) w.bossDead = true;
  w.kills += 1;
  addCoins(w, e.boss ? CFG.meta.bossBonus : e.elite ? CFG.meta.eliteBonus : 1);
  w.gems.push({ x: e.x, y: e.y, v: e.xp });
  w.events.push({ type: 'kill', x: e.x, y: e.y, boss: !!e.boss, elite: !!e.elite });

  // 溅墨：击杀把伤害摊到周围
  if (p.splash > 0) {
    const R = 96;
    for (let i = w.enemies.length - 1; i >= 0; i--) {
      const o = w.enemies[i];
      const dx = o.x - e.x, dy = o.y - e.y;
      if (dx * dx + dy * dy > R * R) continue;
      o.hp -= real * p.splash * art;
      o.hurt = 1;
      w.events.push({ type: 'hit', x: o.x, y: o.y, dmg: real * p.splash * art, crit: false });
      if (o.hp <= 0) {
        w.enemies.splice(i, 1);
        w.kills += 1;
        addCoins(w, 1);
        w.gems.push({ x: o.x, y: o.y, v: o.xp });
        w.events.push({ type: 'kill', x: o.x, y: o.y, boss: !!o.boss, elite: !!o.elite });
      }
    }
  }
  return true;
}

function fire(w) {
  const p = w.player;
  let target = null, best = Infinity;
  for (const e of w.enemies) {
    const dx = e.x - p.x, dy = e.y - p.y;
    const d = dx * dx + dy * dy;
    if (d < best) { best = d; target = e; }
  }
  if (!target) return;
  const dist = Math.sqrt(best);
  const ang = Math.atan2(target.y - p.y, target.x - p.x);
  p.face = ang;
  const n = p.bullets;
  const spread = 0.14;
  for (let i = 0; i < n; i++) {
    const off = n === 1 ? 0 : (i - (n - 1) / 2) * spread;
    const a = ang + off;
    w.bullets.push({
      x: p.x + Math.cos(a) * (p.r + 4),
      y: p.y + Math.sin(a) * (p.r + 4),
      vx: Math.cos(a) * p.bulletSpeed,
      vy: Math.sin(a) * p.bulletSpeed,
      r: p.bulletR,
      dmg: shotDamage(p, dist, w),
      pierce: p.pierce,
      life: 1.6,
      hit: [],
    });
  }
  w.events.push({ type: 'shot', x: p.x + Math.cos(ang) * p.r, y: p.y + Math.sin(ang) * p.r, a: ang });
}

// 连笔：命中后向最近的一只跳射，最多 p.chain 跳
function chainJump(w, from, dmg, jumps) {
  if (jumps <= 0) return;
  let best = null, bd = Infinity;
  for (const e of w.enemies) {
    if (e === from) continue;
    const dx = e.x - from.x, dy = e.y - from.y;
    const d = dx * dx + dy * dy;
    if (d < bd && d < 200 * 200) { bd = d; best = e; }
  }
  if (!best) return;
  w.events.push({ type: 'chain', x: from.x, y: from.y, x2: best.x, y2: best.y });
  damageEnemy(w, best, dmg * 0.6, false, best.x, best.y);
  chainJump(w, best, dmg * 0.6, jumps - 1);
}

function pickChoices(w) {
  const avail = UPGRADES.filter(u => (w.upgrades[u.id] || 0) < u.max);
  const out = [];
  // 三条线各抽一个，让升级真的构成"选流派"而不是全随机
  const branches = ['gun', 'art', 'surv'];
  while (branches.length) {
    const bi = Math.floor(w.rng() * branches.length);
    const b = branches.splice(bi, 1)[0];
    const pool = avail.filter(u => u.branch === b && !out.includes(u));
    if (pool.length) out.push(pool[Math.floor(w.rng() * pool.length)]);
  }
  while (out.length < 3) {
    const pool = avail.filter(u => !out.includes(u));
    if (!pool.length) break;
    out.push(pool[Math.floor(w.rng() * pool.length)]);
  }
  return out.slice(0, 3);
}

export function chooseUpgrade(w, id) {
  const u = UPGRADES.find(x => x.id === id);
  if (!u || w.status !== 'levelup') return false;
  const lv = w.upgrades[id] || 0;
  if (lv >= u.max) return false;
  u.apply(w.player);
  w.upgrades[id] = lv + 1;
  w.branch[u.branch] = (w.branch[u.branch] || 0) + 1;
  w.level += 1;
  w.player.hp = Math.min(w.player.maxHp, w.player.hp + 8);
  w.xp -= w.xpNext;
  w.xpNext = CFG.xp.first + (w.level - 1) * CFG.xp.step;
  w.events.push({ type: 'upgrade', id, branch: u.branch });
  if (w.xp >= w.xpNext) {
    w.choices = pickChoices(w);
    if (!w.choices.length) { w.xp = 0; w.status = 'playing'; }
  } else {
    w.choices = [];
    w.status = 'playing';
  }
  return true;
}

function levelUp(w) {
  const c = pickChoices(w);
  if (!c.length) { w.xp = 0; w.xpNext = CFG.xp.first + (w.level - 1) * CFG.xp.step; return; }
  w.status = 'levelup';
  w.choices = c;
}

export function stats(w) {
  const p = w.player;
  return {
    hp: Math.max(0, Math.ceil(p.hp)),
    maxHp: Math.round(p.maxHp),
    shield: Math.max(0, Math.round(p.shield)),
    shieldMax: Math.round(p.shieldMax),
    level: w.level,
    xp: w.xp,
    xpNext: w.xpNext,
    kills: w.kills,
    coins: w.coins,
    wave: w.wave,
    t: w.t,
    dmg: shotDamage(p, 200, w),
    crit: critChance(p),
    dps: (shotDamage(p, 200, w) * (1 + critChance(p) * (p.critMult - 1))) / p.interval * p.bullets,
    branch: { ...w.branch },
  };
}

export function step(w, dt, input) {
  if (w.status !== 'playing') return;
  dt = Math.min(dt, 1 / 30);
  w.t += dt;
  const p = w.player;
  const W = CFG.world.w, H = CFG.world.h;
  const art = branchBonus(w, 'art');

  // 移动
  let ax = input && input.x || 0, ay = input && input.y || 0;
  const len = Math.hypot(ax, ay);
  if (len > 1) { ax /= len; ay /= len; }
  p.moving = Math.min(1, len);
  p.x = clamp(p.x + ax * p.speed * dt, p.r + 4, W - p.r - 4);
  p.y = clamp(p.y + ay * p.speed * dt, p.r + 4, H - p.r - 4);
  if (len > 0.05) p.face = Math.atan2(ay, ax);

  p.invuln = Math.max(0, p.invuln - dt);
  w.hitFlash = Math.max(0, w.hitFlash - dt * 3);
  if (p.regen > 0) p.hp = Math.min(p.maxHp, p.hp + p.regen * dt);
  if (p.shieldMax > 0) p.shield = Math.min(p.shieldMax, p.shield + p.shieldRegen * dt);

  // 刷怪
  const wave = WAVES[w.wave];
  if (wave) {
    w.waveT += dt;
    if (wave.boss && !w.bossSpawned) { w.bossSpawned = true; spawnBoss(w); }
    if (w.waveT < wave.duration && !w.bossDead) {
      w.spawnAcc += dt * wave.rate;
      while (w.spawnAcc >= 1) {
        w.spawnAcc -= 1;
        if (w.enemies.length < wave.max) spawnEnemy(w);
      }
    }
    if (w.waveT >= wave.duration && w.wave < WAVES.length - 1) {
      w.wave += 1;
      w.waveT = 0;
      w.spawnAcc = 0;
      w.waveGap = CFG.waveGap;
      w.events.push({ type: 'wave', n: w.wave });
    }
  }
  w.waveGap = Math.max(0, w.waveGap - dt);

  // 开火
  w.fireCd -= dt;
  if (w.fireCd <= 0 && w.enemies.length) {
    fire(w);
    w.fireCd = p.interval;
  }

  // 子弹
  for (let i = w.bullets.length - 1; i >= 0; i--) {
    const b = w.bullets[i];
    b.x += b.vx * dt;
    b.y += b.vy * dt;
    b.life -= dt;
    if (b.life <= 0 || b.x < -30 || b.x > W + 30 || b.y < -30 || b.y > H + 30) {
      w.bullets.splice(i, 1);
      continue;
    }
    for (let j = w.enemies.length - 1; j >= 0; j--) {
      const e = w.enemies[j];
      if (!e) continue;
      const dx = e.x - b.x, dy = e.y - b.y;
      if (dx * dx + dy * dy > (e.r + b.r) * (e.r + b.r)) continue;
      if (b.hit.includes(e)) continue;   // 穿透时同一只只打一次
      const crit = w.rng() < critChance(p);
      const dmg = b.dmg * (crit ? p.critMult : 1);
      b.hit.push(e);
      const killed = damageEnemy(w, e, dmg, crit, b.x, b.y);
      if (p.chain > 0) chainJump(w, e, dmg, p.chain);
      if (b.pierce > 0 && !killed) { b.pierce -= 1; }
      else { w.bullets.splice(i, 1); }
      break;
    }
  }

  // 敌人
  for (let i = w.enemies.length - 1; i >= 0; i--) {
    const e = w.enemies[i];
    e.phase += dt * 3;
    e.hurt = Math.max(0, e.hurt - dt * 6);
    e.hitCd = Math.max(0, e.hitCd - dt);
    e.slowT = Math.max(0, e.slowT - dt);
    const slowMul = e.slowT > 0 ? 1 - e.slow : 1;
    const dx = p.x - e.x, dy = p.y - e.y;
    const d = Math.hypot(dx, dy) || 1;
    const ux = dx / d, uy = dy / d;

    if (e.kind === 'spitter' && d < e.range) {
      // 远程：保持距离横向游走，够近了就吐
      const want = e.range * 0.75;
      const push = d < want ? -0.6 : 0.4;
      e.x += (ux * push - uy * 0.7) * e.speed * slowMul * dt;
      e.y += (uy * push + ux * 0.7) * e.speed * slowMul * dt;
      e.shotCd -= dt;
      if (e.shotCd <= 0) {
        e.shotCd = ENEMY.spitter.shotCd;
        w.enemyBullets.push({
          x: e.x, y: e.y, vx: ux * e.shotSpeed, vy: uy * e.shotSpeed,
          r: 4.5, dmg: e.shotDmg, life: 4, kind: 'spit',
        });
        w.events.push({ type: 'spit', x: e.x, y: e.y, a: Math.atan2(dy, dx) });
      }
    } else if (e.kind === 'bomber') {
      // 自爆：贴上来就炸，炸完自己也没了
      const sp = e.speed * 1.25 * slowMul;
      e.x += ux * sp * dt;
      e.y += uy * sp * dt;
      if (d < e.r + p.r + 8) {
        w.events.push({ type: 'blast', x: e.x, y: e.y, r: e.blastR });
        w.pulses.push({ x: e.x, y: e.y, r: 10, max: e.blastR, t: 0.45, dark: true });
        if (d < e.blastR) hurtPlayer(w, e.dmg);
        const idx = w.enemies.indexOf(e);
        if (idx >= 0) w.enemies.splice(idx, 1);
        if (w.status !== 'playing') return;
        continue;
      }
    } else {
      const sp = e.speed * slowMul;
      e.x += ux * sp * dt;
      e.y += uy * sp * dt;
    }

    // 尸王分段：掉到 60%/30% 各叫一波小弟并提速
    if (e.boss) {
      const frac = e.hp / e.maxHp;
      if (w.bossPhase === 0 && frac < 0.6) {
        w.bossPhase = 1;
        e.speed *= 1.2;
        w.events.push({ type: 'roar', x: e.x, y: e.y });
        for (let k = 0; k < 3; k++) {
          const t = ENEMY.runner;
          w.enemies.push({
            kind: 'runner', x: e.x + (k - 1) * 26, y: e.y + 20,
            r: t.r, hp: t.hp * 3, maxHp: t.hp * 3, speed: t.speed, dmg: t.dmg, xp: 1,
            shade: t.shade, phase: w.rng() * TAU, wobble: 1, hitCd: 0, hurt: 0, slowT: 0, slow: 0,
            armor: 0, elite: null, eliteMark: '', range: 0, shotCd: 0, shotDmg: 0, shotSpeed: 0, blastR: 0,
          });
        }
      } else if (w.bossPhase === 1 && frac < 0.3) {
        w.bossPhase = 2;
        e.speed *= 1.2;
        w.events.push({ type: 'roar', x: e.x, y: e.y });
        for (let k = 0; k < 2; k++) {
          const t = ENEMY.brute;
          w.enemies.push({
            kind: 'brute', x: e.x + (k ? 34 : -34), y: e.y + 24,
            r: t.r, hp: t.hp * 4, maxHp: t.hp * 4, speed: t.speed, dmg: t.dmg, xp: 3,
            shade: t.shade, phase: w.rng() * TAU, wobble: 1, hitCd: 0, hurt: 0, slowT: 0, slow: 0,
            armor: 0, elite: null, eliteMark: '', range: 0, shotCd: 0, shotDmg: 0, shotSpeed: 0, blastR: 0,
          });
        }
      }
    }

    if (d < e.r + p.r && e.hitCd <= 0) {
      hurtPlayer(w, e.dmg);
      if (w.status !== 'playing') return;
      e.hitCd = 0.9;
    }
  }

  // 敌方弹丸
  for (let i = w.enemyBullets.length - 1; i >= 0; i--) {
    const b = w.enemyBullets[i];
    b.x += b.vx * dt;
    b.y += b.vy * dt;
    b.life -= dt;
    if (b.life <= 0 || b.x < -40 || b.x > W + 40 || b.y < -40 || b.y > H + 40) {
      w.enemyBullets.splice(i, 1);
      continue;
    }
    const dx = p.x - b.x, dy = p.y - b.y;
    if (dx * dx + dy * dy < (p.r + b.r) * (p.r + b.r)) {
      w.enemyBullets.splice(i, 1);
      hurtPlayer(w, b.dmg);
      if (w.status !== 'playing') return;
    }
  }

  // 墨环：绕着人转的珠子持续绞杀
  w.orbitAngle += dt * 2.1;
  if (p.orbit > 0) {
    const n = p.orbit;
    for (let k = 0; k < n; k++) {
      const a = w.orbitAngle + (k / n) * TAU;
      const ox = p.x + Math.cos(a) * 62, oy = p.y + Math.sin(a) * 62;
      for (let j = w.enemies.length - 1; j >= 0; j--) {
        const e = w.enemies[j];
        if (!e) continue;
        const dx = e.x - ox, dy = e.y - oy;
        if (dx * dx + dy * dy > (e.r + 9) * (e.r + 9)) continue;
        damageEnemy(w, e, shotDamage(p, 120, w) * 0.9 * art * dt * 3, false, ox, oy);
      }
    }
  }

  // 惊墨：定时震波
  w.novaCd -= dt;
  if (p.nova > 0 && w.novaCd <= 0) {
    w.novaCd = 6;
    const R = 150 + p.nova * 12;
    w.pulses.push({ x: p.x, y: p.y, r: 20, max: R, t: 0.6 });
    w.events.push({ type: 'nova', x: p.x, y: p.y, r: R });
    for (let j = w.enemies.length - 1; j >= 0; j--) {
      const e = w.enemies[j];
      if (!e) continue;
      const dx = e.x - p.x, dy = e.y - p.y;
      if (dx * dx + dy * dy > R * R) continue;
      damageEnemy(w, e, shotDamage(p, 160, w) * 1.1 * p.nova * art, false, e.x, e.y);
    }
  }

  // 冲击波视觉（逻辑无害，只给渲染读）
  for (let i = w.pulses.length - 1; i >= 0; i--) {
    const s = w.pulses[i];
    s.t -= dt;
    s.r += (s.max - s.r) * Math.min(1, dt * 6);
    if (s.t <= 0) w.pulses.splice(i, 1);
  }

  // 墨点（经验）
  for (let i = w.gems.length - 1; i >= 0; i--) {
    const g = w.gems[i];
    const dx = p.x - g.x, dy = p.y - g.y;
    const d = Math.hypot(dx, dy) || 1;
    if (d < p.pickup) {
      const sp = 260 + (1 - d / p.pickup) * 300;
      g.x += (dx / d) * sp * dt;
      g.y += (dy / d) * sp * dt;
    }
    if (d < 14) {
      w.gems.splice(i, 1);
      w.xp += g.v;
      w.events.push({ type: 'xp', x: p.x, y: p.y });
    }
  }

  if (w.xp >= w.xpNext && w.status === 'playing') levelUp(w);

  if (w.wave >= WAVES.length - 1 && w.bossDead && !w.enemies.length) {
    if (w.status === 'playing') {
      w.coins += CFG.meta.winBonus + CFG.meta.waveBonus * WAVES.length;
      w.status = 'win';
    }
  }
}
