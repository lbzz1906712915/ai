package com.lbzz.servicemanager

import android.os.Bundle
import android.provider.Settings
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.view.ViewTreeObserver
import android.widget.*
import androidx.activity.ComponentActivity
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone

class MainActivity : ComponentActivity() {
    private val executor = Executors.newSingleThreadExecutor()
    private val controlUrls = listOf("http://192.168.1.65:8888", "http://8.137.213.214:16178")
    private val fixed = listOf(Triple("practice", "Practice", 19531), Triple("harness", "Harness", 3080), Triple("tool-service", "工具", 18883), Triple("tunnel", "隧道", 10585))
    private lateinit var message: TextView
    private lateinit var list: LinearLayout
    override fun onCreate(state: Bundle?) { super.onCreate(state); showServices(); refresh() }
    private fun showServices() {
        val root = LayoutInflater.from(this).inflate(R.layout.page_services, null)
        message = root.findViewById(R.id.message); list = root.findViewById(R.id.service_list)
        root.findViewById<View>(R.id.refresh).setOnClickListener { refresh() }
        setContentView(root)
    }
    private fun refresh() { message.text = "●  正在刷新…"; request("GET", "/status") { body, error -> runOnUiThread {
        if (error != null) { message.text = "连接失败：$error"; return@runOnUiThread }
        try { val services = JSONObject(body!!).optJSONObject("services") ?: JSONObject(); list.removeAllViews(); var running=0; var bad=0
            fixed.forEach { (id,name,port) -> val s=services.optJSONObject(id); if(s?.optBoolean("running")==true) running++; if(s?.optBoolean("healthy")!=true) bad++; addCard(id,name,port,s) }
            message.text = "最近检查：刚刚 · $running/${fixed.size} 个服务运行中"; message.setTextColor(getColor(R.color.muted))
        } catch(e:Exception) { message.text="返回数据格式错误：${e.message}" }
    } } }
    private fun addCard(id:String,name:String,port:Int,s:JSONObject?) { val v=LayoutInflater.from(this).inflate(R.layout.service_card,list,false); val running=s?.optBoolean("running")==true; val healthy=s?.optBoolean("healthy")==true
        v.findViewById<TextView>(R.id.service_icon).text=name.take(1); v.findViewById<TextView>(R.id.service_name).text=name; v.findViewById<TextView>(R.id.service_detail).text=if(id=="practice") "前端 + 后端 · :$port" else "服务入口 · :$port"; v.findViewById<TextView>(R.id.service_status).apply { text=if(running) "运行中" else "已停止"; setTextColor(getColor(if(running) R.color.green else R.color.red)) }; v.findViewById<TextView>(R.id.service_health).text=if(healthy) "健康" else "需要关注"; v.setOnClickListener{showLogs(id,name,port)}; list.addView(v)
    }
    private fun showLogs(id:String,name:String,port:Int) { val root=LayoutInflater.from(this).inflate(R.layout.page_logs,null); root.findViewById<TextView>(R.id.log_title).text="$name · :$port"; loadServiceState(root, id); root.findViewById<View>(R.id.back).setOnClickListener{showServices();refresh()}; root.findViewById<View>(R.id.start).setOnClickListener{control("/api/v1/services/$id/start", root, id)}; root.findViewById<View>(R.id.stop).setOnClickListener{control("/api/v1/services/$id/stop", root, id)}; root.findViewById<View>(R.id.restart).setOnClickListener{control("/api/v1/services/$id/restart", root, id)}; val scroll=root.findViewById<ScrollView>(R.id.log_scroll); val logs=root.findViewById<LinearLayout>(R.id.log_list); var before=Int.MAX_VALUE; var loading=false; var earlier=true
        fun afterLayout(action:()->Unit){scroll.viewTreeObserver.addOnGlobalLayoutListener(object:ViewTreeObserver.OnGlobalLayoutListener{override fun onGlobalLayout(){scroll.viewTreeObserver.removeOnGlobalLayoutListener(this);action()}})}
        fun loadQuota(t:TextView,btn:Button){request("GET","/api/v1/tunnel/quota"){body,error->runOnUiThread{if(error!=null){t.text="-- GB";btn.text="签到";btn.isEnabled=false;return@runOnUiThread};try{val d=JSONObject(body!!);if(d.optBoolean("ok")){val sub=d.optJSONObject("subscription");val limit=sub?.optDouble("traffic_limit_gb",0.0)?:0.0;val used=sub?.optDouble("traffic_used_gb",0.0)?:0.0;val gift=d.optDouble("giftTrafficGb",0.0);t.text=if(!limit.isNaN()&&limit>0)"${"%.2f".format(((limit-used).coerceAtLeast(0.0))+gift)} GB" else "不限";val signed=d.optBoolean("signedInToday");btn.text=if(signed)"已签到" else "签到";btn.isEnabled=!signed;btn.alpha=if(signed)0.5f else 1f}else{t.text="-- GB";btn.text="签到";btn.isEnabled=false}}catch(_:Exception){t.text="-- GB";btn.text="签到";btn.isEnabled=false}}}}
        if(id=="tunnel"){val g=root as ViewGroup;val q=LayoutInflater.from(this).inflate(R.layout.view_quota,g,false);val qt=q.findViewById<TextView>(R.id.quota_traffic);val cb=q.findViewById<Button>(R.id.checkin);g.addView(q,g.indexOfChild(scroll));cb.setOnClickListener{request("POST","/api/v1/tunnel/checkin"){body,error->runOnUiThread{val msg=if(error!=null)"签到失败：$error" else try{JSONObject(body!!).optString("message","签到完成")}catch(_:Exception){"签到完成"};Toast.makeText(this,msg,Toast.LENGTH_SHORT).show();loadQuota(qt,cb)}}};loadQuota(qt,cb)}
        fun load(old:Boolean){if(loading||(old&&!earlier))return;loading=true;val c=if(before==Int.MAX_VALUE)"" else "&before=$before";request("GET","/api/v1/logs?port=$port&limit=20$c"){body,error->runOnUiThread{loading=false;if(error!=null){logs.addView(logRow("日志加载失败：$error"),0);return@runOnUiThread};try{val d=JSONObject(body!!);val a=d.optJSONArray("lines")?:JSONArray();val h=logs.height;before=d.optInt("nextBefore",0);earlier=d.optBoolean("hasEarlier",false);for(i in a.length()-1 downTo 0)logs.addView(logRow(a.getString(i)),0);if(!old)afterLayout{scroll.fullScroll(ScrollView.FOCUS_DOWN)}else afterLayout{scroll.scrollTo(0,(logs.height-h).coerceAtLeast(0))}}catch(e:Exception){logs.addView(logRow("日志解析失败：${e.message}"),0)}}}}
        root.findViewById<View>(R.id.refresh_logs).setOnClickListener{before=Int.MAX_VALUE;earlier=true;logs.removeAllViews();load(false)};scroll.setOnScrollChangeListener{_:View, _:Int,y:Int, _:Int, _:Int->if(y<60)load(true)};setContentView(root);load(false)
    }
    private fun loadServiceState(root: View, id: String) { request("GET", "/status") { body, _ -> runOnUiThread { val state=root.findViewById<TextView>(R.id.log_state); val running=try { JSONObject(body!!).optJSONObject("services")?.optJSONObject(id)?.optBoolean("running")==true } catch(_:Exception) { false }; state.text=if(running) "● 运行中" else "● 已停止"; state.setTextColor(getColor(if(running) R.color.green else R.color.red)) } } }
    private fun logRow(raw:String):View {
        val view=LayoutInflater.from(this).inflate(R.layout.log_row,null)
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
        type.setTextColor(getColor(when(kind){"GET"->R.color.red;"POST"->R.color.green;"PUT","PATCH"->R.color.amber;"DELETE"->R.color.purple;"OPTIONS","HEAD"->R.color.accent;"错误"->R.color.red;"警告"->R.color.amber;"守护"->R.color.purple;"连接"->R.color.green;else->R.color.muted}))
        val cleaned=if(endpoint==null){ val stripped=Regex("^\\[[IWE]\\] \\[[^\\]]*\\]\\s*").replace(body,"").replace(Regex("\\[[0-9a-f]{16}\\]\\s*"),"").trim(); stripped.ifBlank { body.trim() } } else endpoint
        message.text=(cleaned.removePrefix("[错误] ").removePrefix("[警告] ").trim())
        return view
    }
    private fun formatTimestamp(value:String?):String { if(value.isNullOrBlank()) return "—"; return try {
        if(value.endsWith("Z")) { val parser=SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss.SSSX",Locale.US); parser.timeZone=TimeZone.getTimeZone("UTC"); val date=try { parser.parse(value) } catch(_:Exception) { val p2=SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ssX",Locale.US); p2.timeZone=TimeZone.getTimeZone("UTC"); p2.parse(value) }; SimpleDateFormat("MM-dd HH:mm",Locale.US).format(date ?: Date()) }
        else { val norm=value.replace('T',' '); val date=try { SimpleDateFormat("yyyy-MM-dd HH:mm:ss.SSS",Locale.US).parse(norm) } catch(_:Exception) { SimpleDateFormat("yyyy-MM-dd HH:mm:ss",Locale.US).parse(norm) }; SimpleDateFormat("MM-dd HH:mm",Locale.US).format(date ?: Date()) }
    } catch(_:Exception) { value.take(19).replace('T',' ') } }
    private fun control(path:String, root: View? = null, id: String? = null){request("POST",path){_,e->runOnUiThread{Toast.makeText(this,if(e==null)"操作已完成" else "操作失败：$e",Toast.LENGTH_SHORT).show(); if(e==null && root!=null && id!=null) loadServiceState(root,id)}}}
    private fun request(method:String,path:String,done:(String?,String?)->Unit){executor.execute{var last="网络错误";for(base in controlUrls){try{val c=URL("$base$path").openConnection() as HttpURLConnection;c.requestMethod=method;c.connectTimeout=6000;c.readTimeout=10000;c.setRequestProperty("Accept","application/json");c.setRequestProperty("X-Android-ID",(Settings.Secure.getString(contentResolver,Settings.Secure.ANDROID_ID) ?: "unknown"));val code=c.responseCode;val st=if(code in 200..299)c.inputStream else c.errorStream;val body=st?.bufferedReader()?.use{it.readText()};if(code in 200..299){done(body,null);return@execute};last="HTTP $code"}catch(e:Exception){last=e.message?:"网络错误"}};done(null,last)}}
    override fun onDestroy(){executor.shutdownNow();super.onDestroy()}
}
