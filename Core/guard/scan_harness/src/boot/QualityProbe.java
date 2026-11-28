package boot;

import dalvik.system.DexClassLoader;

import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.util.ArrayList;
import java.util.List;

/**
 * 探针：ImageProgressClient 上有没有「编码质量 / 输出格式」的旋钮。
 *
 * 为什么要查：成品锐度只剩 61%，而单纯把原图重压 JPEG q60 都能保留 77%。
 * 说明要么引擎的 quality 比 60 还低，要么多压了一次。扫描王的
 * `getImageQuality` 是按像素数给 60/70（Const 里），大图上很可能被压到 60。
 *
 * 只打印，不改任何东西。
 */
public final class QualityProbe {
    private QualityProbe() {
    }

    public static void run(DexClassLoader ld) throws Exception {
        probe(ld, "com.intsig.camscanner.util.ImageProgressClient");

        // Const 里的质量常量
        for (String cn : new String[]{
                "com.intsig.camscanner.Const",
                "com.intsig.camscanner.scanlibrary.Const",
                "com.intsig.camscanner.util.Const"}) {
            try {
                probeConst(ld, cn);
            } catch (Throwable ignored) {
            }
        }
    }

    private static void probe(DexClassLoader ld, String cn) throws Exception {
        Class<?> c = ld.loadClass(cn);
        System.out.println("PROBE class=" + cn + " ok");
        List<String> q = new ArrayList<>();
        for (Method m : c.getMethods()) {
            String n = m.getName().toLowerCase();
            if (n.contains("quality") || n.contains("format") || n.contains("compres")
                    || n.contains("png") || n.contains("jpeg") || n.contains("save")
                    || n.contains("encode")) {
                StringBuilder sb = new StringBuilder("  METHOD " + m.getName() + "(");
                Class<?>[] ps = m.getParameterTypes();
                for (int i = 0; i < ps.length; i++) {
                    sb.append(i > 0 ? "," : "").append(ps[i].getSimpleName());
                }
                sb.append(") -> ").append(m.getReturnType().getSimpleName());
                q.add(sb.toString());
            }
        }
        for (String s : q) {
            System.out.println(s);
        }
        System.out.println("  METHODS_HIT=" + q.size());

        for (Field f : c.getDeclaredFields()) {
            String n = f.getName().toLowerCase();
            if (n.contains("quality") || n.contains("format") || n.contains("png")
                    || n.contains("jpeg") || n.contains("compres")) {
                System.out.println("  FIELD " + f.getType().getSimpleName() + " "
                        + f.getName() + (Modifier.isStatic(f.getModifiers()) ? " (static)" : ""));
            }
        }
    }

    private static void probeConst(DexClassLoader ld, String cn) throws Exception {
        Class<?> c = ld.loadClass(cn);
        System.out.println("CONST class=" + cn);
        for (Field f : c.getDeclaredFields()) {
            String n = f.getName().toLowerCase();
            if (!n.contains("quality") && !n.contains("jpeg") && !n.contains("png")
                    && !n.contains("compres")) {
                continue;
            }
            f.setAccessible(true);
            Object v;
            try {
                v = f.get(null);
            } catch (Throwable t) {
                v = "<" + t.getClass().getSimpleName() + ">";
            }
            System.out.println("  " + f.getName() + " = " + v);
        }
        for (Method m : c.getMethods()) {
            String n = m.getName().toLowerCase();
            if (!n.contains("quality")) {
                continue;
            }
            StringBuilder sb = new StringBuilder("  STATIC " + m.getName() + "(");
            Class<?>[] ps = m.getParameterTypes();
            for (int i = 0; i < ps.length; i++) {
                sb.append(i > 0 ? "," : "").append(ps[i].getSimpleName());
            }
            sb.append(") -> ").append(m.getReturnType().getSimpleName());
            System.out.println(sb);
            if (Modifier.isStatic(m.getModifiers()) && ps.length == 0) {
                try {
                    System.out.println("      -> " + m.invoke(null));
                } catch (Throwable t) {
                    System.out.println("      -> <" + t.getClass().getSimpleName() + ">");
                }
            }
        }
    }
}
