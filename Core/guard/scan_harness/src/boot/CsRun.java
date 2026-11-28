package boot;

import dalvik.system.DexClassLoader;

import java.io.File;
import java.lang.reflect.Method;

/**
 * 直接跑扫描王自己的 Java 编排层（不重写流程）。
 *
 * 与旧 harness 的区别：旧的是走 JNI 原语，自己串 decode/detect/crop/enhance/encode，
 * trim、去阴影、会话池、CPU 核数全靠猜；这里直接反射调它自己的 ScannerUtils /
 * ImageProgressClient，参数由它自己决定。
 */
public final class CsRun {
    private CsRun() {
    }

    /** Launcher 反射进来的入口。 */
    public static void run(DexClassLoader ld, String[] args) throws Exception {
        String libDir = arg(args, "--lib", "/data/local/tmp/guard-scan/lib");
        String license = arg(args, "--license", "");
        String jobfile = arg(args, "--batch", "");
        String single = arg(args, "--one", "");

        // 卸载扫描王后唯一的 Context 来源：APK + so + 私有数据目录。
        CsContext.configure(arg(args, "--apk", ""), libDir,
                            arg(args, "--ctxdir", "/data/local/tmp/guard-scan/ctx"));

        int init = CsBoot.boot(ld, libDir, license);
        System.out.println("INIT=" + init);
        if (init != 0) {
            System.out.println("BOOT_FAIL " + init);
            return;
        }

        // Context 层：扫描王的 ImageProgressClient 构造时要读 AppConfigJson（SharedPreferences）。
        // 系统 Context 的包名是 "android"，没有数据目录；派生出 com.intsig.camscanner 的包 Context
        // 才能读到真机那份 AB 配置。
        CsContext.install();
        CsContext.installCsApplication();
        System.out.println("CFG " + CsContext.verifyAppConfig());

        // threadContext 由它自己的 ScannerUtils.initThreadContext() 给
        Class<?> utils = ld.loadClass("com.intsig.camscanner.scanner.ScannerUtils");
        int tctx = ((Integer) utils.getMethod("initThreadContext").invoke(null)).intValue();
        System.out.println("THREAD_CTX=" + tctx);
        if (tctx < 0) {
            System.out.println("BOOT_FAIL threadContext=" + tctx);
            return;
        }

        if ("1".equals(arg(args, "--probe-quality", ""))) {
            QualityProbe.run(ld);
            System.out.println("END");
            System.out.flush();
            Runtime.getRuntime().halt(0);
        }

        if ("1".equals(arg(args, "--dump-methods", ""))) {
            MethodDump.run(ld);
            System.out.println("END");
            System.out.flush();
            Runtime.getRuntime().halt(0);
        }

        if ("1".equals(arg(args, "--dump-setters", ""))) {
            SetterDump.run(ld);
            System.out.println("END");
            System.out.flush();
            Runtime.getRuntime().halt(0);
        }

        if (!arg(args, "--probe-pref", "").isEmpty()) {
            PreferenceProbe.run(ld);
            System.out.println("END");
            System.out.flush();
            Runtime.getRuntime().halt(0);
        }

        if (!arg(args, "--probe-pair", "").isEmpty()) {
            PrefPairProbe.run(ld);
            System.out.println("END");
            System.out.flush();
            Runtime.getRuntime().halt(0);
        }

        if (!arg(args, "--probe-size", "").isEmpty()) {
            // --probe-size W,H,b0,b1,b2,b3,b4,b5,b6,b7
            String s = arg(args, "--probe-size", "");
            String[] q = s.split(",");
            int[] border = new int[8];
            for (int i = 0; i < 8; i++) {
                border[i] = Integer.parseInt(q[i + 2].trim());
            }
            SizeProbe.run(ld, tctx, Integer.parseInt(q[0].trim()),
                          Integer.parseInt(q[1].trim()), border);
            System.out.println("END");
            System.out.flush();
            Runtime.getRuntime().halt(0);
        }

        if (!single.isEmpty()) {
            String[] parts = single.split("\\|");
            String out = parts.length > 1 ? parts[1] : parts[0] + ".out.png";
            int mode = parts.length > 2 ? Integer.parseInt(parts[2]) : -1;
            boolean trim = parts.length <= 3 || !"0".equals(parts[3]);
            boolean appLike = parts.length <= 4 || !"0".equals(parts[4]);
            int jpeg = parts.length > 5 ? Integer.parseInt(parts[5]) : 0;
            boolean swap = parts.length > 6 && "1".equals(parts[6]);
            System.out.println("RESULT " + safeScan(ld, tctx, parts[0], out, mode, trim, appLike,
                                                   jpeg, swap));
        } else if (!jobfile.isEmpty()) {
            java.io.BufferedReader r = new java.io.BufferedReader(
                    new java.io.InputStreamReader(new java.io.FileInputStream(jobfile), "UTF-8"));
            String line;
            int ok = 0, fail = 0;
            while ((line = r.readLine()) != null) {
                line = line.trim();
                if (line.isEmpty() || line.startsWith("#")) {
                    continue;
                }
                // 每行：in|out|mode|trim|appLike
                String[] p = line.split("\\|");
                if (p.length < 2) {
                    fail++;
                    continue;
                }
                int mode = p.length > 2 ? Integer.parseInt(p[2]) : -1;
                boolean trim = p.length <= 3 || !"0".equals(p[3]);
                boolean appLike = p.length <= 4 || !"0".equals(p[4]);
                int jpeg = p.length > 5 ? Integer.parseInt(p[5]) : 0;
                boolean swap = p.length > 6 && "1".equals(p[6]);
                boolean twoPass = p.length > 7 && "1".equals(p[7]);
                boolean dewrap = p.length <= 8 || !"0".equals(p[8]);
                int borderApi = p.length > 9 ? Integer.parseInt(p[9]) : 0;
                int flags = p.length > 10 ? Integer.parseInt(p[10]) : 0;
                int aB = p.length > 11 ? Integer.parseInt(p[11]) : -1;
                int aC = p.length > 12 ? Integer.parseInt(p[12]) : -1;
                int aD = p.length > 13 ? Integer.parseInt(p[13]) : -1;
                String res;
                if (twoPass) {
                    // 第一趟：让它自己检测边框，拿到 border 四点（产物丢弃）
                    String probe = safeScan(ld, tctx, p[0], p[1] + ".pass1", mode, trim,
                                            appLike, jpeg, swap, null, dewrap, 0, flags);
                    int[] b = parseBorder(probe);
                    // 第二趟：把边框显式回喂，setNeedDetectBorder(false)，这是 App 的做法
                    res = safeScan(ld, tctx, p[0], p[1], mode, trim, appLike, jpeg, swap, b,
                                   dewrap, borderApi, flags, aB, aC, aD);
                    res = res.substring(0, res.length() - 1)
                          + ",\"pass1\":" + (b == null ? "null" : java.util.Arrays.toString(b))
                          + "}";
                } else {
                    res = safeScan(ld, tctx, p[0], p[1], mode, trim, appLike, jpeg, swap,
                                   null, dewrap, borderApi, flags, aB, aC, aD);
                }
                System.out.println("RESULT " + res);
                if (res.indexOf("\"ok\":true") >= 0) {
                    ok++;
                } else {
                    fail++;
                }
            }
            r.close();
            System.out.println("BATCH_DONE ok=" + ok + " fail=" + fail);
        } else {
            System.out.println("用法: --one <in>|<out>[|mode]  或  --batch <jobfile>");
        }

        try {
            utils.getMethod("destroyThreadContext", int.class).invoke(null, tctx);
        } catch (Throwable ignored) {
        }
        System.out.println("END");
        System.out.flush();

        // 必须显式退出：扫描王的 ThreadTimeOutChecker 用 java.util.Timer（非守护线程），
        // 管道跑完这些线程还活着，JVM 不会自己结束 —— 实测会一直挂着（20 分钟不退），
        // 端口层调用就会永久卡死。halt 不走 shutdown hook，避免它自己的退出逻辑再出岔子。
        Runtime.getRuntime().halt(0);
    }

