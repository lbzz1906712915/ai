package com.lbzz.servicemanager

import android.content.Intent
import android.app.Dialog
import android.os.Bundle
import android.provider.Settings
import android.text.SpannableStringBuilder
import android.text.Spanned
import android.text.style.ForegroundColorSpan
import android.text.style.RelativeSizeSpan
import android.text.style.StyleSpan
import android.text.style.TypefaceSpan
import android.webkit.WebView
import android.webkit.WebViewClient
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.view.ViewTreeObserver
import android.view.animation.DecelerateInterpolator
import android.view.animation.LinearInterpolator
import android.widget.*
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.viewpager2.widget.ViewPager2
import androidx.recyclerview.widget.RecyclerView
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone

class MainActivity : ComponentActivity() {
    // 并发线程池：文件页点目录、隧道页、状态刷新可能同时发请求；单线程队列会让
    // 一个慢请求（如等局域网地址超时）把后面所有点击都堵上。
    private val executor = Executors.newFixedThreadPool(4)
    private val controlUrls = listOf("http://192.168.1.65:8888", "http://8.137.213.214:16178")
    // 连接方式只在冷启动时定一次：probeBase() 并发试局域网和公网，谁先回 200 用谁，
    // 之后整个进程生命周期固定用它、不再逐次判断——这正是点目录等 3 秒的根因修复。
    @Volatile private var resolvedBase: String? = null
    private val baseReady = CountDownLatch(1)

