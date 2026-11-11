package com.lbzz.servicemanager

import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedInputStream
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReferenceArray

/**
 * 额度页数据源：手机自己直连四张卡的供应商接口，不经守护、不留缓存、不轮询。
 *
 * 调用信息原先在守护 snapshot.py 里，为了喂额度页还挂了一个每 5 分钟的预取线程，
 * 结果就是"刷新"永远读内存旧数（2026-09-18 排查）。现在守护只当密钥仓库：
 * App 首次进额度页取一次 /api/v1/providers/credentials（只在内存里），之后每次都是真打供应商。
 *
 * 换算口径与守护旧实现逐条对齐，两处都改必然对不上，所以钉在这里：
 *  - b.ai：1 USD = 1,500,000 Credits，人民币按本次实付 ¥75.10 / $10 = 7.51 折算，Credits 不直接等同人民币。
 *  - 元衡：实际人民币 = 原始点数 / 2,500,000。
 */
object QuotaDirect {
    private const val UA = "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Mobile Safari/537.36"
    private const val CONNECT_MS = 6000
    private const val PROXY_CONNECT_MS = 15000  // b.ai 那一跳要经 Mac 代理：实测代理到目标 5.7 秒，6 秒会误判
    private const val READ_MS = 20000
    private const val OVERALL_S = 40L          // 四家并行：元衡要登录+两跳读取（Mac 实测 18.5s），手机网络再放宽些
    // 四张卡的供应商并发；Meta 登录后还会并发请求余额与今天/近 7 日统计，必须预留子任务线程。
    private val pool = Executors.newFixedThreadPool(8)

    /** creds = 守护 provider_credentials 的回包；done 回的就是额度页原来那套 providers 结构。 */
    fun fetchAll(creds: JSONObject, done: (JSONObject) -> Unit) {
        val providers = creds.optJSONObject("providers") ?: JSONObject()
        val slots = AtomicReferenceArray<JSONObject>(4)
        val latch = CountDownLatch(4)
        val ids = arrayOf("tokenhub", "bai", "meta", "opencode-go")
        val jobs = arrayOf(
            { slots.set(0, tokenhub(providers.optJSONObject("tokenhub"))) },
            { slots.set(1, bai(providers.optJSONObject("bai"))) },
            { slots.set(2, meta(providers.optJSONObject("meta"))) },
            { slots.set(3, openCodeGo(providers.optJSONObject("opencode-go"))) })
        for (i in ids.indices) {
            val id = ids[i]
            pool.execute {
                try { jobs[i]() } catch (e: Exception) {
                    slots.set(i, failure(id, "直连失败：${e.message ?: "网络错误"}"))
                } finally { latch.countDown() }
            }
        }
        pool.execute {
            val finished = latch.await(OVERALL_S, TimeUnit.SECONDS)
            if (!finished) for (i in ids.indices) if (slots.get(i) == null) slots.set(i, failure(ids[i], "读取超时（$OVERALL_S 秒未返回）"))
            val arr = JSONArray()
            for (i in ids.indices) if (slots.get(i) != null) arr.put(slots.get(i))
            done(JSONObject().put("ok", true).put("updatedAt", nowIsoUtc()).put("providers", arr)
                    .put("message", if (finished) "" else "部分供应商未在 ${OVERALL_S} 秒内返回"))
        }
    }

    /**
     * 四家并发、各自独立回调：每家一回包立即 onOne(provider JSONObject)，让 UI 那一卡
     * 先到先渲染，余额则统一搬到「读取中…」骨架。全到齐再 onAll() 给 UI 释放全局锁。
     *
     * 相比 fetchAll：fetchAll 等三屏齐才一并回包，UI 整页一起刷新——对手机直连 40 秒总超时，
     * 早期已到的供应商还要等最慢一家。fetchEach 把整页加载时长砍到「最慢一家」而不是「
     * 整组串行总耗时」。
     */
    fun fetchEach(creds: JSONObject, onOne: (JSONObject) -> Unit, onAll: (Boolean) -> Unit = {}) {
        val providers = creds.optJSONObject("providers") ?: JSONObject()
        val ids = arrayOf("tokenhub", "bai", "meta", "opencode-go")
        val jobs = arrayOf(
            { tokenhub(providers.optJSONObject("tokenhub")) },
            { bai(providers.optJSONObject("bai")) },
            { meta(providers.optJSONObject("meta")) },
            { openCodeGo(providers.optJSONObject("opencode-go")) })
        val latch = CountDownLatch(ids.size)
        for (i in ids.indices) {
            val id = ids[i]
            pool.execute {
                val r = try { jobs[i]() } catch (e: Exception) { failure(id, "直连失败：${e.message ?: "网络错误"}") }
                onOne(r)
                latch.countDown()
            }
        }
        pool.execute {
            val finished = latch.await(OVERALL_S, TimeUnit.SECONDS)
            onAll(finished)
        }
    }

