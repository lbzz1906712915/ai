package boot;

import android.content.Context;

import java.lang.reflect.Field;
import java.lang.reflect.Method;

/**
 * 给扫描王的代码造一个能用的 Context，并注入 ApplicationHelper。
 *
 * 为什么需要：ImageProgressClient 的构造器要读 AppConfigJson（SharedPreferences），
 * 那条链路最终落到 ApplicationHelper 的 Context 上。app_process 里没有 Application，
 * 这个字段是空的，构造时就抛 UninitializedPropertyAccessException。
 *
 * 实测结论（CtxProbe2 已跑）：
 *   - ActivityThread.systemMain().getSystemContext() 能建出 ContextImpl，
 *     但它的包名是 "android"，getSharedPreferences 抛 "No data directory found
 *     for package android" —— 不能直接用。
 *   - 用它 createPackageContext("com.intsig.camscanner") 得到的包 Context 一切正常：
 *     SharedPreferences 可读、filesDir = /data/user/0/com.intsig.camscanner/files。
 *     这就是 AppConfigJson 真正读的那份配置，拿到的值与 App 里一致。
 *
 * 所以策略是：系统 Context 当底座 → 派生扫描王的包 Context → 注入 ApplicationHelper。
 * 读到的 AB 配置是真机的，不是我编的常量。
 */
public final class CsContext {
    /** 扫描王包名。AppConfigJson 的 prefs 在这个包的数据目录下。 */
    private static final String PKG = "com.intsig.camscanner";

    private static Context cached;

    /** 自查 Context 用：assets 里的 APK 与 so 位置，由 CsRun 传进来。 */
    private static String apkPath = "";
    private static String libDir = "";
    private static String dataDir = "/data/local/tmp/guard-scan/ctx";

    private CsContext() {
    }

    /** CsRun 调，告诉这里 APK / so / 私有数据目录在哪（卸载后靠这三个自造 Context）。 */
    public static void configure(String apk, String lib, String data) {
        if (apk != null && !apk.isEmpty()) {
            apkPath = apk;
        }
        if (lib != null && !lib.isEmpty()) {
            libDir = lib;
        }
        if (data != null && !data.isEmpty()) {
            dataDir = data;
        }
    }

    /**
     * 装好 Context 并注入扫描王。返回注入了哪个 Context（诊断用）。
     * 失败返回 null，调用方自行决定是否继续。
     */
    public static Context install() {
        if (cached != null) {
            return cached;
        }
        try {
            Context sys = systemContext();
            if (sys == null) {
                System.out.println("CTX3 没有系统 Context，放弃");
                return null;
            }
            Context app = packageContext(sys);
            Context use = app != null && usable(app) ? app : selfContext(sys);
            if (use == null) {
                System.out.println("CTX3 既没有包 Context 也造不出自查 Context，放弃");
                return null;
            }

            String where = inject(use);
            System.out.println("CTX3 注入 " + where + " pkg=" + safePkg(use)
                               + " filesDir=" + safeDir(use));

            // 同一份 Context 也给 ApplicationHelper 的另一个静态字段（混淆名 O0），
            // 有些路径走那边读。
            injectO0(use);

            // 扫描王还有一层 preference 单例：PreferenceUtil 的静态实例为 null 时，
            // LanguageUtil / AppSwitch 一碰就 NPE。它自己的初始化方法是
            // public static void <混淆名>(Context)，不硬编码方法名，按签名找。
            initPreferenceUtil(use);

            cached = use;
            return use;
        } catch (Throwable t) {
            System.out.println("CTX3 失败 " + t);
            return null;
        }
    }

    /** ActivityThread.systemMain().getSystemContext()。需要主线程有 Looper（Launcher 已备）。 */
    private static Context systemContext() {
        try {
            Class<?> at = Class.forName("android.app.ActivityThread");
            Object thread = at.getMethod("systemMain").invoke(null);
            Object ctx = at.getMethod("getSystemContext").invoke(thread);
            if (ctx instanceof Context) {
                return (Context) ctx;
            }
            System.out.println("CTX3 getSystemContext 返回 " + ctx);
            return null;
        } catch (Throwable t) {
            Throwable c = t.getCause() != null ? t.getCause() : t;
            System.out.println("CTX3 systemMain 失败 " + c);
            return null;
        }
    }

    /**
     * 派生扫描王的包 Context。
     *
     * 不加 CONTEXT_INCLUDE_CODE：只要资源和 SharedPreferences，不需要把它的
     * dex 再加载一遍（我们的 DexClassLoader 已经加载过了，重复加载没好处且有风险）。
     */
    private static Context packageContext(Context sys) {
        try {
            return sys.createPackageContext(PKG, Context.CONTEXT_IGNORE_SECURITY);
        } catch (Throwable t) {
            System.out.println("CTX3 createPackageContext(" + PKG + ") 失败 " + t);
            return null;
        }
    }