    /** 开屏一次性选定连接方式：两路并发探测，谁先返回 200 用谁；都超时则视为未连接。 */
    private fun probeBase(): String? {
        val winner = java.util.concurrent.atomic.AtomicReference<String>()
        val latch = CountDownLatch(1)
        val pool = Executors.newFixedThreadPool(controlUrls.size)
        for (base in controlUrls) {
            pool.execute {
                try {
                    val c = URL("$base/status").openConnection() as HttpURLConnection
                    c.connectTimeout = 2500; c.readTimeout = 2500
                    c.setRequestProperty("X-Android-ID", deviceId())
                    if (c.responseCode in 200..299) {
                        // 只为确认 200；清空并关掉响应体即可，不需要内容
                        val stream: java.io.InputStream = c.inputStream
                        stream.readBytes()
                        stream.close()
                        if (winner.compareAndSet(null, base)) latch.countDown()
                    }
                } catch (_: Exception) {
                }
            }
        }
        try { latch.await(3, TimeUnit.SECONDS) } catch (_: InterruptedException) {}
        pool.shutdownNow()
        val found = winner.get()
        if (found != null) baseReady.countDown()
        return found
    }
    private val fixed = listOf(Triple("practice", "Practice", 19531), Triple("harness", "Harness", 3080), Triple("tool-service", "工具", 18883), Triple("tunnel", "隧道", 10585))
    private lateinit var message: TextView
    private lateinit var list: LinearLayout
    private lateinit var pager: ViewPager2
    private lateinit var overlay: FrameLayout
    private lateinit var tabsBar: View
    private lateinit var tabServices: TextView
    private lateinit var tabFiles: TextView
    private var page: View? = null
    private var pageName = ""
    private var refreshBtn: View? = null
    private var fileRefreshBtn: View? = null

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        val shell = LayoutInflater.from(this).inflate(R.layout.page_shell, null)
        tabsBar = shell.findViewById(R.id.tabs)
        tabServices = shell.findViewById(R.id.tab_services); tabFiles = shell.findViewById(R.id.tab_files)
        pager = shell.findViewById(R.id.pager); overlay = shell.findViewById(R.id.overlay)
        tabServices.setOnClickListener { showServices() }
        tabFiles.setOnClickListener { showFiles() }
        // 服务/文件两页改用真实滑动组件（ViewPager2）：跟手拖动、边界自然停，替代 fling 触发的模拟滑动动画
        pager.adapter = object : RecyclerView.Adapter<RecyclerView.ViewHolder>() {
            override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): RecyclerView.ViewHolder {
                val v = if (viewType == 0) buildServicesPage() else buildFilesPage()
                // ViewPager2 要求每页严格 match_parent：null 父布局 inflate 出来的视图没有布局参数，会被当作 wrap_content 而崩溃
                v.layoutParams = ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
                return object : RecyclerView.ViewHolder(v) {}
            }
            override fun getItemViewType(position: Int) = position
            override fun getItemCount() = 2
            override fun onBindViewHolder(holder: RecyclerView.ViewHolder, position: Int) {}
        }
        pager.registerOnPageChangeCallback(object : ViewPager2.OnPageChangeCallback() {
            override fun onPageSelected(position: Int) {
                if (page != null) return  // 日志/阅读器覆盖页在上层时，页面命名由它们自己负责
                pageName = if (position == 0) "services" else "files"
                paintTabs(pageName)
                if (position == 0) { if (::message.isInitialized) refresh() } else loadDir(filePath)
            }
        })
        setContentView(shell)
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                when {
                    pageName == "reader" -> showFiles(reload = true)
                    pageName == "logs" -> { showServices(); refresh() }
                    pageName == "files" && fileParent != null -> loadDir(fileParent!!)
                    pageName == "files" -> finish()
                    else -> { isEnabled = false; onBackPressedDispatcher.onBackPressed() }
                }
            }
        })
        pageName = "services"; paintTabs("services")
        // 连接方式判定：冷启动只在这里做一次（并发探测局域网/公网，先回 200 的赢），
        // 之后全部请求直连选定地址、零判断；探测完成前的请求会在 executor 队列自然排队。
        executor.execute { resolvedBase = probeBase() }
        // 等 pager 首次布局、服务页视图真正建好（message 初始化）后再拉状态
        pager.post { if (::message.isInitialized) refresh() }
        handleOpenIntent(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent); setIntent(intent); handleOpenIntent(intent)
    }

    /** 从 Harness 壳跳过来：直接落到该文件所在目录并打开阅读器。 */
    private fun handleOpenIntent(intent: Intent?) {
        val raw = intent?.getStringExtra("path")?.trim()?.takeIf { it.isNotEmpty() } ?: return
        filePath = raw.substringBeforeLast('/')
        showFiles()
        openFile(raw, raw.substringAfterLast('/'))
    }

    // 覆盖页只从右滑入（日志、阅读器）
    private fun mount(view: View) { view.isClickable = true  // 覆盖页吃掉空白处触摸，防止穿透到下层服务卡片误跳转
        val prev = page
        pager.isUserInputEnabled = false  // 覆盖页在上层时，别让横滑穿透到下面的 pager
        overlay.addView(view, FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT))
        val shift = if (overlay.width > 0) overlay.width.toFloat() else resources.displayMetrics.widthPixels.toFloat()
        view.translationX = shift
        if (prev == null) {
            view.translationX = 0f
        } else {
            view.animate().translationX(0f).setDuration(240).setInterpolator(DecelerateInterpolator(1.3f)).start()
            prev.animate().translationX(-shift).setDuration(240).setInterpolator(DecelerateInterpolator(1.3f))
                .withEndAction { overlay.removeView(prev) }.start()
        }
        page = view
    }

    /** 关掉覆盖页：滑出屏幕右侧，恢复 pager 的真实滑动。 */
    private fun closeOverlay() {
        val v = page ?: return
        val shift = if (overlay.width > 0) overlay.width.toFloat() else resources.displayMetrics.widthPixels.toFloat()
        page = null
        v.animate().translationX(shift).setDuration(240).setInterpolator(DecelerateInterpolator(1.3f))
            .withEndAction { overlay.removeView(v); pager.isUserInputEnabled = true }.start()
    }

    private fun spin(v: View?) {
        if (v == null) return
        v.animate().cancel(); v.rotation = 0f
        v.animate().rotation(360f).setDuration(650).setInterpolator(LinearInterpolator()).withEndAction { v.rotation = 0f }.start()
    }

    /** 服务页常驻视图：pager 的一页，只建一次。 */
    private fun buildServicesPage(): View {
        val root = LayoutInflater.from(this).inflate(R.layout.page_services, null)
        message = root.findViewById(R.id.message); list = root.findViewById(R.id.service_list)
        refreshBtn = root.findViewById(R.id.refresh)
        refreshBtn?.setOnClickListener { spin(it); refresh() }
        return root
    }
    /** 切到服务页：从覆盖页退出，必要时真实滚动过去（onPageSelected 会刷新数据）。 */
    private fun showServices() {
        closeOverlay(); pageName = "services"; paintTabs("services")
        if (pager.currentItem != 0) pager.setCurrentItem(0, true)
    }
    private fun paintTabs(active: String) {
        tabsBar.visibility = if (active == "services" || active == "files") View.VISIBLE else View.GONE
        val (on, off) = if (active == "services") tabServices to tabFiles else tabFiles to tabServices
        on.setTextColor(getColor(R.color.white)); on.setBackgroundResource(R.drawable.tab_active)
        off.setTextColor(getColor(R.color.muted)); off.background = null
    }
    private fun refresh() { spin(refreshBtn); message.text = "●  正在刷新…"; request("GET", "/status") { body, error -> runOnUiThread {
        if (error != null) { message.text = "连接失败：$error"; return@runOnUiThread }
        try { val services = JSONObject(body!!).optJSONObject("services") ?: JSONObject(); list.removeAllViews(); var running=0; var bad=0
            fixed.forEach { (id,name,port) -> val s=services.optJSONObject(id); if(s?.optBoolean("running")==true) running++; if(s?.optBoolean("healthy")!=true) bad++; addCard(id,name,port,s) }
            message.text = "最近检查：刚刚 · $running/${fixed.size} 个服务运行中"; message.setTextColor(getColor(R.color.muted))
        } catch(e:Exception) { message.text="返回数据格式错误：${e.message}" }
    } } }
    private fun addCard(id:String,name:String,port:Int,s:JSONObject?) { val v=LayoutInflater.from(this).inflate(R.layout.service_card,list,false); val running=s?.optBoolean("running")==true; val healthy=s?.optBoolean("healthy")==true
        v.findViewById<TextView>(R.id.service_icon).text=name.take(1); v.findViewById<TextView>(R.id.service_name).text=name; v.findViewById<TextView>(R.id.service_detail).text=if(id=="practice") "前端 + 后端 · :$port" else "服务入口 · :$port"; v.findViewById<TextView>(R.id.service_status).apply { text=if(running) "运行中" else "已停止"; setTextColor(getColor(if(running) R.color.green else R.color.red)) }; v.findViewById<TextView>(R.id.service_health).text=if(healthy) "健康" else "需要关注"; v.setOnClickListener{showLogs(id,name,port,running)}; list.addView(v)
    }
    private fun showLogs(id:String,name:String,port:Int,running:Boolean) { val root=LayoutInflater.from(this).inflate(R.layout.page_logs,null); root.findViewById<TextView>(R.id.log_title).text=name; root.tag=port; val st0=root.findViewById<TextView>(R.id.log_state); st0.text=if(running) "$port" else "已停止"; st0.setTextColor(getColor(if(running) R.color.green else R.color.red)); loadServiceState(root, id); root.findViewById<View>(R.id.back).setOnClickListener{showServices()}; root.findViewById<View>(R.id.start).setOnClickListener{control("/api/v1/services/$id/start", root, id)}; root.findViewById<View>(R.id.stop).setOnClickListener{control("/api/v1/services/$id/stop", root, id)}; root.findViewById<View>(R.id.restart).setOnClickListener{control("/api/v1/services/$id/restart", root, id)}; val scroll=root.findViewById<ScrollView>(R.id.log_scroll); val logs=root.findViewById<LinearLayout>(R.id.log_list); var before=Int.MAX_VALUE; var loading=false; var earlier=true
        fun afterLayout(action:()->Unit){scroll.viewTreeObserver.addOnGlobalLayoutListener(object:ViewTreeObserver.OnGlobalLayoutListener{override fun onGlobalLayout(){scroll.viewTreeObserver.removeOnGlobalLayoutListener(this);action()}})}
        // 官方同款：进度条 + 用量数值；通道以列表逐条展示健康状态（数据走 /tunnel/overview）
        fun loadQuota(t:TextView,list:ViewGroup,pr:TextView,detail:TextView,bar:ProgressBar,btn:Button){request("GET","/api/v1/tunnel/overview"){body,error->runOnUiThread{if(error!=null){t.text="-- GB";bar.progress=0;list.removeAllViews();pr.text="";pr.visibility=View.GONE;detail.visibility=View.GONE;btn.text="签到";btn.isEnabled=false;return@runOnUiThread};try{val d=JSONObject(body!!);if(d.optBoolean("ok")){val used=d.optDouble("usedGb",0.0);val limit=d.optDouble("limitGb",0.0);if(!limit.isNaN()&&limit>0){t.text="${"%.2f".format(used)} GB / ${"%.2f".format(limit)} GB";bar.progress=(used/limit*1000.0).toInt().coerceIn(0,1000)}else{t.text="${"%.2f".format(used)} GB";bar.progress=0};val arr=d.optJSONArray("tunnels");list.removeAllViews();if(arr!=null)for(i in 0 until arr.length()){val o=arr.optJSONObject(i)?:continue;val row=LayoutInflater.from(this).inflate(R.layout.view_tunnel_row,list,false);val nm=row.findViewById<TextView>(R.id.tunnel_name);val pt=row.findViewById<TextView>(R.id.tunnel_port);val st=row.findViewById<TextView>(R.id.tunnel_status);val status=o.optString("status","状态未知");val okRun=status=="运行中"&&o.optBoolean("active");nm.text=o.optString("name");pt.text="${o.optInt("remotePort")}";st.text=if(status=="运行中")"运行中" else if(status=="已断开")"已断开" else if(status=="未知"||status=="状态未知")"状态未知" else if(status.length>14)status.take(13)+"…" else status;st.setTextColor(this.getColor(if(okRun)R.color.green else if(status=="未知"||status=="状态未知")R.color.muted else R.color.red));row.isClickable=false;row.isLongClickable=false;row.isFocusable=false;list.addView(row)};val tr=d.optJSONObject("traffic");if(tr!=null){fun gb(v:Long):String{val m=v/1048576.0;return if(m>=1024)"%.2f".format(m/1024.0)+" GB" else "%.1f".format(m)+" MB"};pr.text="今日 ${gb(tr.optLong("today"))} · 7天 ${gb(tr.optLong("sevenDays"))} · 30天 ${gb(tr.optLong("thirtyDays"))}"}else pr.text="";pr.visibility=if(pr.text.isEmpty())View.GONE else View.VISIBLE;val gift=d.optDouble("giftTrafficGb",Double.NaN);detail.text=if(!gift.isNaN()&&gift>0)"赠送余额待转：${"%.2f".format(gift)} GB" else "";detail.visibility=if(detail.text.isEmpty())View.GONE else View.VISIBLE;val signed=d.optBoolean("signedInToday");btn.text=if(signed)"已签到" else "签到";btn.isEnabled=!signed;btn.alpha=if(signed)0.5f else 1f}else{t.text="-- GB";bar.progress=0;list.removeAllViews();pr.text="";btn.text="签到";btn.isEnabled=false}}catch(_:Exception){t.text="-- GB";bar.progress=0;list.removeAllViews();pr.text="";btn.text="签到";btn.isEnabled=false}}}}
        if(id=="tunnel"){val g=root as ViewGroup;val q=LayoutInflater.from(this).inflate(R.layout.view_quota,g,false);val qt=q.findViewById<TextView>(R.id.quota_traffic);val qd=q.findViewById<TextView>(R.id.quota_detail);val qlist=q.findViewById<ViewGroup>(R.id.quota_tunnel_list);val qpr=q.findViewById<TextView>(R.id.quota_periods);val qb=q.findViewById<ProgressBar>(R.id.quota_bar);val cb=q.findViewById<Button>(R.id.checkin);g.addView(q,g.indexOfChild(scroll));cb.setOnClickListener{request("POST","/api/v1/tunnel/checkin"){body,error->runOnUiThread{var msg=if(error!=null)"签到失败：$error" else try{JSONObject(body!!).optString("message","签到完成")}catch(_:Exception){"签到完成"};val rd=try{JSONObject(body!!).optJSONObject("redeem")}catch(_:Exception){null};if(rd?.optBoolean("ok")==true&&rd.optBoolean("redeemed"))msg+="，赠送 ${rd.opt("addedTrafficGb")}GB 已转套餐";Toast.makeText(this,msg,Toast.LENGTH_SHORT).show();loadQuota(qt,qlist,qpr,qd,qb,cb)}}};loadQuota(qt,qlist,qpr,qd,qb,cb)}
        fun load(old:Boolean){if(loading||(old&&!earlier))return;loading=true;val c=if(before==Int.MAX_VALUE)"" else "&before=$before";request("GET","/api/v1/logs?port=$port&limit=20$c"){body,error->runOnUiThread{loading=false;if(error!=null){logs.addView(logRow("日志加载失败：$error",null),0);return@runOnUiThread};try{val d=JSONObject(body!!);val a=d.optJSONArray("lines")?:JSONArray();val det=d.optJSONArray("details");val h=logs.height;before=d.optInt("nextBefore",0);earlier=d.optBoolean("hasEarlier",false);for(i in a.length()-1 downTo 0){val detail=if(det!=null&&i<det.length())det.optJSONObject(i) else null;logs.addView(logRow(a.getString(i),detail),0)};if(!old)afterLayout{scroll.fullScroll(ScrollView.FOCUS_DOWN)}else afterLayout{scroll.scrollTo(0,(logs.height-h).coerceAtLeast(0))}}catch(e:Exception){logs.addView(logRow("日志解析失败：${e.message}",null),0)}}}}
        paintTabs("logs");root.findViewById<View>(R.id.refresh_logs).setOnClickListener{before=Int.MAX_VALUE;earlier=true;logs.removeAllViews();load(false)};scroll.setOnScrollChangeListener{_:View, _:Int,y:Int, _:Int, _:Int->if(y<60)load(true)};pageName="logs";mount(root);load(false)
    }
    private fun loadServiceState(root: View, id: String) { request("GET", "/status") { body, _ -> runOnUiThread { val state=root.findViewById<TextView>(R.id.log_state); val port=root.tag as? Int ?: 0; val running=try { JSONObject(body!!).optJSONObject("services")?.optJSONObject(id)?.optBoolean("running")==true } catch(_:Exception) { false }; state.text=if(running) "$port" else "已停止"; state.setTextColor(getColor(if(running) R.color.green else R.color.red)) } } }
    private fun logRow(raw:String, detail:JSONObject?):View {
        val view=LayoutInflater.from(this).inflate(R.layout.log_row_expandable,null)
        val timestamp=view.findViewById<TextView>(R.id.log_timestamp)
        val type=view.findViewById<TextView>(R.id.log_type)
        val message=view.findViewById<TextView>(R.id.log_message)
        val parsed=Regex("^(\\d{4}-\\d{2}-\\d{2}[T ]\\d{2}:\\d{2}:\\d{2}(?:\\.\\d+)?Z?)\\s+(.*)$").find(raw)
        val instant=parsed?.groupValues?.get(1)
        val body=parsed?.groupValues?.get(2) ?: raw
        timestamp.text=formatTimestamp(instant)
        val method=Regex("\\b(GET|POST|PUT|PATCH|DELETE|OPTIONS|HEAD)\\b").find(body)?.groupValues?.get(1)
        val endpoint=method?.let { Regex("\\b$it\\s+([^\\s?]+)").find(body)?.groupValues?.get(1)?.substringAfterLast('/')?.ifBlank { "/" } }
        val kind=when {
            method != null -> method
            body.startsWith("[错误]") || body.contains(" ERROR ", ignoreCase=true) -> "错误"
            body.startsWith("[警告]") || body.startsWith("[W]") || body.contains(" WARN ", ignoreCase=true) -> "警告"
            body.startsWith("[E]") -> "错误"
            body.startsWith("[I]") -> "连接"
            body.startsWith("[守护程序]") -> "守护"
            else -> "信息"
        }
        type.text=kind
        type.setTextColor(getColor(when(kind){"GET"->R.color.green;"POST"->R.color.accent;"PUT","PATCH"->R.color.amber;"DELETE"->R.color.red;"OPTIONS","HEAD"->R.color.muted;"错误"->R.color.red;"警告"->R.color.amber;"守护"->R.color.purple;"连接"->R.color.green;else->R.color.muted}))
        val cleaned=if(endpoint==null){ val stripped=Regex("^\\[[IWE]\\] \\[[^\\]]*\\]\\s*").replace(body,"").replace(Regex("\\[[0-9a-f]{16}\\]\\s*"),"").trim(); stripped.ifBlank { body.trim() } } else endpoint
        message.text=(cleaned.removePrefix("[错误] ").removePrefix("[警告] ").trim())
        if (detail != null) {
            val panel=view.findViewById<View>(R.id.log_detail)
            val tree=view.findViewById<LinearLayout>(R.id.log_detail_tree)
            tree.removeAllViews()
            renderDetailField(tree, "输入", detail.opt("in"))
            renderDetailField(tree, "输出", detail.opt("out"))
            panel.visibility=View.GONE
            view.setOnClickListener { panel.visibility=if(panel.visibility==View.VISIBLE) View.GONE else View.VISIBLE }
        }
        return view
    }

    // ---- 接口详情树渲染（草稿 api-detail-draft.html 的原生实现） ----
    private fun detailColor(v:Any?):Int = when {
        v==null -> getColor(R.color.muted)
        v is Boolean -> getColor(R.color.amber)
        v is Number -> getColor(R.color.purple)
        v is String -> getColor(R.color.green)
        else -> getColor(R.color.white)
    }
    private fun detailValueText(v:Any?):String = when {
        v==null -> "null"
        v is String -> { val s=v; if(s.isEmpty()) "\"\"" else s }
        v is Double -> if(v==v.toLong().toDouble() && kotlin.math.abs(v)<1e15) v.toLong().toString() else v.toString()
        else -> v.toString()
    }
    private fun detailSummary(key:String, v:Any?):String = when {
        v is JSONObject -> if(v.length()==0) "$key · 对象{}" else "$key · 对象{${v.length()}}"
        v is JSONArray -> "$key · 数组[${v.length()}]"
        else -> key
    }
    /** 一个字段行：对象/数组是可点折叠的父行，其余是键值叶行。 */
    private fun detailRow(key:String, v:Any?, depth:Int):View {
        val row=TextView(this)
        row.setPadding(dp(6+depth*12), dp(2), dp(6), dp(2))
        row.textSize=12f
        row.typeface=android.graphics.Typeface.MONOSPACE
        if(v is JSONObject || v is JSONArray) {
            val empty=(v is JSONObject && v.length()==0)||(v is JSONArray && v.length()==0)
            if(empty) { row.text="${detailSummary(key,v)} （空）"; row.setTextColor(getColor(R.color.muted)); return row }
            row.setTextColor(getColor(R.color.accent))
            row.setOnClickListener {
                val tag=row.tag as? View ?: return@setOnClickListener
                val open=tag.visibility==View.VISIBLE
                tag.visibility=if(open) View.GONE else View.VISIBLE
                row.text=(if(open) "▸ " else "▾ ")+detailSummary(key,v)
            }
            row.text="▾ "+detailSummary(key,v)
            val container=LinearLayout(this).apply{orientation=LinearLayout.VERTICAL}
            if(v is JSONObject) { for(k in v.keys()) container.addView(detailRow(k, v.opt(k), depth+1)) }
            else if(v is JSONArray) { for(i in 0 until v.length()) container.addView(detailRow("[$i]", v.opt(i), depth+1)) }
            row.tag=container
            val wrap=LinearLayout(this).apply{orientation=LinearLayout.VERTICAL; addView(row); addView(container)}
            // 默认只展开最外层：depth 0 展开，更深一律折叠
            if(depth>0) { container.visibility=View.GONE; row.text="▸ "+detailSummary(key,v) }
            return wrap
        }
        // 截断标记按草稿样式提示
        if(key=="_truncated" && v==true) { row.text="⚠ 内容过大，已截断"; row.setTextColor(getColor(R.color.amber)); return row }
        if(key=="_bytes") { row.text="$key · ${detailValueText(v)} 字节"; row.setTextColor(detailColor(v)); return row }
        if(key=="_text") { row.text="原文前段："+detailValueText(v); row.setTextColor(getColor(R.color.white)); return row }
        if(key=="_hint") { row.text="（静态资源 "+detailValueText(v)+"）"; row.setTextColor(getColor(R.color.muted)); return row }
        row.text="$key  "+detailValueText(v)
        row.setTextColor(detailColor(v))
        row.setTextIsSelectable(true)
        return row
    }
    /** 输入/输出两段：值非空时渲染成树，空值显示占位。 */
    private fun renderDetailField(parent:LinearLayout, title:String, value:Any?) {
        val head=TextView(this)
        head.text=title
        head.textSize=12f
        head.typeface=android.graphics.Typeface.DEFAULT_BOLD
        head.setTextColor(getColor(R.color.muted))
        head.setPadding(dp(6), dp(6), dp(6), dp(2))
        parent.addView(head)
        if(value==null || (value is JSONObject && value.length()==0)) {
            val empty=TextView(this)
            empty.text="（无）"
            empty.textSize=12f
            empty.setTextColor(getColor(R.color.muted))
            empty.setPadding(dp(12), dp(2), dp(6), dp(2))
            parent.addView(empty)
            return
        }
        parent.addView(detailRow("请求", value, 0))
    }
    private fun formatTimestamp(value:String?):String { if(value.isNullOrBlank()) return "—"; return try {
        if(value.endsWith("Z")) { val parser=SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss.SSSX",Locale.US); parser.timeZone=TimeZone.getTimeZone("UTC"); val date=try { parser.parse(value) } catch(_:Exception) { val p2=SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ssX",Locale.US); p2.timeZone=TimeZone.getTimeZone("UTC"); p2.parse(value) }; SimpleDateFormat("MM-dd HH:mm",Locale.US).format(date ?: Date()) }
        else { val norm=value.replace('T',' '); val date=try { SimpleDateFormat("yyyy-MM-dd HH:mm:ss.SSS",Locale.US).parse(norm) } catch(_:Exception) { SimpleDateFormat("yyyy-MM-dd HH:mm:ss",Locale.US).parse(norm) }; SimpleDateFormat("MM-dd HH:mm",Locale.US).format(date ?: Date()) }
    } catch(_:Exception) { value.take(19).replace('T',' ') } }
    private fun control(path:String, root: View? = null, id: String? = null){request("POST",path){_,e->runOnUiThread{Toast.makeText(this,if(e==null)"操作已完成" else "操作失败：$e",Toast.LENGTH_SHORT).show(); if(e==null && root!=null && id!=null) loadServiceState(root,id)}}}
    private fun request(method:String,path:String,done:(String?,String?)->Unit) = request(method,path,null,done)

    // body 非空时按 JSON 提交（改名、删除这类写操作要用）
    // 开屏探测定下的 resolvedBase 直接用，不再逐请求试地址——这也是点目录卡 3 秒的根因。
    private fun request(method:String,path:String,body:String?,done:(String?,String?)->Unit){executor.execute{
        // 开屏探测还没出结果就等它（最多 3 秒），保证第一批请求也用上已选定的地址
        try { baseReady.await(3, TimeUnit.SECONDS) } catch (_: InterruptedException) {}
        val base = resolvedBase
        if (base == null) { done(null, "未连接守护程序"); return@execute }
        try{val c=URL("$base$path").openConnection() as HttpURLConnection;c.requestMethod=method;c.connectTimeout=6000;c.readTimeout=10000;c.setRequestProperty("Accept","application/json");c.setRequestProperty("X-Android-ID",deviceId());if(body!=null){c.doOutput=true;c.setRequestProperty("Content-Type","application/json");c.outputStream.use{it.write(body.toByteArray(Charsets.UTF_8))}};val code=c.responseCode;val st=if(code in 200..299)c.inputStream else c.errorStream;val resp=st?.bufferedReader()?.use{it.readText()};if(code in 200..299){done(resp,null);return@execute};val msg=try{if(resp!=null)JSONObject(resp).optString("message").ifBlank{"HTTP $code"}else"HTTP $code"}catch(_:Exception){"HTTP $code"};if(resp!=null){done(resp,msg);return@execute};done(null,msg)}catch(e:Exception){done(null,e.message?:"网络错误")}}}
    // ---- 文件页（走控制面 /api/v1/files*：列目录、读文件、改名、删除） ----
    private data class Row(val name: String, val path: String, val dir: Boolean, val meta: String, val icon: String)
    private var filePath = ""
    private var fileParent: String? = null
    private var homePath = ""
    private var showHidden = false
    private lateinit var fileList: ListView
    private lateinit var fileRows: ArrayList<Row>
    private lateinit var fileMessage: TextView
    private lateinit var filePathBar: TextView
    private lateinit var fileUp: TextView
    private lateinit var rootsBar: LinearLayout

    /** 文件页常驻视图：pager 的一页，只建一次。 */
    private fun buildFilesPage(): View {
        val root = LayoutInflater.from(this).inflate(R.layout.page_files, null)
        fileMessage = root.findViewById(R.id.file_message); filePathBar = root.findViewById(R.id.file_path)
        // 底部状态条是浮在列表上的，给列表留出它自身高度的内边距，最后一行才不会被压住
        fileMessage.addOnLayoutChangeListener { _, _, top, _, bottom, _, _, _, _ ->
            val inset = bottom - top + dp(6)
            if (fileList.paddingBottom != inset) fileList.setPadding(fileList.paddingLeft, fileList.paddingTop, fileList.paddingRight, inset)
        }
        fileList = root.findViewById(R.id.file_list); rootsBar = root.findViewById(R.id.roots)
        fileRows = ArrayList()
        fileUp = root.findViewById(R.id.file_up)
        fileUp.setOnClickListener { fileParent?.let { loadDir(it) } }
        fileRefreshBtn = root.findViewById(R.id.file_refresh)
        fileRefreshBtn?.setOnClickListener { spin(it); loadDir(filePath) }
        root.findViewById<TextView>(R.id.file_hidden).setOnClickListener { showHidden = !showHidden; loadDir(filePath) }
        fileList.setOnItemClickListener { _, _, pos, _ -> val r = fileRows[pos]; if (r.dir) loadDir(r.path) else openFile(r.path, r.name) }
        fileList.setOnItemLongClickListener { _, _, pos, _ -> showRowMenu(fileRows[pos]); true }
        return root
    }

    /** 切到文件页：从覆盖页退出；已在同页且要求重载时刷新目录。 */
    private fun showFiles(reload: Boolean = false) {
        closeOverlay(); pageName = "files"; paintTabs("files")
        if (pager.currentItem != 1) pager.setCurrentItem(1, true) else if (reload) loadDir(filePath)
    }

    private fun loadDir(path: String) {
        if (!::fileMessage.isInitialized) return
        spin(fileRefreshBtn); fileMessage.text = "●  正在读取…"
        val query = if (path.isEmpty()) "" else "&path=" + enc(path)
        request("GET", "/api/v1/files?hidden=${if (showHidden) 1 else 0}$query") { body, error -> runOnUiThread {
            if (error != null) { fileMessage.text = "读取失败：$error"; return@runOnUiThread }
            val data = try { JSONObject(body!!) } catch (e: Exception) { fileMessage.text = "返回数据格式错误：${e.message}"; return@runOnUiThread }
            if (!data.optBoolean("ok")) { fileMessage.text = data.optString("message", "读取失败"); return@runOnUiThread }
            filePath = data.optString("path"); homePath = data.optString("home")
            fileParent = if (data.isNull("parent")) null else data.optString("parent")
            // 已经在最外层（没有上级）就把回退箭头藏掉，返回键直接退出应用
            fileUp.visibility = if (fileParent == null) View.INVISIBLE else View.VISIBLE
            filePathBar.text = pretty(filePath)
            paintRoots(data.optJSONArray("roots"))
            fileRows = ArrayList()
            val entries = data.optJSONArray("entries") ?: JSONArray()
            for (i in 0 until entries.length()) {
                val e = entries.getJSONObject(i)
                val meta = if (e.optBoolean("dir")) "目录 · " + e.optString("mtime") else e.optString("sizeText") + " · " + e.optString("mtime")
                fileRows.add(Row(e.optString("name"), e.optString("path"), e.optBoolean("dir"), meta, iconFor(e)))
            }
            fileList.adapter = object : ArrayAdapter<Row>(this, R.layout.file_row, R.id.row_name, fileRows) {
                override fun getView(pos: Int, convertView: View?, parent: ViewGroup): View {
                    val v = convertView ?: LayoutInflater.from(this@MainActivity).inflate(R.layout.file_row, parent, false)
                    val r = fileRows[pos]
                    v.findViewById<TextView>(R.id.row_icon).text = r.icon
                    v.findViewById<TextView>(R.id.row_name).text = r.name
                    v.findViewById<TextView>(R.id.row_meta).text = r.meta
                    v.findViewById<TextView>(R.id.row_chevron).visibility = if (r.dir) View.VISIBLE else View.INVISIBLE
                    return v
                }
            }
            fileList.setSelection(0)
            val extra = ArrayList<String>()
            val hiddenCount = data.optInt("hiddenCount")
            if (hiddenCount > 0) extra.add(if (showHidden) "含 $hiddenCount 个隐藏项" else "已藏 $hiddenCount 个隐藏项")
            if (data.optBoolean("truncated")) extra.add("条目过多，只显示前 ${data.optInt("count")} 个")
            if (data.optInt("denied") > 0) extra.add("${data.optInt("denied")} 个读不了")
            fileMessage.text = (if (fileRows.isEmpty()) "这个目录是空的" else "${fileRows.size} 项") + if (extra.isEmpty()) "" else " · " + extra.joinToString(" · ")
        } }
    }

    /** 弹框统一用页面同一套深色圆角面板样式。 */
    private fun showDialog(content: View): Dialog {
        val d = Dialog(this, R.style.AppDialog)
        d.setContentView(content)
        d.window?.setLayout((resources.displayMetrics.widthPixels * 0.86).toInt(), ViewGroup.LayoutParams.WRAP_CONTENT)
        return d
    }

    /** 长按文件行：改名或删除。 */
    private fun showRowMenu(r: Row) {
        val root = LayoutInflater.from(this).inflate(R.layout.dialog_menu, null)
        root.findViewById<TextView>(R.id.dg_title).text = r.name
        val items = root.findViewById<LinearLayout>(R.id.dg_items)
        val d = showDialog(root)
        addMenuItem(items, "重命名", getColor(R.color.white)) { d.dismiss(); promptRename(r) }
        addMenuItem(items, "删除", getColor(R.color.red)) { d.dismiss(); confirmDelete(r) }
        d.show()
    }

    private fun addMenuItem(bar: LinearLayout, label: String, color: Int, action: () -> Unit) {
        val item = LayoutInflater.from(this).inflate(R.layout.dialog_menu_item, bar, false) as TextView
        item.text = label; item.setTextColor(color); item.setOnClickListener { action() }
        bar.addView(item)
    }

    private fun promptRename(r: Row) {
        val root = LayoutInflater.from(this).inflate(R.layout.dialog_form, null)
        root.findViewById<TextView>(R.id.dg_title).text = "重命名"
        val input = root.findViewById<EditText>(R.id.dg_input)
        input.setText(r.name); input.setSelection(r.name.length)
        val d = showDialog(root)
        root.findViewById<TextView>(R.id.dg_cancel).apply { text = "取消"; setOnClickListener { d.dismiss() } }
        root.findViewById<TextView>(R.id.dg_ok).apply {
            text = "确定"
            setOnClickListener {
                val name = input.text.toString().trim()
                d.dismiss()
                if (name.isNotEmpty() && name != r.name)
                    mutate("/api/v1/files/rename", JSONObject().put("path", r.path).put("name", name).toString())
            }
        }
        d.window?.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE)
        d.show()
    }

    private fun confirmDelete(r: Row) {
        val root = LayoutInflater.from(this).inflate(R.layout.dialog_confirm, null)
        val d = showDialog(root)
        root.findViewById<TextView>(R.id.dg_title).text = "删除「${r.name}」？"
        root.findViewById<TextView>(R.id.dg_cancel).apply { text = "取消"; setOnClickListener { d.dismiss() } }
        root.findViewById<TextView>(R.id.dg_ok).apply {
            text = "删除"
            setOnClickListener { d.dismiss(); mutate("/api/v1/files/delete", JSONObject().put("path", r.path).toString()) }
        }
        d.show()
    }

    /** 发一次写请求，成功后刷新当前目录，失败把原因写在底部状态条。 */
    private fun mutate(api: String, body: String) {
        fileMessage.text = "●  正在处理…"
        request("POST", api, body) { _, error -> runOnUiThread {
            if (error != null) { fileMessage.text = "失败：$error"; return@runOnUiThread }
            loadDir(filePath)
        } }
    }

    private fun paintRoots(roots: JSONArray?) {
        rootsBar.removeAllViews()
        if (roots == null) return
        for (i in 0 until roots.length()) {
            val r = roots.getJSONObject(i)
            val on = r.optString("path") == filePath
            val chip = TextView(this)
            chip.text = r.optString("name"); chip.textSize = 12.5f; chip.isSelected = on
            chip.gravity = android.view.Gravity.CENTER
            chip.setTextColor(getColor(if (on) R.color.accent else R.color.muted))
            chip.setBackgroundResource(R.drawable.chip_bg)
            chip.setPadding(dp(12), 0, dp(12), 0)
            val lp = LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, dp(28))
            lp.marginStart = if (i == 0) 0 else dp(8); chip.layoutParams = lp
            val target = r.optString("path")
            chip.setOnClickListener { loadDir(target) }
            rootsBar.addView(chip)
        }
    }

    private fun openFile(path: String, name: String) {
        val root = LayoutInflater.from(this).inflate(R.layout.page_reader, null)
        val area = root.findViewById<TextView>(R.id.reader_text)
        val meta = root.findViewById<TextView>(R.id.reader_path)
        val rawBtn = root.findViewById<Button>(R.id.reader_raw)
        val scroll = root.findViewById<ScrollView>(R.id.reader_scroll)
        val web = root.findViewById<WebView>(R.id.reader_web)
        web.settings.javaScriptEnabled = true
        web.settings.allowFileAccess = false
        web.settings.allowContentAccess = false
        web.settings.builtInZoomControls = true
        web.settings.displayZoomControls = false
        web.webViewClient = WebViewClient()
        paintTabs("reader")
        root.findViewById<TextView>(R.id.reader_title).text = name
        meta.text = pretty(path); area.text = "正在读取…"
        root.findViewById<View>(R.id.reader_back).setOnClickListener { showFiles() }
        pageName = "reader"; mount(root)
        request("GET", "/api/v1/files/content?path=" + enc(path)) { text, error -> runOnUiThread {
            if (error != null) {
                val why = try { if (text != null) JSONObject(text).optString("error") else "" } catch (_: Exception) { "" }
                if (why == "not-a-file") { filePath = path; showFiles(reload = true); return@runOnUiThread }
                area.text = "读取失败：$error"; return@runOnUiThread
            }
            val data = try { JSONObject(text!!) } catch (e: Exception) { area.text = "返回数据格式错误：${e.message}"; return@runOnUiThread }
            if (!data.optBoolean("ok")) {
                if (data.optString("error") == "not-a-file") { filePath = path; showFiles(reload = true); return@runOnUiThread }
                area.text = data.optString("message", "读取失败"); return@runOnUiThread
            }
            val kind = data.optString("kind")
            if (kind != "text" && kind != "html") { area.text = data.optString("message", "这个文件不是文本"); rawBtn.visibility = View.GONE; return@runOnUiThread }
            val raw = data.optString("text"); val markdown = data.optBoolean("markdown")
            val note = ArrayList<String>(); note.add(data.optString("sizeText"))
            if (data.optBoolean("truncated")) note.add("只读到前 ${data.optInt("shownBytes")} 字节")
            meta.text = pretty(path) + " · " + note.joinToString(" · ")
            var rendered = markdown || kind == "html"
            fun paint() {
                if (kind == "html") {
                    web.visibility = if (rendered) View.VISIBLE else View.GONE
                    scroll.visibility = if (rendered) View.GONE else View.VISIBLE
                    if (rendered) web.loadDataWithBaseURL(null, raw, "text/html", "utf-8", null) else area.text = raw
                } else {
                    web.visibility = View.GONE; scroll.visibility = View.VISIBLE
                    area.text = if (rendered) renderMarkdown(raw) else raw
                }
                rawBtn.text = if (rendered) "看原文" else "看排版"
                rawBtn.setTextColor(getColor(if (rendered) R.color.accent else R.color.muted))
            }
            rawBtn.setOnClickListener { rendered = !rendered; paint() }
            if (!markdown && kind != "html") rawBtn.visibility = View.GONE
            paint()
        } }
    }

    private fun deviceId(): String = Settings.Secure.getString(contentResolver, Settings.Secure.ANDROID_ID) ?: "unknown"
    private fun pretty(path: String): String {
        if (homePath.isNotEmpty() && (path == homePath || path.startsWith("$homePath/"))) return "~" + path.substring(homePath.length)
        return path
    }
    private fun enc(value: String): String = URLEncoder.encode(value, "UTF-8")
    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()
    private fun iconFor(e: JSONObject): String {
        if (e.optBoolean("dir")) return "📁"
        return when (e.optString("suffix")) {
            ".md", ".markdown" -> "📝"
            ".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic" -> "🖼"
            ".mp4", ".mov", ".m4a" -> "🎬"
            ".mp3", ".wav", ".flac" -> "🎵"
            ".zip", ".tar", ".gz", ".dmg", ".apk", ".pkg" -> "📦"
            ".json", ".yaml", ".yml", ".toml", ".py", ".js", ".ts", ".kt", ".java", ".sh", ".html", ".css" -> "⚙️"
            else -> "📄"
        }
    }

    // ---- 极简 Markdown 排版：标题加粗放大、代码等宽、列表加圆点、引用变灰 ----
    private val mdInline = Regex("\\*\\*(.+?)\\*\\*|`([^`]+)`|\\[([^\\]]+)\\]\\(([^)]+)\\)")

    private fun emit(sb: SpannableStringBuilder, text: String, color: Int, bold: Boolean = false, mono: Boolean = false, italic: Boolean = false, scale: Float = 1f) {
        if (text.isEmpty()) return
        val start = sb.length; sb.append(text); val end = sb.length
        val flag = Spanned.SPAN_EXCLUSIVE_EXCLUSIVE
        sb.setSpan(ForegroundColorSpan(color), start, end, flag)
        if (bold) sb.setSpan(StyleSpan(android.graphics.Typeface.BOLD), start, end, flag)
        if (italic) sb.setSpan(StyleSpan(android.graphics.Typeface.ITALIC), start, end, flag)
        if (mono) sb.setSpan(TypefaceSpan("monospace"), start, end, flag)
        if (scale != 1f) sb.setSpan(RelativeSizeSpan(scale), start, end, flag)
    }

    private fun inlineMd(sb: SpannableStringBuilder, text: String, color: Int, bold: Boolean = false, italic: Boolean = false, scale: Float = 1f) {
        var last = 0
        for (m in mdInline.findAll(text)) {
            if (m.range.first > last) emit(sb, text.substring(last, m.range.first), color, bold = bold, italic = italic, scale = scale)
            val g = m.groupValues
            when {
                g[1].isNotEmpty() -> emit(sb, g[1], color, bold = true, scale = scale)
                g[2].isNotEmpty() -> emit(sb, g[2], getColor(R.color.accent), mono = true, scale = scale * 0.94f)
                else -> { emit(sb, g[3], getColor(R.color.accent), bold = bold, scale = scale); emit(sb, " (" + g[4] + ")", getColor(R.color.muted), mono = true, scale = scale * 0.8f) }
            }
            last = m.range.last + 1
        }
        if (last < text.length) emit(sb, text.substring(last), color, bold = bold, italic = italic, scale = scale)
    }

    private fun renderMarkdown(src: String): CharSequence {
        val sb = SpannableStringBuilder()
        val white = getColor(R.color.white); val muted = getColor(R.color.muted); val accent = getColor(R.color.accent)
        var inCode = false
        for (line in src.split("\n")) {
            val t = line.trimEnd()
            if (t.startsWith("```")) { inCode = !inCode; emit(sb, t, muted, mono = true, scale = 0.85f); sb.append("\n"); continue }
            if (inCode) { emit(sb, if (t.isEmpty()) " " else "   " + t, muted, mono = true, scale = 0.92f); sb.append("\n"); continue }
            val heading = Regex("^(#{1,6})\\s+(.*)$").find(t)
            if (heading != null) {
                if (sb.isNotEmpty()) sb.append("\n")
                val scale = when (heading.groupValues[1].length) { 1 -> 1.45f; 2 -> 1.25f; 3 -> 1.12f; else -> 1.0f }
                inlineMd(sb, heading.groupValues[2], white, bold = true, scale = scale); sb.append("\n"); continue
            }
            if (Regex("^\\s*[-*]{3,}\\s*$").matches(t)) { emit(sb, "────────────────────", muted); sb.append("\n"); continue }
            val quote = Regex("^>\\s?(.*)$").find(t)
            if (quote != null) { emit(sb, "▏ ", accent); inlineMd(sb, quote.groupValues[1], muted, italic = true); sb.append("\n"); continue }
            val bullet = Regex("^(\\s*)([-*+]|\\d+\\.)\\s+(.*)$").find(t)
            if (bullet != null) {
                val mark = bullet.groupValues[2]
                emit(sb, "  ".repeat(bullet.groupValues[1].length.coerceAtMost(3) + 1) + (if (mark.length == 1) "•" else mark) + " ", muted)
                inlineMd(sb, bullet.groupValues[3], white); sb.append("\n"); continue
            }
            if (t.startsWith("|")) { emit(sb, t, white, mono = true, scale = 0.86f); sb.append("\n"); continue }
            inlineMd(sb, t, white); sb.append("\n")
        }
        return sb
    }

    override fun onDestroy(){executor.shutdownNow();super.onDestroy()}
}