    /** 单家直连读取：首页余额卡只拉正在用的那一家，不必四家全跑。回包形状与 fetchEach 的单家一致。 */
    fun fetchOne(id: String, creds: JSONObject, onOne: (JSONObject) -> Unit) {
        val providers = creds.optJSONObject("providers") ?: JSONObject()
        pool.execute {
            val r = try {
                when (id) {
                    "tokenhub" -> tokenhub(providers.optJSONObject("tokenhub"))
                    "bai" -> bai(providers.optJSONObject("bai"))
                    "meta" -> meta(providers.optJSONObject("meta"))
                    "opencode-go" -> openCodeGo(providers.optJSONObject("opencode-go"))
                    else -> failure(id, "没有这家的额度口径")
                }
            } catch (e: Exception) { failure(id, "直连失败：${e.message ?: "网络错误"}") }
            onOne(r)
        }
    }

    /** b.ai 官方结算口径（docs.b.ai Pricing and Usage）：1 USD = 1,000,000 Credits。
     *  新用户首充有 1.5 倍赠送，那是首月一次性优惠，不能当长期汇率——按 1.5M 折会让余额虚少三分之一。 */
    private const val BAI_CREDITS_PER_USD = 1_000_000.0
    private const val BAI_RMB_PER_USD = 75.10 / 10.0
    private const val META_QUOTA_PER_CNY = 2_500_000.0

    // ---- 各家一次调用 -------------------------------------------------

    private fun openCodeGo(cfg: JSONObject?): JSONObject {
        val id = "opencode-go"
        val key = cfg?.optString("apiKey").orEmpty()
        if (key.isBlank()) return failure(id, "未配置 API Token")
        val base = cfg?.optString("base")?.ifBlank { null } ?: "https://opencode.ai"
        val d = getJson("$base/inference/go/v1/usage", mapOf("Authorization" to "Bearer $key"))
            ?: return failure(id, "OpenCode Go 用量读取超时或失败")
        val usage = d.optJSONObject("usage") ?: return failure(id, d.optString("message").ifBlank { "OpenCode Go 用量回包异常" })
        return ok(id, "OpenCode Go").put("rolling", usage.optJSONObject("rolling") ?: JSONObject())
            .put("weekly", usage.optJSONObject("weekly") ?: JSONObject())
            .put("monthly", usage.optJSONObject("monthly") ?: JSONObject())
    }

    private fun tokenhub(cfg: JSONObject?): JSONObject {
        val id = "tokenhub"; val name = "TokenHub"
        val key = cfg?.optString("apiKey").orEmpty()
        if (key.isBlank()) return failure(id, name, "未配置 API Token")
        val base = cfg?.optString("base")?.ifBlank { null } ?: "https://tokenhub.cash"
        val d = getJson("$base/api/me/packages", mapOf("Authorization" to "Bearer $key"))
            ?: return failure(id, name, "TokenHub 读取超时或失败")
        return ok(id, name).put("packages", d.optJSONArray("packages") ?: JSONArray())
    }

    /**
     * b.ai 回包 → 可读余额（Credits）：个人 Key 读 personal_balance，团队 Key 按角色/成员限额折算。
     *
     * 守护侧 b.ai 每日基线（/api/v1/quota/baseline 回包里的 data）也走这一处折算：
     * 同一套口径只留一份，两边各写一份必然漂移。
     */
    fun creditsOf(data: JSONObject?): Long? {
        if (data == null) return null
        val team = data.optJSONObject("team") ?: JSONObject()
        var credits = numOrNull(data.opt("personal_balance"))
        if (data.optString("api_key_type") == "team") {
            if (team.optString("team_role") == "admin") {
                credits = numOrNull(team.opt("team_balance"))
            } else if (team.optString("quota_limit_type") == "limited") {
                val limit = numOrNull(team.opt("member_quota_limit"))
                val used = numOrNull(team.opt("member_quota_used")) ?: 0.0
                credits = if (limit != null) limit - used else null
            }
        }
        return credits?.toLong()
    }

