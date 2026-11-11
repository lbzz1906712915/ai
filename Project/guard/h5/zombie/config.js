// 《尸潮墨影》数值表：改这里不动逻辑。
// 伤害口径沿用玩家实测公式：枪伤 = 系数 × (人物攻击 + 枪械攻击) × 各乘区 × 距离系数。

export const CFG = {
  world: { w: 540, h: 1170 },
  paper: '#F4EFE4',
  ink: '#1C1B19',
  red: '#A63226',
  player: {
    r: 13,
    speed: 205,
    atk: 115,
    gunAtk: 18,
    coef: 0.24,
    maxHp: 230,
    regen: 0.3,
    pickup: 70,
    invuln: 0.7,
    // 乘区（各占一个，互不相加）
    zones: { skin: 0.10, research: 0.15, gem: 0.05 },
  },
  gun: {
    interval: 0.36,
    bulletSpeed: 640,
    bulletR: 3.2,
    bullets: 1,
    pierce: 0,
    critBase: 0.05,   // 面板基础暴击率
    critExtra: 0,     // 词条附加，按复合公式折算
    critMult: 1.25,   // 基础暴击倍率 125%
    bonusDmg: 0,      // 局内词条乘区
  },
  distance: { near: 1.1, far: 0.9, span: 1400 },
  xp: { first: 8, step: 6, gemAttract: 220, gemR: 5 },
  waveGap: 1.6,
  // 分支专注：同一条线每 3 级给一次额外加成（见 sim.js branchBonus）
  focus: { gun: 0.06, art: 0.10, surv: 0.02 },
  // 局外成长：墨钱与三条天赋
  meta: { startCoins: 0, winBonus: 60, waveBonus: 10, eliteBonus: 4, bossBonus: 40 },
};

// 五波：duration 秒内按 rate 只/秒刷怪，max 是同屏上限；hpMul 是整波血量倍数。
// mix 是各型的抽签权重；elite 是这一波出精英的概率。
export const WAVES = [
  { name: '尸潮初现', duration: 20, rate: 2.2, max: 12, hpMul: 1.0, speedMul: 1.00, elite: 0.00, mix: { walker: 8, runner: 2 } },
  { name: '快步者',   duration: 22, rate: 2.6, max: 16, hpMul: 1.75, speedMul: 1.06, elite: 0.06, mix: { walker: 5, runner: 5, spitter: 1 } },
  { name: '铁皮',     duration: 24, rate: 2.6, max: 20, hpMul: 2.4, speedMul: 1.10, elite: 0.10, mix: { walker: 4, runner: 3, brute: 3, shield: 2 } },
  { name: '围城',     duration: 26, rate: 3.0, max: 26, hpMul: 3.4, speedMul: 1.14, elite: 0.14, mix: { walker: 3, runner: 4, brute: 4, spitter: 3, bomber: 2 } },
  { name: '尸王',     duration: 34, rate: 2.4, max: 20, hpMul: 5.2, speedMul: 1.18, elite: 0.16, mix: { walker: 3, runner: 4, brute: 3, shield: 3, spitter: 2 }, boss: true },
];

// 敌人原型。armor 是减伤比例；ranged 类只在射程内开火；bomber 贴脸自爆。
export const ENEMY = {
  walker:  { name: '行尸', hp: 26,  speed: 55, dmg: 8,  xp: 1, r: 12, shade: 0.92 },
  runner:  { name: '快步', hp: 16,  speed: 96, dmg: 6,  xp: 1, r: 9,  shade: 0.76 },
  brute:   { name: '铁皮', hp: 80,  speed: 38, dmg: 14, xp: 3, r: 18, shade: 1.00 },
  spitter: { name: '喷尸', hp: 34,  speed: 42, dmg: 7,  xp: 2, r: 12, shade: 0.88, range: 240, shotCd: 2.4, shotDmg: 10, shotSpeed: 200 },
  bomber:  { name: '尸爆', hp: 30,  speed: 72, dmg: 26, xp: 2, r: 13, shade: 0.94, blastR: 88 },
  shield:  { name: '盾尸', hp: 64,  speed: 44, dmg: 12, xp: 2, r: 15, shade: 1.02, armor: 0.35 },
  boss:    { name: '尸王', hp: 2600, speed: 30, dmg: 22, xp: 30, r: 34, shade: 1.05 },
};

