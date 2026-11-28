package boot;

import dalvik.system.DexClassLoader;

import java.lang.reflect.Field;
import java.lang.reflect.Method;

/**
 * 探针：只列 ImageProgressClient 的 setter 与可写字段。
 *
 * 目的：输出几何被固定放大 1.29 倍（两次实测都一致），需要找出与
 * 「输出尺寸 / 去弯曲模型 / 裁边库版本」有关的旋钮，逐个做判决实验。
 */
public final class SetterDump {
    private SetterDump() {
    }

    public static void run(DexClassLoader ld) throws Exception {
        Class<?> c = ld.loadClass("com.intsig.camscanner.util.ImageProgressClient");
        System.out.println("SETTERS " + c.getName());
        for (Method m : c.getMethods()) {
            if (!m.getName().startsWith("set")) {
                continue;
            }
            StringBuilder sb = new StringBuilder("  S " + m.getReturnType().getSimpleName()
                                                  + " " + m.getName() + "(");
            Class<?>[] ps = m.getParameterTypes();
            for (int i = 0; i < ps.length; i++) {
                sb.append(i > 0 ? "," : "").append(ps[i].getSimpleName());
            }
            System.out.println(sb.append(")"));
        }
        for (Field f : c.getDeclaredFields()) {
            String n = f.getName();
            if (n.toLowerCase().contains("dimen")
                    || n.toLowerCase().contains("size")
                    || n.toLowerCase().contains("scale")
                    || n.toLowerCase().contains("dewarp")
                    || n.toLowerCase().contains("width")
                    || n.toLowerCase().contains("height")
                    || n.toLowerCase().contains("ratio")) {
                System.out.println("  F " + f.getType().getSimpleName() + " " + n
                                   + " = " + safeGet(f, null));
            }
        }
    }

    private static Object safeGet(Field f, Object o) {
        try {
            f.setAccessible(true);
            return f.get(o);
        } catch (Throwable t) {
            return "?";
        }
    }
}