    /**
     * 到底能不能用：SharedPreferences 和 filesDir 都得真的能碰。
     *
     * 只判断 getPackageName 没用 —— 系统 Context 的包名是 android，看起来正常，
     * 一读 SharedPreferences 就抛 "No data directory found for package android"。
     */
    private static boolean usable(Context ctx) {
        try {
            ctx.getFilesDir();
        } catch (Throwable t) {
            System.out.println("CTX3 包 Context 的 filesDir 不可用 " + t);
            return false;
        }
        try {
            ctx.getSharedPreferences("guard_probe", Context.MODE_PRIVATE).getAll();
        } catch (Throwable t) {
            System.out.println("CTX3 包 Context 的 SharedPreferences 不可用 " + t);
            return false;
        }
        return true;
    }

    /**
     * 扫描王没装时的兜底：自造一个 Context（见 FsContext）。
     *
     * 与包 Context 的差别只有「读不到真机那份历史偏好」—— 全部走代码默认值。
     * 这正是卸载后必须成立的状态，所以这条路径要常态化验证，不能只当救急。
     */
    private static Context selfContext(Context sys) {
        try {
            java.io.File d = new java.io.File(dataDir);
            d.mkdirs();
            Context c = new FsContext(sys, d, apkPath, libDir);
            System.out.println("CTX3 用自造 Context dir=" + d.getAbsolutePath()
                               + " apk=" + apkPath);
            return c;
        } catch (Throwable t) {
            System.out.println("CTX3 自造 Context 失败 " + t);
            return null;
        }
    }

    /**
     * 注入 ApplicationHelper 的静态 Context 字段。
     *
     * 真实 dex 字段名（dexdump 核对，jadx 里的 f145297o8 是假名）：
     *   o8  public static Context   ← 主用
     *   O0  private static Context  ← 旁路
     * 字段名带全角字符，别手打，直接用 dexdump 取到的字面量。
     */
    private static String inject(Context ctx) {
        try {
            Class<?> ah = Class.forName("com.intsig.utils.ApplicationHelper");
            Field f = ah.getField("o8");
            f.set(null, ctx);
            return "ApplicationHelper.o8";
        } catch (Throwable t) {
            System.out.println("CTX3 注入 o8 失败 " + t);
            return "none";
        }
    }

    private static void injectO0(Context ctx) {
        try {
            Class<?> ah = Class.forName("com.intsig.utils.ApplicationHelper");
            Field f = ah.getDeclaredField("O0");
            f.setAccessible(true);
            f.set(null, ctx);
        } catch (Throwable ignored) {
            // 有的版本没有这个字段，不影响主路径
        }
    }

    /**
     * 初始化 PreferenceUtil 的静态单例。
     *
     * 源码里它叫 m124394Oooo8o0(Context)，但 dex 里是真混淆名，jadx 的 m 名是编的，
     * 不能硬编码。这里按签名找：public static void、恰好一个 Context 参数。
     * 找到几个就都调一遍（重复 init 无害，只是重建一次 SharedPreferences 包装）。
     */
    private static void initPreferenceUtil(Context ctx) {
        try {
            Class<?> pu = Class.forName("com.intsig.utils.PreferenceUtil");
            Method[] ms = pu.getMethods();
            int hit = 0;
            for (Method m : ms) {
                if (!java.lang.reflect.Modifier.isStatic(m.getModifiers())
                        || m.getReturnType() != void.class) {
                    continue;
                }
                Class<?>[] ps = m.getParameterTypes();
                if (ps.length == 1 && ps[0] == Context.class) {
                    m.invoke(null, ctx);
                    hit++;
                }
            }
            System.out.println("CTX3 PreferenceUtil 初始化方法命中 " + hit + " 个");
        } catch (Throwable t) {
            Throwable c = t.getCause() != null ? t.getCause() : t;
            System.out.println("CTX3 PreferenceUtil 初始化失败 " + c);
        }
    }

    private static String safePkg(Context c) {
        try {
            return c.getPackageName();
        } catch (Throwable t) {
            return "ERR";
        }
    }

    private static String safeDir(Context c) {
        try {
            java.io.File f = c.getFilesDir();
            return f == null ? "null" : f.getAbsolutePath();
        } catch (Throwable t) {
            return "ERR(" + t.getClass().getSimpleName() + ")";
        }
    }

    /** 给别处取用（例如需要 Context 才能构造的对象）。 */
    public static Context get() {
        return cached;
    }