    /**
     * 跑一张，异常不外抛。
     *
     * 为什么：`--batch` 里任何一张失败都不该让整个 JVM 挂掉 —— 旧行为是异常
     * 直接冒到 main，进程没了，`--batch` 后面的图一张都不跑，端口层也拿不到原因。
     * 这里把整条 cause 链压进 JSON，设备上只跑一次就能看到真正卡在哪。
     */
    /** 从结果 JSON 里取出 border 四点（`"border":[a,b,c,d,e,f,g,h]`）。 */
    static int[] parseBorder(String res) {
        int k = res.indexOf("\"border\":[");
        if (k < 0) {
            return null;
        }
        int e = res.indexOf(']', k);
        if (e < 0) {
            return null;
        }
        String[] parts = res.substring(k + 10, e).split(",");
        if (parts.length < 8) {
            return null;
        }
        int[] b = new int[8];
        try {
            for (int i = 0; i < 8; i++) {
                b[i] = Integer.parseInt(parts[i].trim());
            }
        } catch (NumberFormatException ex) {
            return null;
        }
        return b;
    }

    static String safeScan(DexClassLoader ld, int tctx, String in, String out, int mode,
                           boolean trim, boolean appLike) {
        return safeScan(ld, tctx, in, out, mode, trim, appLike, 0);
    }

    static String safeScan(DexClassLoader ld, int tctx, String in, String out, int mode,
                           boolean trim, boolean appLike, int jpegFactor) {
        return safeScan(ld, tctx, in, out, mode, trim, appLike, jpegFactor, false);
    }

