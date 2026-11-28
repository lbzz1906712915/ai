package boot;

import dalvik.system.DexClassLoader;

import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;

/**
 * 探针：ImageProgressClient 全量方法表。
 *
 * 目的：找出「边框 / 输出尺寸」相关的 setter。当前症状是产物被纵向拉伸 44%
 * （ORB 同构矩阵尺度 x=1.336 y=1.769），高度 4064 几乎等于原图 4096，
 * 说明输出画布尺寸不是按真实纸面长宽算的。App 拍照链路会把相机阶段算好的
 * 边框显式传进来，我们只开了自检，很可能缺了这一项。
 */
public final class MethodDump {
    private MethodDump() {
    }

    public static void run(DexClassLoader ld) throws Exception {
        Class<?> c = ld.loadClass("com.intsig.camscanner.util.ImageProgressClient");
        System.out.println("DUMP " + c.getName());
        for (Method m : c.getMethods()) {
            if (m.getDeclaringClass() == Object.class) {
                continue;
            }
            StringBuilder sb = new StringBuilder("  M " + m.getReturnType().getSimpleName()
                                                  + " " + m.getName() + "(");
            Class<?>[] ps = m.getParameterTypes();
            for (int i = 0; i < ps.length; i++) {
                sb.append(i > 0 ? "," : "").append(ps[i].getSimpleName());
            }
            sb.append(")");
            System.out.println(sb);
        }
        for (Field f : c.getDeclaredFields()) {
            System.out.println("  F " + f.getType().getSimpleName() + " " + f.getName()
                               + (Modifier.isStatic(f.getModifiers()) ? " static" : ""));
        }
    }
}