    /**
     * b.ai：API Key 读 /v1/balance，但必须借 Mac 上的代理。
     *
     * 2026-09-18 实测：api.b.ai 直连不通（本机 DNS 被污染成 Facebook/Twitter 段 IP，三档地址全部 TLS 握手失败），
     * 走 Clash Verge 的混合端口 6.2 秒就拿到 200。守护从前能读，是因为 Python 自动继承了 macOS 系统代理；
     * 手机没有那层系统代理，所以这一路要显式指定代理——地址由守护在 credentials 里下发 proxy{host,port,open}。
     * 代理不可用（没开或连不通）标 proxyUnavailable：页面显示「未代理」，不冒充「不可用」。
     */
    private fun bai(cfg: JSONObject?): JSONObject {
        val id = "bai"; val name = "b.ai"
        val key = cfg?.optString("apiKey").orEmpty()
        if (key.isBlank()) return failure(id, name, "未配置 API Token")
        val base = cfg?.optString("base")?.ifBlank { null } ?: "https://api.b.ai"
        val proxy = cfg?.optJSONObject("proxy")
        val host = proxy?.optString("host")?.ifBlank { null }
        // Mac 侧给的出口开着就借那一跳；没开就先自己直连试一次——手机上挂着代理/VPN 时直连是能通的
        val via = if (host != null && proxy.optBoolean("open")) proxy else null
        val tag = if (via == null) "直连" else "${via.optString("host")}:${via.optInt("port")}"
        val (d, why) = getJsonE("$base/v1/balance", mapOf("Authorization" to "Bearer $key"), via)
        if (d == null) {
            return failure(id, name,
                    if (via == null) "未代理：手机直连不到 b.ai，Mac 侧守护转发口和局域网代理都没通（${why ?: "无响应"}）"
                    else "未代理：$tag 连不通（${why ?: "无响应"}）").put("proxyUnavailable", true)
        }
        val data = d.optJSONObject("data")
        if (data == null || d.optBoolean("success") != true) {
            return failure(id, name, d.optString("message").ifBlank { "额度读取失败" })
        }
        val kind = data.optString("api_key_type")
        val team = data.optJSONObject("team") ?: JSONObject()
        val credits = creditsOf(data)
        if (credits == null) return failure(id, name, "接口未返回可读额度字段").put("apiKeyType", kind)
        return ok(id, name).put("credits", credits)
            .put("usd", round(credits / BAI_CREDITS_PER_USD, 2))
            .put("apiKeyType", kind)
            // 字段缺了就不写：写成 JSON null 会被渲染侧的 optString 读成字符串 "null"
            .also {
                data.opt("active_status")?.takeIf { v -> v != JSONObject.NULL }?.let { v -> it.put("activeStatus", v) }
                team.opt("quota_reset_at")?.takeIf { v -> v != JSONObject.NULL }?.let { v -> it.put("quotaResetAt", v) }
            }
    }

    /**
     * 元衡是网页登录体系：手机自己 POST /api/user/login 拿 cookie 会话，
     * 再带 New-Api-User 头读 /api/user/self 与统计接口。
     * 会话不缓存——本页只在进页面和点刷新时各取一次，登录一次也就一次，省掉跨次状态失效问题。
     */
    private fun meta(cfg: JSONObject?): JSONObject {
        val id = "meta"; val name = "元衡"
        val user = cfg?.optString("username").orEmpty()
        val pass = cfg?.optString("password").orEmpty()
        if (pass.isBlank()) return failure(id, name, "未配置网页登录密码")
        val base = cfg?.optString("base")?.ifBlank { null } ?: "https://cn.meta-api.vip"
        val login = postJson("$base/api/user/login", JSONObject().put("username", user).put("password", pass).toString(), null)
            ?: return failure(id, name, "登录或额度读取失败")
        val uid = login.optJSONObject("data")?.opt("id")?.toString().orEmpty()
        val cookie = login.optString("cookie")
        if (uid.isBlank() || cookie.isBlank()) return failure(id, name, "登录失败")
        val headers = mapOf("New-Api-User" to uid, "Cookie" to cookie)
        val self = getJson("$base/api/user/self", headers)
        if (self == null || self.optBoolean("success") != true) {
            return failure(id, name, self?.optString("message")?.ifBlank { null } ?: "登录或额度读取失败")
        }
        val account = self.optJSONObject("data") ?: JSONObject()
        val quota = numOrNull(account.opt("quota"))
        val out = ok(id, name)
            .put("quota", quota?.toLong() ?: 0L)
            .put("cny", if (quota != null) round(quota / META_QUOTA_PER_CNY, 2) else JSONObject.NULL)
            .put("requestCount", account.opt("request_count"))
            .put("email", account.opt("email"))
        // 元衡控制台的“日志统计”就是供应商提供的真实消耗，不用余额差值猜测。
        // type=2 只统计消费；时间戳按上海自然日计算，7 日口径为今天起向前 6 个自然日。
        val now = java.time.ZonedDateTime.now(java.time.ZoneId.of("Asia/Shanghai"))
        val todayStart = now.toLocalDate().atStartOfDay(java.time.ZoneId.of("Asia/Shanghai"))
        fun stat(start: java.time.ZonedDateTime, end: java.time.ZonedDateTime): Long? {
            val query = "?type=2&start_timestamp=${start.toEpochSecond()}&end_timestamp=${end.toEpochSecond()}"
            return getJson("$base/api/log/self/stat$query", headers)?.let { st ->
                if (st.optBoolean("success")) numOrNull(st.optJSONObject("data")?.opt("quota"))?.toLong() else null
            }
        }
        // 两个慢接口同时发出：原先两个统计串行，再加余额读取，Meta 卡会被最慢接口叠加拖慢。
        val todayFuture = pool.submit<Long?> { stat(todayStart, now) }
        val sevenFuture = pool.submit<Long?> { stat(todayStart.minusDays(6), now) }
        try { todayFuture.get(READ_MS.toLong(), TimeUnit.MILLISECONDS)?.let { out.put("todayQuota", it).put("todayCny", round(it / META_QUOTA_PER_CNY, 2)) } } catch (_: Exception) { }
        try { sevenFuture.get(READ_MS.toLong(), TimeUnit.MILLISECONDS)?.let { out.put("sevenDayQuota", it).put("sevenDayCny", round(it / META_QUOTA_PER_CNY, 2)) } } catch (_: Exception) { }
        return out
    }

