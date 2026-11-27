package boot;

import android.content.Context;
import android.content.SharedPreferences;
import android.content.res.Resources;

import java.lang.reflect.Constructor;
import java.lang.reflect.Method;

/**
 * 判定实验：app_process 下哪条路能拿到一个「真能用」的 Context。
 *
 * 背景：扫描王的 ImageProgressClient 构造时要读 AppConfigJson（SharedPreferences），
 * 那需要 ApplicationHelper.o8 是个可用 Context。app_process 里没有 Application，
 * ActivityThread.currentApplication() 是 null，systemMain() 会抛异常。
 *
 * 依次试四条路，每条都实测 getPackageName / getResources / getSharedPreferences：
 *   A. ActivityThread 私有构造 + getSystemContext()      —— ContextImpl.createSystemContext
 *   B. ActivityThread.systemMain().getSystemContext()     —— 常规写法，本机已失败，打印完整原因
 *   C. ContextImpl.createSystemContext(ActivityThread)    —— 直接建
 *   D. AppGlobals.getInitialApplication()                 —— 兜底
 *
 * 只做一件事：给出「能不能拿到 Context」的判决，不做别的。
 */
public final class CtxProbe2 {
    private CtxProbe2() {
    }

    public static Object find() {
        Object at = makeActivityThread();

        if (at != null) {
            Object ctx = callNoArg(at, "getSystemContext", true);
            if (probe("A: ActivityThread(私有构造).getSystemContext", ctx)) {
                return ctx;
            }
        }

        Object sysThread = callStatic("android.app.ActivityThread", "systemMain");
        if (sysThread != null) {
            Object ctx = callNoArg(sysThread, "getSystemContext", false);
            if (probe("B: systemMain().getSystemContext", ctx)) {
                return ctx;
            }
        }

        Object ctxImpl = makeContextImpl(at);
        if (probe("C: ContextImpl.createSystemContext", ctxImpl)) {
            return ctxImpl;
        }

        Object app = callStatic("android.app.AppGlobals", "getInitialApplication");
        if (probe("D: AppGlobals.getInitialApplication", app)) {
            return app;
        }

        System.out.println("CTX2 全部失败：没有可用 Context");
        return null;
    }

    private static Object makeActivityThread() {
        try {
            Class<?> c = Class.forName("android.app.ActivityThread");
            Constructor<?> ctor = c.getDeclaredConstructor();
            ctor.setAccessible(true);
            Object at = ctor.newInstance();
            System.out.println("CTX2 ActivityThread 私有构造成功 " + at.getClass().getName());
            return at;
        } catch (Throwable t) {
            System.out.println("CTX2 ActivityThread 私有构造失败 " + t);
            return null;
        }
    }

    private static Object makeContextImpl(Object at) {
        try {
            Class<?> ci = Class.forName("android.app.ContextImpl");
            for (Method m : ci.getDeclaredMethods()) {
                if (!"createSystemContext".equals(m.getName())) {
                    continue;
                }
                m.setAccessible(true);
                Object[] args = new Object[m.getParameterTypes().length];
                // 唯一参数是 ActivityThread；没有就传 null
                return m.invoke(null, args.length == 1 ? new Object[]{at} : args);
            }
            System.out.println("CTX2 找不到 ContextImpl.createSystemContext");
            return null;
        } catch (Throwable t) {
            System.out.println("CTX2 createSystemContext 失败 " + t);
            return null;
        }
    }

    private static Object callNoArg(Object target, String name, boolean setAccessible) {
        try {
            Method m = target.getClass().getMethod(name);
            if (setAccessible) {
                m.setAccessible(true);
            }
            return m.invoke(target);
        } catch (Throwable t) {
            Throwable c = t.getCause() != null ? t.getCause() : t;
            System.out.println("CTX2 " + name + " 失败 " + c);
            if (c != t) {
                StackTraceElement[] st = c.getStackTrace();
                for (int i = 0; i < st.length && i < 5; i++) {
                    System.out.println("    at " + st[i]);
                }
            }
            return null;
        }
    }

    private static Object callStatic(String cls, String name) {
        try {
            Class<?> c = Class.forName(cls);
            Method m = c.getMethod(name);
            m.setAccessible(true);
            return m.invoke(null);
        } catch (Throwable t) {
            Throwable c = t.getCause() != null ? t.getCause() : t;
            System.out.println("CTX2 " + cls + "." + name + " 失败 " + c);
            return null;
        }
    }

    /** 三条判据都过才算可用，缺一不可。 */
    private static boolean probe(String tag, Object ctx) {
        if (!(ctx instanceof Context)) {
            System.out.println("CTX2 " + tag + " -> " + (ctx == null ? "null" : ctx.getClass().getName()));
            return false;
        }
        Context c = (Context) ctx;
        StringBuilder sb = new StringBuilder("CTX2 " + tag + " 类=" + c.getClass().getName());
        boolean ok = true;

        try {
            sb.append(" pkg=").append(c.getPackageName());
        } catch (Throwable t) {
            sb.append(" pkg=ERR(").append(t.getClass().getSimpleName()).append(')');
            ok = false;
        }
        try {
            Resources r = c.getResources();
            sb.append(" res=").append(r != null ? "y" : "n");
            ok = ok && r != null;
        } catch (Throwable t) {
            sb.append(" res=ERR(").append(t.getClass().getSimpleName()).append(')');
            ok = false;
        }
        try {
            SharedPreferences sp = c.getSharedPreferences("guard_ctx_probe", Context.MODE_PRIVATE);
            sb.append(" sp=").append(sp != null ? "y" : "n");
            ok = ok && sp != null;
        } catch (Throwable t) {
            sb.append(" sp=ERR(").append(t).append(')');
            ok = false;
        }
        // 关键：能不能拿到扫描王包名的 Context（它才是 AppConfigJson 真正读的地方）
        try {
            Context pc = c.createPackageContext("com.intsig.camscanner",
                    Context.CONTEXT_INCLUDE_CODE | Context.CONTEXT_IGNORE_SECURITY);
            sb.append(" pkgCtx=").append(pc != null ? pc.getPackageName() : "null");
            try {
                sb.append(" pkgSp=").append(pc.getSharedPreferences("camscanner", Context.MODE_PRIVATE) != null ? "y" : "n");
            } catch (Throwable t2) {
                sb.append(" pkgSp=ERR(").append(t2).append(')');
            }
            try {
                sb.append(" filesDir=").append(pc.getFilesDir());
            } catch (Throwable t2) {
                sb.append(" filesDir=ERR(").append(t2).append(')');
            }
        } catch (Throwable t) {
            sb.append(" pkgCtx=ERR(").append(t).append(')');
        }
        sb.append(ok ? "  => 可用" : "  => 不可用");
        System.out.println(sb);
        return ok;
    }
}
