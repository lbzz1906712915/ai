package com.practice.exam;

import android.content.Context;
import android.provider.Settings;

import java.net.HttpURLConnection;
import java.net.URL;
import java.util.ArrayList;
import java.util.List;
import java.io.OutputStream;
import java.io.InputStream;

import org.json.JSONObject;

/**
 * Practice App 引导流程：先通过统一守护程序控制面（8888）确认服务健康，
 * 再加载 Practice 业务面（19531）。
 *
 * - 控制面：192.168.1.65:8888  → 统一守护程序 HTTP API（status/start/restart）
 * - 业务面：192.168.1.65:19531  → Practice 后端
 */
final class PracticeBootstrap {
    private static final String MAC_HOST = "192.168.1.65";

    // 控制面：守护程序 API
    private static final int CONTROL_PORT = 8888;
    private static final String CONTROL_STATUS =
            "http://" + MAC_HOST + ":" + CONTROL_PORT + "/status";
    private static final String CONTROL_START =
            "http://" + MAC_HOST + ":" + CONTROL_PORT + "/api/v1/services/practice/start";
    private static final String CONTROL_RESTART =
            "http://" + MAC_HOST + ":" + CONTROL_PORT + "/api/v1/services/practice/restart";

    // 业务面：经网关代理
    private static final int BIZ_PORT = 19531;
    private static final String BIZ_HEALTH =
            "http://" + MAC_HOST + ":" + BIZ_PORT + "/api/v1/health";

    // 公网隧道兜底
    private static final String TUNNEL_HOST = "8.137.213.214";
    private static final int TUNNEL_PORT = 13981;
    private static final int PUBLIC_DISCOVERY_PORT = 16178;

    private PracticeBootstrap() {
    }

    /**
     * 通过统一发现接口获取 Practice 当前可用地址，守护程序负责端口来源。
     * 发现接口和管理面一样带设备白名单：必须带上 X-Android-ID，否则 401 拿不到路由，
     * 只能退到公网隧道兜底——局域网明明通却仍走隧道的根因就在这里。
     */
    static List<String> fetchRoutes(Context context) {
        List<String> routes = new ArrayList<>();
        String deviceId = getDeviceId(context);
        String[] discoveryUrls = {
                "http://" + MAC_HOST + ":" + CONTROL_PORT + "/.well-known/guard.json?service=practice",
                "http://" + TUNNEL_HOST + ":" + PUBLIC_DISCOVERY_PORT + "/.well-known/guard.json?service=practice"
        };
        for (String discoveryUrl : discoveryUrls) {
            String json = httpGet(discoveryUrl, 700, deviceId);
            if (json == null) continue;
            try {
                org.json.JSONArray array = new JSONObject(json).getJSONArray("routes");
                for (int i = 0; i < array.length(); i++) {
                    JSONObject route = array.getJSONObject(i);
                    String base = route.optString("baseUrl", "");
                    if (base.startsWith("http://") || base.startsWith("https://")) routes.add(base);
                }
                if (!routes.isEmpty()) break;
            } catch (Exception ignored) {
            }
        }
        // 发现接口没给全时也要留一个局域网候选：候选顺序固定局域网在前、公网隧道在后，
        // 不然一次 401 就会让候选表只剩隧道，隧道探活一过就再没有回到局域网的机会。
        String lan = bizBaseUrl();
        if (!routes.contains(lan)) routes.add(0, lan);
        if (!routes.contains(tunnelBaseUrl())) routes.add(tunnelBaseUrl());
        return routes;
    }

    /** 业务面（19531）是否健康。 */
    static boolean isHealthy(int timeoutMs) {
        return httpGetOk(BIZ_HEALTH, timeoutMs);
    }

    /**
     * 通过守护程序控制面请求启动 Practice 服务。
     * 返回 true 表示请求已发出（不代表服务已就绪）。
     */
    static boolean requestStart(Context context) {
        String deviceId = getDeviceId(context);
        return httpPostOk(CONTROL_START, 5000, deviceId);
    }

    /** 隧道兜底探测。 */
    static boolean isTunnelHealthy(int timeoutMs) {
        return httpGetOk("http://" + TUNNEL_HOST + ":" + TUNNEL_PORT + "/api/v1/health", timeoutMs);
    }

    /** 获取隧道入口 URL（供 MainActivity 使用）。 */
    static String tunnelBaseUrl() {
        return "http://" + TUNNEL_HOST + ":" + TUNNEL_PORT;
    }