    static String safeScan(DexClassLoader ld, int tctx, String in, String out, int mode,
                           boolean trim, boolean appLike, int jpegFactor, boolean swapSize) {
        return safeScan(ld, tctx, in, out, mode, trim, appLike, jpegFactor, swapSize, null);
    }

    static String safeScan(DexClassLoader ld, int tctx, String in, String out, int mode,
                           boolean trim, boolean appLike, int jpegFactor, boolean swapSize,
                           int[] border) {
        return safeScan(ld, tctx, in, out, mode, trim, appLike, jpegFactor, swapSize, border, true);
    }

    static String safeScan(DexClassLoader ld, int tctx, String in, String out, int mode,
                           boolean trim, boolean appLike, int jpegFactor, boolean swapSize,
                           int[] border, boolean dewrap) {
        return safeScan(ld, tctx, in, out, mode, trim, appLike, jpegFactor, swapSize, border,
                        dewrap, 0);
    }

    static String safeScan(DexClassLoader ld, int tctx, String in, String out, int mode,
                           boolean trim, boolean appLike, int jpegFactor, boolean swapSize,
                           int[] border, boolean dewrap, int borderApi) {
        return safeScan(ld, tctx, in, out, mode, trim, appLike, jpegFactor, swapSize, border,
                        dewrap, borderApi, 0);
    }

    static String safeScan(DexClassLoader ld, int tctx, String in, String out, int mode,
                           boolean trim, boolean appLike, int jpegFactor, boolean swapSize,
                           int[] border, boolean dewrap, int borderApi, int flags) {
        return safeScan(ld, tctx, in, out, mode, trim, appLike, jpegFactor, swapSize, border,
                        dewrap, borderApi, flags, -1, -1, -1);
    }

    static String safeScan(DexClassLoader ld, int tctx, String in, String out, int mode,
                           boolean trim, boolean appLike, int jpegFactor, boolean swapSize,
                           int[] border, boolean dewrap, int borderApi, int flags,
                           int argBright, int argContrast, int argDetail) {
        try {
            // scanOne 自己就返回带大括号的 JSON，这里不要再包一层
            return CsPipeline.scanOne(ld, tctx, in, out, mode, trim, appLike, jpegFactor,
                                      swapSize, border, dewrap, borderApi, flags,
                                      argBright, argContrast, argDetail);
        } catch (Throwable t) {
            StringBuilder sb = new StringBuilder("{\"ok\":false,\"error\":\"");
            sb.append(escape(t.getClass().getSimpleName())).append("\",\"input\":\"")
              .append(escape(in)).append("\",\"output\":\"").append(escape(out))
              .append("\",\"msg\":\"");
            Throwable c = t;
            int depth = 0;
            while (c != null && depth < 4) {
                if (depth > 0) {
                    sb.append(" <- ");
                }
                sb.append(escape(c.getClass().getSimpleName())).append(": ")
                  .append(escape(c.getMessage()));
                c = c.getCause();
                depth++;
            }
            return sb.append("\"}").toString();
        }
    }

    /**
     * 调它自己的 ScannerUtils.trimImageFWithS(threadCtx, in, out, null, rotate)。
     *
     * borders 传 null 时它自己走 getFullBorder（画面边界）——这正是要验证的
     * 「它自己的默认行为」，不是我给的参数。
     */
    static boolean runTrimF(Class<?> utils, int tctx, String in, String out) {
        long t0 = System.currentTimeMillis();
        try {
            Method m = utils.getMethod("trimImageFWithS", int.class, String.class,
                                       String.class, int[].class, int.class);
            Object r = m.invoke(null, tctx, in, out, null, 0);
            int code = ((Integer) r).intValue();
            File f = new File(out);
            System.out.println("RESULT {\"in\":\"" + in + "\",\"out\":\"" + out
                               + "\",\"code\":" + code
                               + ",\"bytes\":" + (f.isFile() ? f.length() : -1)
                               + ",\"costMs\":" + (System.currentTimeMillis() - t0) + "}");
            return f.isFile() && f.length() > 0;
        } catch (Throwable t) {
            Throwable c = t.getCause() != null ? t.getCause() : t;
            System.out.println("RESULT {\"in\":\"" + in + "\",\"ok\":false,\"error\":\""
                               + c.getClass().getSimpleName() + "\",\"msg\":\""
                               + escape(c.getMessage()) + "\"}");
            return false;
        }
    }

    static String arg(String[] a, String key, String dflt) {
        for (int i = 0; i < a.length - 1; i++) {
            if (key.equals(a[i])) {
                return a[i + 1];
            }
        }
        return dflt;
    }

    static String escape(String s) {
        if (s == null) {
            return "";
        }
        return s.replace("\\", "/").replace("\"", "'").replace("\n", " ");
    }
}
