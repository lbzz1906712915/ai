/**
 * 红果漫剧取数薄壳。
 *
 * 只做一件事：把 openhongguo（Go 核心编译成 wasm）加载一次并常驻，
 * 由守护经 stdin/stdout 逐行收发 JSON——wasm 初始化与匿名设备注册各要几秒到十几秒，
 * 每次请求重新起进程等于把这份开销付满，而手机端更付不起（H5 离线包也不想带 5 MB wasm）。
 *
 * 协议：一行一条 JSON 请求，一行一条 JSON 回复。
 *   请求 {id, op, args}  回复 {id, ok:true, data} / {id, ok:false, error, message}
 * 请求串行处理（同一台匿名的设备并发打上游更容易触发风控），连不上上游就报 transport。
 *
 * 这一层不写任何状态：追更台账、缓存、更新判定都在 Python 侧（guard/manju.py）。
 */
import { createClient, SearchFilter } from 'openhongguo';
import readline from 'node:readline';
import { fileURLToPath } from 'node:url';

// 设备档案跟着这个模块走，不看启动时的工作目录：守护从任何地方拉起都读同一台匿名设备，
// 换一份档案等于重新注册，白吃一次风控。
const PROFILE = process.env.MANJU_PROFILE ||
  fileURLToPath(new URL('./anon.json', import.meta.url));
const TIMEOUT_MS = Number(process.env.MANJU_TIMEOUT_MS || 25000);

let client = null;

async function getClient() {
  if (!client) {
    // 上游偶发 transport failure（同一请求重试即通），默认不重试太脆
    client = await createClient({ profile: PROFILE, timeoutMs: TIMEOUT_MS, retryAttempts: 2 });
  }
  return client;
}

/** 上游不给 status 字段，只用 right_text 说话：「更新至N集」在更、「全N集」已完结。 */
function statusOf(s) {
  if (typeof s.status === 'number') return s.status;
  const text = String(s.right_text || '');
  if (text.startsWith('更新至')) return 0;
  if (text.startsWith('全')) return 1;
  return null;
}

/** 统一成守护要的形状：只留页面用得上的字段，日期/覆盖图的过期字段一律丢掉。
 *  待播日历的条目不回 right_text，`online` 与 `publish_at` 才是判断「还没上线」的依据。 */
function brief(s, extra) {
  return Object.assign({
    id: s.id || s.series_id,
    title: s.title || '',
    episodeCount: s.episode_count || 0,
    status: statusOf(s),
    rightText: s.right_text || '',
    cover: s.cover_url || '',
    seasonIndex: s.season_index || 1,
    albumId: s.related_album_id || '',
    multiSeason: Boolean(s.is_multi_season),
    online: typeof s.online === 'boolean' ? s.online : null,
    publishAt: s.publish_at || '',
    heat: s.heat || '',
  }, extra || {});
}

/**
 * 逐部读详情。
 * 批量接口 `getSeriesBatch` 2026-12-15 起对匿名设备稳定回空（ANONYMOUS_LIMITED），
 * 单部 `getSeries` 正常；SDK 0.4.1 未适配，等上游修复前先逐部打。
 * 单部失败只跳过这一部，别让整批追更检查作废。
 */
async function detailsOf(c, ids) {
  const out = [];
  for (const id of ids) {
    try {
      out.push(await c.getSeries(id));
    } catch (e) { /* 单部拿不到就跳过 */ }
  }
  return out;
}

/** 合集全部季：只有多季剧才值得再打一次上游，单季直接由 series 本身充当。 */
async function seasonsOf(c, series) {
  if (!series.related_album_id) return null;
  const album = await c.seasons(series.id);
  return {
    albumId: album.id,
    title: album.title || '',
    seasons: (album.seasons || []).map((x) => ({
      index: x.index || 1,
      seriesId: x.series_id,
      title: x.title || '',
      episodeCount: x.episode_count || 0,
      status: typeof x.status === 'number' ? x.status : null,
      cover: x.cover_url || '',
    })),
  };
}

