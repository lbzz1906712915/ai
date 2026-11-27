package boot;

import dalvik.system.DexClassLoader;

import java.io.File;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;

/**
 * 用扫描王自己的 ImageProgressClient 跑完整扫描链路。
 *
 * 这是 v2 的核心：不再自己串 JNI，直接调它的编排方法 executeProgress。
 * 它内部按 App 的真实顺序执行：
 *   prepareParams → decodeImage → checkDocDirection → deBlurImage
 *   → rotateBeforeTrim → checkAndDetectImageBorder → detectImageCurveBorder
 *   → rotateBorderAndRawImage → autoScaleBeforeEnhance → trimImage
 *   → deMoireImage → detectRotation → doImageDetectService → rotateImage
 *   → enhanceImage → saveImage
 * 参数（trim、去阴影、摩尔纹、CPU 核数、superFilter）全部由它自己决定。
 *
 * 调用方式（链式建造器，反射逐条调）：
 *   new ImageProgressClient()
 *     .createFromParcel 不用 → 直接 new
 *     .setSrcImagePath(in)
 *     .setSaveImagePath(out)
 *     .setMThreadContext(ctx)
 *     .setEnhanceMode(mode)
 *     .enableTrim(true)
 *     .setNeedDetectBorder(true)
 *     .setNeedCropDewrap(true)
 *     ...
 *     .executeProgress(uuid)
 */
public final class CsPipeline {
    private CsPipeline() {
    }

    private static Object newClient(DexClassLoader ld) throws Exception {
        Class<?> c = ld.loadClass("com.intsig.camscanner.util.ImageProgressClient");
        return c.getConstructor().newInstance();
    }

    /** 链式 setter 统一调用：返回同一个 client（有些是 void）。 */
    private static Object set(Object client, String name, Class<?>[] types, Object... vals)
            throws Exception {
        Method m;
        try {
            m = client.getClass().getMethod(name, types);
        } catch (NoSuchMethodException e) {
            return client;
        }
        Object r = m.invoke(client, vals);
        return r == null ? client : r;
    }

    private static Object setBool(Object c, String n, boolean v) throws Exception {
        return set(c, n, new Class<?>[]{boolean.class}, v);
    }

    private static Object setInt(Object c, String n, int v) throws Exception {
        return set(c, n, new Class<?>[]{int.class}, v);
    }

    private static Object setStr(Object c, String n, String v) throws Exception {
        return set(c, n, new Class<?>[]{String.class}, v);
    }

    /**
     * 跑一张。mode 是扫描王的 enhanceMode 数字码；-1 表示用它的默认。
     * 返回 executeProgress 后的诊断串（读它的 getter，不自己猜）。
     */
    public static String scanOne(DexClassLoader ld, int tctx, String in, String out, int mode)
            throws Exception {
        return scanOne(ld, tctx, in, out, mode, true);
    }

    /**
     * 跑一张。`trim=false` 时关掉裁边（保留原画面），对应用户端的 autoCrop=否。
     */
    public static String scanOne(DexClassLoader ld, int tctx, String in, String out, int mode,
                                 boolean trim) throws Exception {
        return scanOne(ld, tctx, in, out, mode, trim, true);
    }