    /**
     * 造一个 CsApplication 实例并塞进它自己的 Companion.lateinit 字段。
     *
     * 为什么需要：ImageProgressClient.checkDocDirection 会调
     *   CsApplication.Companion.getCsApplication()
     * 拿不到就抛 UninitializedPropertyAccessException。正常由 Application.onCreate 赋值，
     * app_process 下没有 Application，只能自己造。
     *
     * 造法：无参构造（Application 子类都有）+ attachBaseContext(包Context)，
     * 这样 getSharedPreferences/getFilesDir/getResources 都指向扫描王自己的数据。
     *
     * 字段名是混淆后的真名，按类型找：Companion 里类型为 CsApplication 的静态字段。
     */
    public static boolean installCsApplication() {
        if (cachedCsApp != null) {
            return true;
        }
        Context ctx = cached != null ? cached : install();
        if (ctx == null) {
            return false;
        }
        try {
            Class<?> ca = Class.forName("com.intsig.camscanner.launch.CsApplication");
            Object app = ca.getConstructor().newInstance();

            // 把 Context 挂上去（Application 继承 ContextWrapper）。
            // attachBaseContext 是 protected，必须 getDeclaredMethod + setAccessible。
            try {
                java.lang.reflect.Method ab = ca.getDeclaredMethod("attachBaseContext", Context.class);
                ab.setAccessible(true);
                ab.invoke(app, ctx);
            } catch (Throwable t) {
                Throwable c2 = t.getCause() != null ? t.getCause() : t;
                System.out.println("CTX3 attachBaseContext 失败 " + c2);
            }

            // lateinit csApplication 的宿主是 CsApplication 自身的静态字段
            // （源码 127 行 private static CsApplication f37734ooOo88，dex 里是真混淆名），
            // 不在 Companion 上。所以翻 CsApplication 和 Companion 两条继承链，
            // 按「静态 + 类型正好是 CsApplication」找，不硬编码字段名。
            Class<?> comp = Class.forName("com.intsig.camscanner.launch.CsApplication$Companion");
            int set = 0;
            StringBuilder seen = new StringBuilder();
            for (Class<?> k : new Class<?>[]{ca, comp}) {
                for (Class<?> c2 = k; c2 != null && c2 != Object.class; c2 = c2.getSuperclass()) {
                    for (java.lang.reflect.Field f : c2.getDeclaredFields()) {
                        boolean st = java.lang.reflect.Modifier.isStatic(f.getModifiers());
                        if (f.getType() == ca && st) {
                            seen.append(c2.getSimpleName()).append('.').append(f.getName()).append(' ');
                            f.setAccessible(true);
                            f.set(null, app);
                            set++;
                        }
                    }
                }
            }
            System.out.println("CTX3 注入的字段: " + seen);
            // 直接问它自己的 getter 现在能不能读到（getter 名是混淆的，按签名找）
            boolean readable = false;
            for (java.lang.reflect.Method mm : comp.getDeclaredMethods()) {
                if (java.lang.reflect.Modifier.isStatic(mm.getModifiers())
                        && mm.getReturnType() == ca && mm.getParameterTypes().length == 0) {
                    mm.setAccessible(true);
                    readable = mm.invoke(null) != null;
                    break;
                }
            }
            System.out.println("CTX3 CsApplication 注入字段 " + set + " 个，getter可读=" + readable);
            if (set == 0) {
                return false;
            }
            cachedCsApp = app;
            return true;
        } catch (Throwable t) {
            Throwable c = t;
            int depth = 0;
            while (c != null && depth < 6) {
                System.out.println("CTX3 CsApplication 实例化失败[" + depth + "] " + c);
                StackTraceElement[] st = c.getStackTrace();
                for (int i = 0; i < st.length && i < 6; i++) {
                    System.out.println("    at " + st[i]);
                }
                c = c.getCause();
                depth++;
            }
            return false;
        }
    }

    private static Object cachedCsApp;

    /** 诊断：确认注入后 AppConfigJson 真能读出值来（不猜，直接问它）。 */
    public static String verifyAppConfig() {
        try {
            Class<?> c = Class.forName("com.intsig.tsapp.sync.AppConfigJsonGet");
            Object inst = c.getMethod("INSTANCE").invoke(null);
            Object cfg = c.getMethod("getAppConfigJsonData").invoke(inst);
            if (cfg == null) {
                return "AppConfigJson=null";
            }
            Method[] ms = cfg.getClass().getMethods();
            StringBuilder sb = new StringBuilder("AppConfigJson 读到了，字段数=" + ms.length);
            // 挑几个我们关心的取出来看看
            sb.append(" trimParam=").append(getInt(cfg, "getTrim_image_boundary_param"));
            sb.append(" deShadow=").append(getStr(cfg, "getUsingNewDeShadow"));
            return sb.toString();
        } catch (Throwable t) {
            Throwable c = t.getCause() != null ? t.getCause() : t;
            return "AppConfigJson 失败 " + c;
        }
    }

    private static Object getInt(Object o, String name) {
        try {
            return o.getClass().getMethod(name).invoke(o);
        } catch (Throwable t) {
            return "?";
        }
    }

    private static Object getStr(Object o, String name) {
        try {
            return o.getClass().getMethod(name).invoke(o);
        } catch (Throwable t) {
            return "?";
        }
    }
}
