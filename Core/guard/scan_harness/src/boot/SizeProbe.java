package boot;

import dalvik.system.DexClassLoader;

import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;

/**
 * 探针：把引擎自己算尺寸的三个入口直接叫出来，打印它们的返回值。
 *
 * 背景：产物 2644x4064，而 border 四点上下边只有 2005/2640、左右 3147/3081。
 * 正确画布应约 2644x3500，纵向被放大了 1.29 倍。要判这个错误尺寸是谁给的：
 *   ScannerEngine.nativeDewarpImagePlaneForSize(rawW, rawH, tctx, border) → [W,H]
 *   ScannerUtils.getStructSize(tctx) → [W,H]（当前图像结构尺寸）
 * 只打印，不改任何东西。
 */
public final class SizeProbe {
    private SizeProbe() {
    }

    public static void run(DexClassLoader ld, int tctx, int rawW, int rawH, int[] border)
            throws Exception {
        Class<?> eng = ld.loadClass("com.intsig.scanner.ScannerEngine");
        System.out.println("== ScannerEngine 静态方法（名字含 Size/Dewarp/Plane/Trim）");
        for (Method m : eng.getMethods()) {
            if (!Modifier.isStatic(m.getModifiers())) {
                continue;
            }
            String n = m.getName();
            if (n.contains("Size") || n.contains("Dewarp") || n.contains("Plane")
                    || n.contains("Trim") || n.contains("Bound")) {
                StringBuilder sb = new StringBuilder("  " + n + "(");
                Class<?>[] ps = m.getParameterTypes();
                for (int i = 0; i < ps.length; i++) {
                    sb.append(i > 0 ? "," : "").append(ps[i].getSimpleName());
                }
                sb.append(") -> ").append(m.getReturnType().getSimpleName());
                System.out.println(sb);
            }
        }

        System.out.println("== 直接调用 nativeDewarpImagePlaneForSize");
        try {
            Method m = eng.getMethod("nativeDewarpImagePlaneForSize",
                                     int.class, int.class, int.class, int[].class);
            Object r = m.invoke(null, rawW, rawH, tctx, border);
            System.out.println("  " + rawW + "x" + rawH + " border=" + java.util.Arrays.toString(border)
                               + " -> " + java.util.Arrays.toString((int[]) r));
        } catch (Throwable t) {
            System.out.println("  失败 " + t);
        }

        System.out.println("== ScannerUtils.getStructSize(tctx)");
        try {
            Class<?> u = ld.loadClass("com.intsig.camscanner.scanner.ScannerUtils");
            Object r = u.getMethod("getStructSize", int.class).invoke(null, tctx);
            System.out.println("  -> " + java.util.Arrays.toString((int[]) r));
        } catch (Throwable t) {
            System.out.println("  失败 " + t);
        }

        System.out.println("== ScannerUtils.getFullBorder(0,0) / getScanBound 相关");
        Class<?> u = ld.loadClass("com.intsig.camscanner.scanner.ScannerUtils");
        for (Method m : u.getMethods()) {
            String n = m.getName();
            if (!Modifier.isStatic(m.getModifiers())
                    || !(n.contains("Bound") || n.contains("Struct"))) {
                continue;
            }
            StringBuilder sb = new StringBuilder("  " + n + "(");
            Class<?>[] ps = m.getParameterTypes();
            for (int i = 0; i < ps.length; i++) {
                sb.append(i > 0 ? "," : "").append(ps[i].getSimpleName());
            }
            sb.append(") -> ").append(m.getReturnType().getSimpleName());
            System.out.println(sb);
        }
        try {
            Object fb = u.getMethod("getFullBorder", int.class, int.class).invoke(null, rawW, rawH);
            System.out.println("  getFullBorder(" + rawW + "," + rawH + ") = "
                               + java.util.Arrays.toString((int[]) fb));
            Object nt = u.getMethod("isNeedTrim", int[].class, int[].class)
                    .invoke(null, border, fb);
            System.out.println("  isNeedTrim(border, full) = " + nt);

            // 引擎自己认为该裁成什么矩形 —— 这是 trimImage 日志里打印的那个值。
            int[][] fulls = {border, (int[]) fb};
            for (int[] f : fulls) {
                for (int flag = 0; flag <= 2; flag++) {
                    try {
                        Object sb = u.getMethod("getScanBound", int[].class, int[].class, int.class)
                                .invoke(null, border, f, flag);
                        System.out.println("  getScanBound(border, "
                                           + java.util.Arrays.toString(f) + ", " + flag + ") = "
                                           + java.util.Arrays.toString((int[]) sb));
                    } catch (Throwable t) {
                        System.out.println("  getScanBound(...," + flag + ") 失败 "
                                           + t.getClass().getSimpleName());
                    }
                }
            }
            Object sbf = u.getMethod("getScanBoundF", int[].class, int[].class)
                    .invoke(null, border, (int[]) fb);
            System.out.println("  getScanBoundF(border, full) = "
                               + java.util.Arrays.toString((int[]) sbf));
        } catch (Throwable t) {
            System.out.println("  getFullBorder/isNeedTrim 失败 " + t);
        }

        System.out.println("== ImageProgressClient 关键字段现值（新造一个客户端看默认值）");
        Class<?> cl = ld.loadClass("com.intsig.camscanner.util.ImageProgressClient");
        Object c = cl.getConstructor().newInstance();
        String[] fields = {"trimImageMaxSide", "autoScaleForEnhance", "mRawImageSize",
                "usingNewTrimLib", "correctionStrategy", "cropDewarpOpt", "mThreadContext"};
        for (String fn : fields) {
            try {
                Field f = cl.getDeclaredField(fn);
                f.setAccessible(true);
                System.out.println("  " + fn + " = " + f.get(c));
            } catch (Throwable t) {
                System.out.println("  " + fn + " -> " + t.getClass().getSimpleName());
            }
        }
    }
}