    // ---- HTTP 小工具（一次调用一个连接，绝不用守护那条通道） ----------------

    private fun open(url: String, method: String, headers: Map<String, String>, proxy: JSONObject? = null): HttpURLConnection {
        // 走代理时 TCP 连的是局域网里的 Mac，慢的是代理到目标的握手，所以放宽连接超时
        val addr = proxy?.optString("host")?.ifBlank { null }?.let {
            java.net.Proxy(java.net.Proxy.Type.HTTP, java.net.InetSocketAddress(it, proxy.optInt("port")))
        }
        val c = (if (addr != null) URL(url).openConnection(addr) else URL(url).openConnection()) as HttpURLConnection
        c.requestMethod = method
        c.connectTimeout = if (addr != null) PROXY_CONNECT_MS else CONNECT_MS
        c.readTimeout = READ_MS
        c.instanceFollowRedirects = false
        c.setRequestProperty("Accept", "application/json")
        c.setRequestProperty("User-Agent", UA)
        for ((k, v) in headers) c.setRequestProperty(k, v)
        return c
    }

    private fun readJson(c: HttpURLConnection): Pair<JSONObject, String>? {
        val code = c.responseCode
        val stream = if (code in 200..299) c.inputStream else c.errorStream
        val text = stream?.let { s -> BufferedInputStream(s).bufferedReader().use { it.readText() } } ?: return null
        val obj = try { JSONObject(text) } catch (e: Exception) { null } ?: return null
        val cookie = c.getHeaderFields()["Set-Cookie"]?.firstOrNull()?.substringBefore(';').orEmpty()
        return obj to cookie
    }

    /** 取不回 JSON 时把网络层原因带出来（proxyUnavailable 要写进提示，不能只报"失败"）。 */
    private fun getJsonE(url: String, headers: Map<String, String>, proxy: JSONObject?): Pair<JSONObject?, String?> =
        try { open(url, "GET", headers, proxy).let { readJson(it)?.first to null } } catch (e: Exception) { null to (e.message ?: e.javaClass.simpleName) }

    private fun getJson(url: String, headers: Map<String, String>): JSONObject? =
        getJsonE(url, headers, null).first

    /** 返回的 JSONObject 额外带一个 cookie 字段，供下一跳带会话用。 */
    private fun postJson(url: String, body: String, headers: Map<String, String>?): JSONObject? {
        return try {
            val c = open(url, "POST", (headers ?: emptyMap()) + mapOf("Content-Type" to "application/json"))
            c.doOutput = true
            c.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) }
            val (obj, cookie) = readJson(c) ?: return null
            obj.put("cookie", cookie)
        } catch (e: Exception) { null }
    }

    // ---- 结果装配 ---------------------------------------------------------

    private fun numOrNull(v: Any?): Double? = when (v) {
        is Number -> v.toDouble()
        else -> null      // bool 不是额度，字符串也不是额度
    }

    private fun round(v: Double, digits: Int): Double {
        val m = Math.pow(10.0, digits.toDouble())
        return Math.round(v * m) / m
    }

    private fun ok(id: String, name: String = NAMES[id] ?: id): JSONObject =
        JSONObject().put("id", id).put("name", name).put("ok", true).put("message", "")

    private fun failure(id: String, name: String = NAMES[id] ?: id, message: String): JSONObject =
        JSONObject().put("id", id).put("name", name).put("ok", false).put("message", message)

    private fun failure(id: String, message: String) = failure(id, NAMES[id] ?: id, message)

    private fun nowIsoUtc(): String =
        java.text.SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss'Z'", java.util.Locale.US)
            .apply { timeZone = java.util.TimeZone.getTimeZone("UTC") }
            .format(java.util.Date())

    private val NAMES = mapOf("tokenhub" to "TokenHub", "meta" to "元衡", "bai" to "b.ai", "opencode-go" to "OpenCode Go")
}
