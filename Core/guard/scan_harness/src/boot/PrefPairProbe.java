package boot;

import dalvik.system.DexClassLoader;

import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * 机械配对：找出 PreferenceHelper 每个静态 void(int) setter 对应哪个静态 int getter。
 *
 * 为什么这么做：dewarpImagePlane 的分支判据是 PreferenceHelper.〇000〇〇08()，
 * 当前返回 0 → 走最老的 CropDewarpImagePos（就是产生 2644x4064 拉伸的那条）。
 * 要换成新分支必须把它设成 1 或 2，但混淆后的 setter 名字与 getter 不同名，
 * 靠名字猜不可靠。做法：逐个 setter 写一个特征值 2，看哪个 getter 跟着变 2，
 * 再写回原值。MemPrefs 是纯内存实现，写偏好没有副作用。
 *
 * 只打印配对结果与最终是否复原，不改任何持久状态。
 */
public final class PrefPairProbe {
    private PrefPairProbe() {
    }

    public static void run(DexClassLoader ld) throws Exception {
        Class<?> ph = ld.loadClass("com.intsig.camscanner.util.PreferenceHelper");

        List<Method> getters = new ArrayList<Method>();
        for (Method m : ph.getMethods()) {
            if (Modifier.isStatic(m.getModifiers()) && m.getParameterTypes().length == 0
                    && m.getReturnType() == int.class) {
                getters.add(m);
            }
        }
        List<Method> setters = new ArrayList<Method>();
        for (Method m : ph.getMethods()) {
            if (!Modifier.isStatic(m.getModifiers())) {
                continue;
            }
            Class<?>[] ps = m.getParameterTypes();
            if (ps.length == 1 && ps[0] == int.class && m.getReturnType() == void.class) {
                setters.add(m);
            }
        }
        System.out.println("getters=" + getters.size() + " setters=" + setters.size());

        Map<String, Integer> base = new LinkedHashMap<String, Integer>();
        for (Method g : getters) {
            base.put(g.getName(), readInt(g));
        }

        for (Method s : setters) {
            // 用一个不与现有值冲突的特征值
            int probe = 7;
            boolean anySeven = false;
            for (int v : base.values()) {
                if (v == probe) {
                    anySeven = true;
                }
            }
            if (anySeven) {
                probe = 6;
            }
            try {
                s.invoke(null, probe);
            } catch (Throwable t) {
                System.out.println("  SET " + s.getName() + " 调用失败 "
                                   + t.getClass().getSimpleName());
                continue;
            }
            List<String> hit = new ArrayList<String>();
            for (Method g : getters) {
                if (readInt(g) == probe) {
                    hit.add(g.getName());
                }
            }
            // 复原
            for (Method g : getters) {
                for (String hn : hit) {
                    if (hn.equals(g.getName())) {
                        Integer old = base.get(hn);
                        try {
                            s.invoke(null, old == null ? 0 : old.intValue());
                        } catch (Throwable ignored) {
                        }
                    }
                }
            }
            if (!hit.isEmpty()) {
                System.out.println("PAIR " + s.getName() + "(int) -> " + hit);
            }
        }

        // 确认复原
        int drift = 0;
        for (Method g : getters) {
            Integer old = base.get(g.getName());
            if (old != null && readInt(g) != old.intValue()) {
                drift++;
            }
        }
        System.out.println("复原后偏离的 getter 数 = " + drift);

        // 打印目标 getter 的当前值与可写性
        String target = "〇000〇〇08";
        for (Method g : getters) {
            if (target.equals(g.getName())) {
                System.out.println("TARGET " + target + " = " + readInt(g));
            }
        }
    }

    private static int readInt(Method g) {
        try {
            return ((Integer) g.invoke(null)).intValue();
        } catch (Throwable t) {
            return -12345;
        }
    }
}