    /**
     * 跑一张。
     *
     * `appLike=true` 时只开 App 首次扫描真正会开的开关（见下），这是默认路径；
     * `false` 保留「全开」的老行为，只用于对照实验。
     *
     * 为什么要区分：反编译 `PageParaUtil`（拍照后处理）与 `ImageConsoleMainViewModel`
     * （重新编辑）两条链路，都没开 `setNeedDeBlurImage` / `setNeedAutoDeMoire` /
     * `setNeedDetectCurveBorder`。之前我们全开，等于多做三步 App 默认不做的处理，
     * 产物会偏暗、偏锐 —— 白度实测比 App 成品低 7 个百分点，就是这三步造成的。
     */
    public static String scanOne(DexClassLoader ld, int tctx, String in, String out, int mode,
                                 boolean trim, boolean appLike) throws Exception {
        long t0 = System.currentTimeMillis();
        Object c = newClient(ld);

        c = setStr(c, "setSrcImagePath", in);
        c = setStr(c, "setSaveImagePath", out);
        c = setInt(c, "setMThreadContext", tctx);

        // 尺寸由它自己读（ImageUtil），不传就 return 早退。
        // 方法名是混淆后的真名（jadx 的 m1242668O08 是编的），按签名找：
        // static int[] xxx(String, boolean)
        int[] size = imageSize(ld, in);
        if (size == null || size.length < 2) {
            return "{\"ok\":false,\"error\":\"no_size\"}";
        }
        c = set(c, "setMRawImageSize", new Class<?>[]{int[].class}, (Object) size);

        // 0 表示「不指定档位、用它的默认」；其余负数码（-2 AUTO、-10 去阴影、
        // -11 去阴影增强、-12 超级滤镜）都是有意义的档位，必须原样传下去。
        // 之前写成 `mode >= 0` 把这些负档全挡了，实测症状是 getEnhanceMode 回 -1、
        // 产物与 original 字节相同 —— 看起来"成功"，其实档位根本没生效。
        if (mode != 0) {
            c = setInt(c, "setEnhanceMode", mode);
        }

        // 裁边与透视：App 两条链路都开，且都开了「无边也裁」。
        c = setBool(c, "enableTrim", trim);
        c = setBool(c, "setNeedCropDewrap", true);
        c = setBool(c, "setNeedCropWhenNoBorder", true);

        // 边框检测：App 的拍照链路里边框来自相机阶段算好的 currentBounds，
        // 所以传到 ImageProgressClient 时是 false。我们是「给一张图从零开始」，
        // 没有预先算好的边框，必须让它自己检测，否则裁边无从下手。
        c = setBool(c, "setNeedDetectBorder", true);

        // 下面三项 App 默认不开。只开的话产物更暗更锐，与 App 观感不符。
        if (!appLike) {
            c = setBool(c, "setNeedDetectCurveBorder", true);
            c = setBool(c, "setNeedDeBlurImage", true);
            c = setBool(c, "setNeedAutoDeMoire", true);
        }

        // 自动摆正：两条链路都开（ImageConsole 那条叫 setEnableAutoFindRotation）。
        c = setBool(c, "setNeedDetectDirectionAndRotate", true);

        Method exec = c.getClass().getMethod("executeProgress", String.class);
        try {
            exec.invoke(c, String.valueOf(System.currentTimeMillis()));
        } catch (InvocationTargetException e) {
            Throwable cause = e.getCause() != null ? e.getCause() : e;
            throw new RuntimeException(cause.getClass().getSimpleName() + ": " + cause.getMessage(),
                                       cause);
        }

        File f = new File(out);
        long cost = System.currentTimeMillis() - t0;
        return "{\"ok\":" + (f.isFile() && f.length() > 0)
                + ",\"input\":\"" + json(in) + "\""
                + ",\"output\":\"" + json(out) + "\""
                + ",\"bytes\":" + (f.isFile() ? f.length() : -1)
                + ",\"costMs\":" + cost
                + ",\"enhanceMode\":" + getInt(c, "getEnhanceMode")
                + ",\"trimResult\":" + getInt(c, "getTrimResult")
                + ",\"decodeOk\":" + getBool(c, "isDecodeOk")
                + ",\"encodeOk\":" + getBool(c, "isEncodeOk")
                + ",\"border\":" + getBorder(c)
                + "}";
    }

    /**
     * 取图片尺寸。调扫描王自己的 ImageUtil 里 `static int[] xxx(String, boolean)`。
     *
     * 为什么按签名而不是按名字：dex 里的方法名是混淆后的全角/零宽字符，jadx 的
     * m1242668O08 只是还原阶段的临时名，反射用不到。签名是稳定的。
     */
    private static int[] imageSize(DexClassLoader ld, String path) throws Exception {
        Class<?> iu = ld.loadClass("com.intsig.utils.ImageUtil");
        for (Method m : iu.getMethods()) {
            if (!java.lang.reflect.Modifier.isStatic(m.getModifiers())
                    || m.getReturnType() != int[].class) {
                continue;
            }
            Class<?>[] ps = m.getParameterTypes();
            if (ps.length == 2 && ps[0] == String.class && ps[1] == boolean.class) {
                Object r = m.invoke(null, path, Boolean.TRUE);
                if (r instanceof int[]) {
                    return (int[]) r;
                }
            }
        }
        return null;
    }

    /** 路径进 JSON 前转义（Android 路径基本安全，但反斜杠和引号要挡）。 */
    private static String json(String s) {
        if (s == null) {
            return "";
        }
        StringBuilder sb = new StringBuilder(s.length() + 8);
        for (int i = 0; i < s.length(); i++) {
            char ch = s.charAt(i);
            if (ch == '"' || ch == '\\') {
                sb.append('\\');
            }
            sb.append(ch);
        }
        return sb.toString();
    }

    private static int getInt(Object c, String n) {
        try {
            Object v = c.getClass().getMethod(n).invoke(c);
            return v instanceof Integer ? ((Integer) v).intValue() : -999;
        } catch (Throwable t) {
            return -998;
        }
    }

    private static boolean getBool(Object c, String n) {
        try {
            Object v = c.getClass().getMethod(n).invoke(c);
            return v instanceof Boolean && ((Boolean) v).booleanValue();
        } catch (Throwable t) {
            return false;
        }
    }

    private static String getBorder(Object c) {
        try {
            int[] b = (int[]) c.getClass().getMethod("getBorder").invoke(c);
            if (b == null) {
                return "null";
            }
            StringBuilder sb = new StringBuilder("[");
            for (int i = 0; i < b.length; i++) {
                if (i > 0) {
                    sb.append(',');
                }
                sb.append(b[i]);
            }
            return sb.append(']').toString();
        } catch (Throwable t) {
            return "err";
        }
    }
}