const ops = {
  /** 漫剧频道：在更（creation_status_1 实测才是「更新至 N 集」）为主，附带每部是否多季。 */
  async discover({ limit = 18, status = 'creation_status_1', cursor = '' } = {}) {
    const c = await getClient();
    const page = await c.shortFilter({
      selections: { genre: ['comic_series'], creation_status: [status] },
      cursor: cursor || undefined,
    });
    const ids = page.items.map((x) => x.id).slice(0, Math.max(1, limit));
    const batch = await detailsOf(c, ids);
    return {
      items: batch.map((s) => brief(s)),
      cursor: page.cursor || '',
      hasMore: Boolean(page.has_more),
    };
  },

  /** 漫剧榜。 */
  async ranking() {
    const c = await getClient();
    const page = await c.shortRank({ content: 'comic_series_rank' });
    return {
      items: page.items.map((s) => brief(s)),
      hasMore: Boolean(page.has_more),
    };
  },

  /** 上新日历（默认今天）。 */
  async releases({ date = '' } = {}) {
    const c = await getClient();
    const page = await c.newReleases(date ? { date } : {});
    return {
      date: page.date,
      dates: page.dates || [],
      items: page.items.map((s) => brief(s)),
    };
  },

  /**
   * 待播：把日历往后几天的条目一次拿全，只留还没上线的。
   * 搜索接口只认已建好的剧集，没上线的剧在那儿搜不到，只有日历里能看到；
   * 所以「追一部还没出的剧」要先从这里按名字找。一天一页，串行打，单天失败跳过。
   */
  async upcoming({ days = 8 } = {}) {
    const c = await getClient();
    const today = await c.newReleases({});
    const base = String(today.date || '');
    const dates = (today.dates || [])
      .map((d) => (typeof d === 'string' ? d : (d.date || d.day || '')))
      .filter(Boolean);
    const seen = new Set();
    const out = [];
    const push = (items) => {
      for (const s of items || []) {
        const b = brief(s);
        if (!b.id || seen.has(b.id)) continue;
        seen.add(b.id);
        out.push(b);
      }
    };
    push(today.items);
    const future = dates.filter((d) => d > base).slice(0, Math.max(0, days - 1));
    for (const d of future) {
      try {
        const p = await c.newReleases({ date: d });
        push(p.items);
      } catch (e) { /* 单天拿不到就跳过，别让整批待播作废 */ }
    }
    return { today: base, dates, items: out.filter((s) => s.online === false || !s.episodeCount) };
  },

  /**
   * 按剧名搜漫剧，一页一页给。上游首页固定只回 6 条，后面才是真正的一页；
   * pageSize 会实际改变上游返回深度（50 只给 49 条、200 能给两三百），
   * 所以放到 200 一次多拿，少翻几趟。
   * 游标不携带 filters，翻页必须重带同一个筛选。
   */
  async search({ q = '', cursor = '', pageSize = 200 } = {}) {
    const c = await getClient();
    if (!q.trim()) throw Object.assign(new Error('缺少剧名'), { code: 'INVALID' });
    const r = await c.search(q, {
      filters: [SearchFilter.Comic], pageSize, cursor: cursor || undefined,
    });
    return {
      items: (r.items || []).map((s) => brief(s)),
      cursor: r.cursor || '',
      hasMore: Boolean(r.has_more),
    };
  },

  /**
   * 补封面：搜索结果只带剧名和集数，封面要逐部回上游读一次（实测每部约 0.2 秒）。
   * 页面按屏分块来取，先画文字，封面到了再贴上去。
   */
  async covers({ ids = [] } = {}) {
    const c = await getClient();
    const wanted = ids.filter(Boolean).slice(0, 60);
    if (!wanted.length) return { items: [] };
    const batch = await detailsOf(c, wanted);
    return {
      items: batch.map((s) => ({
        id: s.id || '',
        cover: s.cover_url || '',
      })).filter((x) => x.id),
    };
  },

  /**
   * 追更检查：一次读多部剧的最新集数（10 部一批，实测 1.2 秒），
   * 需要季信息的（album 已知）再多打一次合集合集。
   */
  async detail({ ids = [], withSeasons = true } = {}) {
    const c = await getClient();
    const wanted = ids.filter(Boolean).slice(0, 60);
    if (!wanted.length) return { items: [] };
    const batch = await detailsOf(c, wanted);
    const items = [];
    for (const s of batch) {
      const rec = brief(s);
      if (withSeasons && s.related_album_id) {
        try {
          rec.album = await seasonsOf(c, s);
        } catch (e) {
          rec.albumError = e.code || 'ERROR';
        }
      }
      items.push(rec);
    }
    return { items };
  },
};

function send(obj) {
  process.stdout.write(JSON.stringify(obj) + '\n');
}

const rl = readline.createInterface({ input: process.stdin });
let queue = Promise.resolve();

rl.on('line', (line) => {
  const text = line.trim();
  if (!text) return;
  let req;
  try {
    req = JSON.parse(text);
  } catch (e) {
    send({ id: null, ok: false, error: 'BAD_JSON', message: String(e.message).slice(0, 200) });
    return;
  }
  queue = queue.then(async () => {
    const id = req.id ?? null;
    try {
      const fn = ops[req.op];
      if (!fn) throw Object.assign(new Error('未知操作 ' + req.op), { code: 'UNKNOWN_OP' });
      const data = await fn(req.args || {});
      send({ id, ok: true, data });
    } catch (e) {
      send({ id, ok: false, error: e.code || 'ERROR', message: String(e.message || e).slice(0, 300) });
    }
  });
});

// 预热：守护一拉起就把 wasm 与匿名设备注册完，首个真实请求不必等十几秒。
// 预热与请求同走 queue：否则首条请求会在 client 还没建好时另起一份注册。
queue = queue.then(() =>
  getClient()
    .then(() => send({ id: null, ok: true, event: 'ready' }))
    .catch((e) => send({ id: null, ok: false, event: 'ready', error: e.code || 'ERROR',
                         message: String(e.message || e).slice(0, 200) })));

// stdin 关了（守护退出或管道收尾）不等于活儿干完了：等队列排空再走，否则回包还没吐出去就被砍掉。
rl.on('close', () => {
  queue.finally(() => process.exit(0));
});
