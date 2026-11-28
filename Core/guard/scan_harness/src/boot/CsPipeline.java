package boot;

import dalvik.system.DexClassLoader;

import java.io.File;
import java.lang.reflect.Field;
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
     * 改 private final 实例字段。
     *
     * 为什么需要：`usingDewarpNewModel` 是 final 且无参构造器写死 false，而它决定了
     * `trimImage()` 里 `mLackCorrection` 能否置真，进而决定 `supplementDewarp()`
     * 是否执行——那是「补充去弯曲 / 行对齐」的唯一一步。不改这个字段，整条链路
     * 从结构上就不会做行对齐。用 60 参构造器传值也能达到同样效果，但参数太多、
     * 极易错位；只翻这一个布尔，等于复现真 App 走「新去弯曲模型」的那条分支。
     */
    private static void setFinalBoolean(Object obj, String name, boolean v) throws Exception {
        Field f = obj.getClass().getDeclaredField(name);
        f.setAccessible(true);
        f.setBoolean(obj, v);
    }

    /** 同 setFinalBoolean，改 private final 的 int 字段（如 cropDewarpOpt）。 */
    private static void setFinalInt(Object obj, String name, int v) throws Exception {
        Field f = obj.getClass().getDeclaredField(name);
        f.setAccessible(true);
        f.setInt(obj, v);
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
        return scanOne(ld, tctx, in, out, mode, trim, appLike, 0);
    }

    /**
     * 跑一张，并指定 JPEG 压缩因子。
     *
     * 为什么要这个：引擎默认走 `Const.getImageQuality` 按像素数给 60/70，大图上被压到 60。
     * 实测原图重压 q60 锐度只剩 77%，而我们的成品只剩 61% —— 说明编码这一环有额外损失。
     * 它自己的旋钮是 `setEnableJpegCompressOpt(boolean)` + `setJpegCompressOptFactor(int)`，
     * 都是公开方法，不是我们自造的参数。
     *
     * `jpegFactor<=0` 表示不碰它，用引擎默认。
     */
    public static String scanOne(DexClassLoader ld, int tctx, String in, String out, int mode,
                                 boolean trim, boolean appLike, int jpegFactor) throws Exception {
        return scanOne(ld, tctx, in, out, mode, trim, appLike, jpegFactor, false);
    }

    /**
     * 跑一张，可把 raw 尺寸的宽高对调后再喂进去。
     *
     * 为什么要有这个开关：实测发现输出画布高度被拉长约 30%（合成样张真值宽高比 0.750，
     * 引擎给 0.526），而宽度精确等于底边框长度。高度算错最直接的可能就是
     * `setMRawImageSize` 认的顺序是 [高,宽] 而我们给了 [宽,高]。
     * 这个开关只用于判定，不改默认行为。
     */
    public static String scanOne(DexClassLoader ld, int tctx, String in, String out, int mode,
                                 boolean trim, boolean appLike, int jpegFactor,
                                 boolean swapSize) throws Exception {
        return scanOne(ld, tctx, in, out, mode, trim, appLike, jpegFactor, swapSize, null);
    }

    /**
     * 跑一张，并显式传入边框四点 —— 这是 App 的真实调用方式。
     *
     * 为什么必须试：合成样张实测「正面拍摄宽高比守约（偏差 ±1%），一有透视就纵向
     * 拉长 30%」。App 的拍照链路里边框是相机阶段算好、通过 `setBorder(int[])`
     * 显式传进来的，同时 `setNeedDetectBorder(false)`；我们从零开始一张图，只开了
     * 自检。若自检出的边框喂回引擎后宽高比恢复，就证明差的是这一步而不是算法。
     *
     * `border` 为 null 时行为与之前完全一致。
     */
    public static String scanOne(DexClassLoader ld, int tctx, String in, String out, int mode,
                                 boolean trim, boolean appLike, int jpegFactor,
                                 boolean swapSize, int[] border) throws Exception {
        return scanOne(ld, tctx, in, out, mode, trim, appLike, jpegFactor, swapSize, border, true);
    }

    /**
     * 跑一张，可关掉「去弯曲」（setNeedCropDewrap）。
     *
     * 早期为排查「透视下纵向被放大 1.29 倍」而加，实测（2026-11-28）已证该结论是
     * 误读：引擎无各向异性，`sy/sx=1.0012`、笔画竖/横=1.000，见知识库
     * `camscanner-scan-chain-adapted.md`。此参数保留仅为探针开关。
     */
    public static String scanOne(DexClassLoader ld, int tctx, String in, String out, int mode,
                                 boolean trim, boolean appLike, int jpegFactor,
                                 boolean swapSize, int[] border, boolean dewrap) throws Exception {
        return scanOne(ld, tctx, in, out, mode, trim, appLike, jpegFactor, swapSize, border,
                       dewrap, 0);
    }

    /**
     * 同上，另指定用哪个边框接口回喂：
     *   0 = 自检（默认，`setNeedDetectBorder(true)`）
     *   1 = `setBorder(四点)` + 关自检
     *   2 = `setImageBorder(四点)` + 关自检
     *   3 = 两个都设 + 关自检
     *
     * 实测（2026-11-28）**四种回喂产物字节完全相同**，回喂不驱动裁切几何，
     * 保留仅为探针。
     */
    public static String scanOne(DexClassLoader ld, int tctx, String in, String out, int mode,
                                 boolean trim, boolean appLike, int jpegFactor,
                                 boolean swapSize, int[] border, boolean dewrap,
                                 int borderApi) throws Exception {
        return scanOne(ld, tctx, in, out, mode, trim, appLike, jpegFactor, swapSize, border,
                       dewrap, borderApi, 0);
    }

    /**
     * 同上，另加一组「引擎自带但默认没开」的旋钮，用位掩码切换：
     *   bit0 = `setUsingNewTrimLib(true)`（探针实测默认 false）
     *   bit1 = `setCorrectionStrategy(1)`
     *   bit2 = `setOnlyNeedTrimmedImage(false)` 显式关
     *   bit3 = `setAllowLocalSuperFilter(true)`
     *   bit4 = `setForceUseLocalSuperFilter(true)`
     *   bit5 = `setUseSuperFilterAsDefaultValue(1)`
     *   bit6 = `setSuperFilterFallbackEnhanceMode(mode)`（回退档，用传入的 mode）
     *
     * 为什么要试：从 bit3 起是「超级滤镜」。真 App 默认就是它 —— 同一页纸
     * 真 App 成品锐度 7004，我们最好的本地档位（17）只有 4055，恰好一半。
     * 之前只调本地增强档，等于绕开了 App 真正用的那套滤镜。
     */
    public static String scanOne(DexClassLoader ld, int tctx, String in, String out, int mode,
                                 boolean trim, boolean appLike, int jpegFactor,
                                 boolean swapSize, int[] border, boolean dewrap,
                                 int borderApi, int flags) throws Exception {
        return scanOne(ld, tctx, in, out, mode, trim, appLike, jpegFactor, swapSize, border,
                       dewrap, borderApi, flags, -1, -1, -1);
    }

    /**
     * 最后一层：直接指定 brightness / contrast / detail 的取值（-1 表示不动）。
     *
     * 实测结论（同一页纸 vs 扫描王真成品，真值锐度 7004）：
     *   默认 0/0/100 → 4055（58%）
     *   contrast=10  → 5044（72%）
     *   contrast=10 + detail=200 + brightness=10 → 5551（79%）
     * 说明引擎默认拿到的这三项不是 App 相机侧给它的值。这里扫取值区间定档。
     */
    public static String scanOne(DexClassLoader ld, int tctx, String in, String out, int mode,
                                 boolean trim, boolean appLike, int jpegFactor,
                                 boolean swapSize, int[] border, boolean dewrap,
                                 int borderApi, int flags, int argBright, int argContrast,
                                 int argDetail) throws Exception {
        long t0 = System.currentTimeMillis();
        Object c = newClient(ld);

        c = setStr(c, "setSrcImagePath", in);
        c = setStr(c, "setSaveImagePath", out);
        // 同时留一份「只裁边、不增强」的中间图，用于定位几何在哪一步变形。
        c = setStr(c, "setSaveOnlyTrimImage", out + ".trim.jpg");
        c = setInt(c, "setMThreadContext", tctx);

        // 尺寸由它自己读（ImageUtil），不传就 return 早退。
        // 方法名是混淆后的真名（jadx 的 m1242668O08 是编的），按签名找：
        // static int[] xxx(String, boolean)
        int[] size = imageSize(ld, in);
        if (size == null || size.length < 2) {
            return "{\"ok\":false,\"error\":\"no_size\"}";
        }
        if (swapSize) {
            int t = size[0];
            size[0] = size[1];
            size[1] = t;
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
        c = setBool(c, "setNeedCropDewrap", dewrap);
        c = setBool(c, "setNeedCropWhenNoBorder", true);

        // 边框检测：App 的拍照链路里边框来自相机阶段算好的 currentBounds，
        // 所以传到 ImageProgressClient 时是 false。我们是「给一张图从零开始」，
        // 没有预先算好的边框，必须让它自己检测，否则裁边无从下手。
        //
        // 但实测（合成样张）发现：只靠自检时，只要有透视，输出就被纵向拉长约 30%
        // （真值宽高比 0.750 -> 0.527）；正面拍摄则偏差 <1%。所以自检出的边框
        // 不能只留在引擎内部，要像 App 那样显式 `setBorder(四点)` 回喂。
        if (border != null && border.length >= 8) {
            if (borderApi == 1 || borderApi == 3) {
                c = set(c, "setBorder", new Class<?>[]{int[].class}, (Object) border);
            }
            if (borderApi == 2 || borderApi == 3) {
                c = set(c, "setImageBorder", new Class<?>[]{int[].class}, (Object) border);
            }
            c = setBool(c, "setNeedDetectBorder", false);
        } else {
            c = setBool(c, "setNeedDetectBorder", true);
        }

        // 下面三项 App 默认不开。只开的话产物更暗更锐，与 App 观感不符。
        if (!appLike) {
            c = setBool(c, "setNeedDetectCurveBorder", true);
            c = setBool(c, "setNeedDeBlurImage", true);
            c = setBool(c, "setNeedAutoDeMoire", true);
        }

        // 自动摆正：两条链路都开（ImageConsole 那条叫 setEnableAutoFindRotation）。
        c = setBool(c, "setNeedDetectDirectionAndRotate", true);

        // 引擎自带、但默认没开的裁边旋钮（判决用，位掩码控制）。
        if ((flags & 1) != 0) {
            c = setBool(c, "setUsingNewTrimLib", true);
        }
        if ((flags & 2) != 0) {
            c = setInt(c, "setCorrectionStrategy", 1);
        }
        if ((flags & 4) != 0) {
            c = setBool(c, "setOnlyNeedTrimmedImage", false);
        }
        // 超级滤镜（App 默认链路）。
        if ((flags & 8) != 0) {
            c = setBool(c, "setAllowLocalSuperFilter", true);
        }
        if ((flags & 16) != 0) {
            c = setBool(c, "setForceUseLocalSuperFilter", true);
        }
        if ((flags & 32) != 0) {
            c = setInt(c, "setUseSuperFilterAsDefaultValue", 1);
        }
        if ((flags & 64) != 0) {
            c = setInt(c, "setSuperFilterFallbackEnhanceMode", mode);
        }
        // 清晰度优化 / 高清模式 / 明细·亮度·对比度：真 App 成品锐度是原图的 1.77 倍，
        // 我们最好的本地档只有原图的 1.02 倍 —— 差值就在这几项上。
        if ((flags & 128) != 0) {
            c = setBool(c, "setEnableClarityOpt", true);
        }
        if ((flags & 256) != 0) {
            c = setInt(c, "setHdModeStatus", 1);
        }
        if ((flags & 512) != 0) {
            c = setInt(c, "setDetail", 200);
        }
        if ((flags & 1024) != 0) {
            c = setInt(c, "setBrightness", 10);
        }
        if ((flags & 2048) != 0) {
            c = setInt(c, "setContrast", 10);
        }
        // bit12 = 把 usingDewarpNewModel 置真。
        //
        // 为什么必须这一步（反编译 executeProgress 得到）：
        //   supplementDewarp() 是「补充去弯曲/行对齐」那一步，它在 enhanceImage 之后跑，
        //   由 mLackCorrection 控制；而 trimImage 里 mLackCorrection 只在
        //   usingDewarpNewModel == true 时才可能被置真。
        //   usingDewarpNewModel 是 private final，无参构造器固定给 false，
        //   所以用 newInstance() 造出来的客户端永远不会执行去弯曲补全 ——
        //   实测（2026-11-28）：这是**正收益**——数学页行基线弯曲/字高 0.113 → 0.092，
        //   再叠加曲线边框（appLike=0）可到 0.075。但它会按「重新编辑」路径重采样放大
        //   （1132x776 → 3006x2056，2.65 倍），在平纸页上是纯损失：驾照页（有真值）
        //   SSIM 从 0.9681 掉到 0.8564。默认不开，只对弯曲纸有意义，调用方自负尺寸。
        if ((flags & 4096) != 0) {
            setFinalBoolean(c, "usingDewarpNewModel", true);
        }
        // bit13 = 把 trimImageMaxSide 压到 1600；bit14 = 置 0（关掉自动缩放）。
        //
        // 实测（2026-11-28）**对尺寸零影响**：产物边长不变。去弯曲带来的 2.65 倍放大
        // 不是这个字段管的，别再往这里找。保留只为探针，不参与默认。
        if ((flags & 8192) != 0) {
            c = setInt(c, "setTrimImageMaxSide", 1600);
        }
        if ((flags & 16384) != 0) {
            c = setInt(c, "setTrimImageMaxSide", 0);
        }
        // bit15/bit16（cropDewarpOpt = 1/2）已删除：实测 0/1/2 三组产物字节完全相同
        // （581838 B），它不是分支开关。真开关是 PreferenceHelper.〇000〇〇08()
        // （静态无参 int getter，当前值 0 → 走最老的 CropDewarpImagePos）。

        // 参数化版：直接指定取值（-1 表示不动）。
        if (argContrast >= 0) {
            c = setInt(c, "setContrast", argContrast);
        }
        if (argDetail >= 0) {
            c = setInt(c, "setDetail", argDetail);
        }
        if (argBright >= 0) {
            c = setInt(c, "setBrightness", argBright);
        }

        // 编码：默认质量由它按像素数给（大图 60）。这里只在显式要求时覆盖，
        // 保持「不传就完全按它自己的逻辑」这一前提。
        if (jpegFactor > 0) {
            c = setBool(c, "setEnableJpegCompressOpt", true);
            c = setInt(c, "setJpegCompressOptFactor", jpegFactor);
        }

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
                + ",\"rawSize\":[" + size[0] + "," + size[1] + "]"
                + ",\"enhanceMode\":" + getInt(c, "getEnhanceMode")
                + ",\"trimResult\":" + getInt(c, "getTrimResult")
                + ",\"decodeOk\":" + getBool(c, "isDecodeOk")
                + ",\"encodeOk\":" + getBool(c, "isEncodeOk")
                + ",\"border\":" + getBorder(c)
                + ",\"curveBorder\":" + getIntArray(c, "getCurveBorder")
                + ",\"rotation\":" + getInt(c, "getRotation")
                + ",\"rawChanged\":" + getBool(c, "isRawImageChange")
                + ",\"usingNewTrimLib\":" + getBool(c, "isUsingNewTrimLib")
                + ",\"stability\":" + getInt(c, "getStability")
                + ",\"brightness\":" + getInt(c, "getMBrightnessIndex")
                + ",\"contrast\":" + getInt(c, "getMContrastIndex")
                + ",\"detail\":" + getInt(c, "getMDetailIndex")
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
        return getIntArray(c, "getBorder");
    }

    private static String getIntArray(Object c, String n) {
        try {
            int[] b = (int[]) c.getClass().getMethod(n).invoke(c);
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