// 精英词缀：一局随机挑一个挂在普通怪身上，数值直接乘在原属性上。
export const ELITES = {
  swift: { name: '疾', speed: 1.35, hp: 1.0,  dmg: 1.0 },
  tough: { name: '厚', speed: 1.0,  hp: 1.85, dmg: 1.0 },
  venom: { name: '毒', speed: 1.0,  hp: 1.1,  dmg: 1.5 },
  split: { name: '裂', speed: 1.0,  hp: 1.2,  dmg: 1.0 },
};

// 局内三选一，按三条线分组；同一条线每 3 级给专注加成（CFG.focus）。
// art 是技能类：寒墨减速、连笔弹射、溅墨爆裂、墨环环绕、惊墨震波。
export const UPGRADES = [
  { id: 'dmg',     branch: 'gun',  name: '淬墨', desc: '枪伤 +18%',           max: 6, apply: p => { p.bonusDmg += 0.18; } },
  { id: 'rate',    branch: 'gun',  name: '快笔', desc: '射速 +12%',           max: 6, apply: p => { p.interval *= 0.88; } },
  { id: 'multi',   branch: 'gun',  name: '分叉', desc: '弹道 +1',             max: 3, apply: p => { p.bullets += 1; } },
  { id: 'pierce',  branch: 'gun',  name: '透纸', desc: '穿透 +1',             max: 3, apply: p => { p.pierce += 1; } },
  { id: 'crit',    branch: 'gun',  name: '点朱', desc: '暴击率 +8%',          max: 5, apply: p => { p.critExtra += 0.08; } },
  { id: 'critdmg', branch: 'gun',  name: '血墨', desc: '暴击伤害 +25%',       max: 5, apply: p => { p.critMult += 0.25; } },
  { id: 'caliber', branch: 'gun',  name: '重弹', desc: '弹速 +15%、弹体更大', max: 4, apply: p => { p.bulletSpeed *= 1.15; p.bulletR += 1.5; } },

  { id: 'frost',   branch: 'art',  name: '寒墨', desc: '命中迟滞 12%（可叠）', max: 3, apply: p => { p.slowOnHit += 0.12; } },
  { id: 'chain',   branch: 'art',  name: '连笔', desc: '命中后跳射一次',      max: 3, apply: p => { p.chain += 1; } },
  { id: 'splash',  branch: 'art',  name: '溅墨', desc: '击杀溅射 45%',        max: 3, apply: p => { p.splash += 0.45; } },
  { id: 'orbit',   branch: 'art',  name: '墨环', desc: '环绕墨珠持续绞杀',    max: 3, apply: p => { p.orbit += 1; } },
  { id: 'nova',    branch: 'art',  name: '惊墨', desc: '每 6 秒震波一圈',     max: 3, apply: p => { p.nova += 1; } },

  { id: 'hp',      branch: 'surv', name: '厚甲', desc: '气血 +30 并回血 30',  max: 5, apply: p => { p.maxHp += 30; p.hp = Math.min(p.maxHp, p.hp + 30); } },
  { id: 'regen',   branch: 'surv', name: '回墨', desc: '每秒回血 +2',         max: 4, apply: p => { p.regen += 2; } },
  { id: 'speed',   branch: 'surv', name: '轻身', desc: '移速 +10%',           max: 5, apply: p => { p.speed *= 1.10; } },
  { id: 'magnet',  branch: 'surv', name: '墨引', desc: '拾取范围 +40%',       max: 4, apply: p => { p.pickup *= 1.4; } },
  { id: 'ward',    branch: 'surv', name: '护身', desc: '护盾 +40，每秒回 4',  max: 4, apply: p => { p.shieldMax += 40; p.shield = p.shieldMax; p.shieldRegen += 4; } },
];

// 局外天赋：花墨钱买，永久生效，上不封顶到 max 级。
export const TALENTS = [
  { id: 'power', name: '磨枪', desc: '人物攻击 +4%', max: 10 },
  { id: 'vigor', name: '壮骨', desc: '气血 +8',      max: 10 },
  { id: 'swift', name: '疾行', desc: '移速 +2%',     max: 10 },
];

export const talentCost = lv => (lv + 1) * 30;
