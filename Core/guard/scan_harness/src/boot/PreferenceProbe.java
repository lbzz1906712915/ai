package boot;

import dalvik.system.DexClassLoader;

import java.lang.reflect.Method;
import java.lang.reflect.Modifier;

/**
 * 探针：去弯曲真正的分支开关是 PreferenceHelper 里一个静态无参 int getter。
 *
 * 依据（ScannerUtils.dewarpImagePlane 字节码）：
 *   v7 = PreferenceHelper.〇000〇〇08()          // 静态无参，返 int
 *   if (v7 == 2)  CurveCropDewarpImagePos2       // 曲线展开
 *   else if (v7 == 1) CropDewarpImagePos2
 *   else          CropDewarpImagePos             // 我们一直走这条
 *
 * 所以要找到：这个 getter 当前返回什么、以及它的对应 setter 叫什么。
 * 只打印，不改值。
 */
public final class PreferenceProbe {
    private PreferenceProbe() {
    }

    public static void run(DexClassLoader ld) throws Exception {
        Class<?> ph = ld.loadClass("com.intsig.camscanner.util.PreferenceHelper");
        System.out.println("== PreferenceHelper 静态无参 int getter（候选去弯曲开关）");
        for (Method m : ph.getMethods()) {
            if (!Modifier.isStatic(m.getModifiers()) || m.getParameterTypes().length != 0
                    || m.getReturnType() != int.class) {
                continue;
            }
            Object v;
            try {
                v = m.invoke(null);
            } catch (Throwable t) {
                v = "<" + t.getClass().getSimpleName() + ">";
            }
            System.out.println("  int " + m.getName() + "() = " + v);
        }

        System.out.println("== 静态 setter（单个 int 参数）候选");
        StringBuilder sb = new StringBuilder();
        for (Method m : ph.getMethods()) {
            if (!Modifier.isStatic(m.getModifiers())) {
                continue;
            }
            Class<?>[] ps = m.getParameterTypes();
            if (ps.length == 1 && ps[0] == int.class && m.getReturnType() == void.class) {
                sb.append("  void ").append(m.getName()).append("(int)\n");
            }
        }
        System.out.print(sb);
    }
}
