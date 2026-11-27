package boot;

import android.content.Context;
import android.content.pm.PackageManager;
import android.content.SharedPreferences;

import java.lang.reflect.Field;
import java.lang.reflect.Method;

/**
 * 探针：app_process 下能不能拿到一个「真能用」的 Context。
 *
 * 为什么需要：扫描王的 ImageProgressClient 构造时要读 AppConfigJson（SharedPreferences），
 * 它要 ApplicationHelper.sContext。app_process 默认没有 Application，得自己造。
 *
 * 依次尝试：
 *   1. ActivityThread.currentApplication()      —— 常规进程里最强，app_process 下常为 null
 *   2. ActivityThread.systemMain().getSystemContext() —— 系统上下文
 *   3. ActivityThread.systemMain().getSystemUiContext()
 * 每个都验证三件事：getPackageName、getPackageManager、getSharedPreferences 是否可用。
 * 只有 SharedPreferences 真能读，后面的 AB 配置才有值。
 */
public final class CtxProbe {
    private CtxProbe() {
    }

    public static void run(String pkg) {
        try {
            Class<?> at = Class.forName("android.app.ActivityThread");

            Object app = tryCall(at, null, "currentApplication");
            report("currentApplication", app, pkg);

            Object thread = tryCall(at, null, "systemMain");
            if (thread != null) {
                Object sysCtx = tryCall(at, thread, "getSystemContext");
                report("systemMain.getSystemContext", sysCtx, pkg);
                Object uiCtx = tryCall(at, thread, "getSystemUiContext");
                report("systemMain.getSystemUiContext", uiCtx, pkg);
            } else {
                System.out.println("CTX systemMain -> null");
            }
        } catch (Throwable t) {
            System.out.println("CTX FAIL " + t);
        }
    }

    private static Object tryCall(Class<?> c, Object target, String name) {
        try {
            Method m = target == null ? c.getMethod(name) : c.getMethod(name);
            return m.invoke(target);
        } catch (Throwable t) {
            System.out.println("CTX " + name + " 失败 " + t.getClass().getSimpleName()
                               + ": " + t.getMessage());
            return null;
        }
    }

    private static void report(String tag, Object ctx, String pkg) {
        if (!(ctx instanceof Context)) {
            System.out.println("CTX " + tag + " -> " + (ctx == null ? "null" : ctx.getClass().getName()));
            return;
        }
        Context c = (Context) ctx;
        StringBuilder sb = new StringBuilder("CTX " + tag + " OK class=" + c.getClass().getName());
        try {
            sb.append(" pkg=").append(c.getPackageName());
        } catch (Throwable t) {
            sb.append(" pkg=ERR(").append(t.getClass().getSimpleName()).append(')');
        }
        try {
            PackageManager pm = c.getPackageManager();
            sb.append(" pm=").append(pm != null ? "y" : "n");
            sb.append(" ownPkgFound=").append(ownPackageVisible(pm, pkg));
        } catch (Throwable t) {
            sb.append(" pm=ERR(").append(t.getClass().getSimpleName()).append(')');
        }
        try {
            SharedPreferences sp = c.getSharedPreferences("guard_probe", Context.MODE_PRIVATE);
            sb.append(" sp=").append(sp != null ? "y" : "n");
        } catch (Throwable t) {
            sb.append(" sp=ERR(").append(t.getClass().getSimpleName()).append(')');
        }
        System.out.println(sb);
    }

    private static String ownPackageVisible(PackageManager pm, String pkg) {
        try {
            pm.getPackageInfo(pkg, 0);
            return "y";
        } catch (Throwable t) {
            return "n";
        }
    }

    /** 反射把 Context 塞进 ApplicationHelper.o8（真实 dex 字段名，public static）。 */
    public static boolean setAppContext(Object ctx) {
        try {
            Class<?> ah = Class.forName("com.intsig.utils.ApplicationHelper");
            Field f = ah.getField("o8");
            f.set(null, ctx);
            return true;
        } catch (Throwable t) {
            System.out.println("CTX set o8 失败 " + t);
            return false;
        }
    }
}