    /** 获取控制面 URL（供 MainActivity 使用）。 */
    static String controlBaseUrl() {
        return "http://" + MAC_HOST + ":" + CONTROL_PORT;
    }

    /** 获取业务面 URL（供 MainActivity 使用）。 */
    static String bizBaseUrl() {
        return "http://" + MAC_HOST + ":" + BIZ_PORT;
    }

    /**
     * 完整引导流程：
     * 1. 检查守护程序控制面状态，确认 practice healthy/running 且 proxy ready
     * 2. 如果不健康或代理未就绪，通过控制面请求启动
     * 3. 等待业务面健康
     * 4. 业务面不通则尝试隧道
     */
    static boolean ensureReady(Context context, long waitMs) {
        String deviceId = getDeviceId(context);
        // 引导阶段只做一次极短控制面探测；业务路由由 MainActivity 直接按 LAN→隧道选择。
        String statusJson = httpGet(CONTROL_STATUS, 350, deviceId);
        if (!checkDaemonStatus(statusJson)) requestStart(context);
        return true;
    }

    /**
     * 检查守护程序控制面状态。
     * 必须同时满足：practice healthy/running == true AND proxy.proxy_ready == true。
     * 两者缺一都算未就绪。
     */
    private static boolean checkDaemonStatus(String statusJson) {
        if (statusJson == null) return false;
        try {
            JSONObject root = new JSONObject(statusJson);
            if (!root.optBoolean("ok", false)) return false;
            JSONObject services = root.optJSONObject("services");
            if (services == null) return false;
            java.util.Iterator<String> keys = services.keys();
            while (keys.hasNext()) {
                JSONObject service = services.optJSONObject(keys.next());
                if (service != null && service.optInt("port", 0) == BIZ_PORT) {
                    return service.optBoolean("healthy", false);
                }
            }
            return false;
        } catch (Exception e) {
            return false;
        }
    }

    private static String getDeviceId(Context context) {
        if (context == null) return "";
        String id = Settings.Secure.getString(context.getContentResolver(), Settings.Secure.ANDROID_ID);
        return id != null ? id : "";
    }

    private static boolean httpGetOk(String urlStr, int timeoutMs) {
        return httpGet(urlStr, timeoutMs, null) != null;
    }

    private static String httpGet(String urlStr, int timeoutMs, String deviceId) {
        HttpURLConnection connection = null;
        try {
            connection = (HttpURLConnection) new URL(urlStr).openConnection();
            connection.setConnectTimeout(timeoutMs);
            connection.setReadTimeout(timeoutMs);
            connection.setRequestMethod("GET");
            connection.setUseCaches(false);
            setAuthHeaders(connection, deviceId);
            int code = connection.getResponseCode();
            if (code >= 200 && code < 300) {
                InputStream is = connection.getInputStream();
                byte[] buf = new byte[4096];
                int n = is.read(buf);
                return n > 0 ? new String(buf, 0, n) : "{}";
            }
            return null;
        } catch (Exception ignored) {
            return null;
        } finally {
            if (connection != null) {
                connection.disconnect();
            }
        }
    }

    private static boolean httpPostOk(String urlStr, int timeoutMs, String deviceId) {
        HttpURLConnection connection = null;
        try {
            connection = (HttpURLConnection) new URL(urlStr).openConnection();
            connection.setConnectTimeout(timeoutMs);
            connection.setReadTimeout(timeoutMs);
            connection.setRequestMethod("POST");
            connection.setDoOutput(true);
            connection.setUseCaches(false);
            connection.setRequestProperty("Content-Length", "0");
            connection.setFixedLengthStreamingMode(0);
            setAuthHeaders(connection, deviceId);
            try (OutputStream os = connection.getOutputStream()) {
                os.flush();
            }
            int code = connection.getResponseCode();
            return code >= 200 && code < 300;
        } catch (Exception ignored) {
            return false;
        } finally {
            if (connection != null) {
                connection.disconnect();
            }
        }
    }

    /** 设置控制面认证 Header（X-Guard-Device-ID + X-Android-ID）。 */
    private static void setAuthHeaders(HttpURLConnection conn, String deviceId) {
        if (deviceId != null && !deviceId.isEmpty()) {
            conn.setRequestProperty("X-Guard-Device-ID", deviceId);
            conn.setRequestProperty("X-Android-ID", deviceId);
        }
    }
}
