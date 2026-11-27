package boot;

import java.io.File;

/**
 * 必须在「与扫描王类相同的 DexClassLoader」里执行 System.load。
 *
 * 踩过的坑（别改回去）：如果由 system classloader 加载的类去 System.load，
 * so 会挂到 system classloader 上，而 ScannerEngine 来自 DexClassLoader，
 * JNI 查找只看自己那个 loader 关联的库 → 报
 *   UnsatisfiedLinkError: No implementation found ... is the library loaded?
 * 所以这个类必须从 DexClassLoader 加载（反射 ld.loadClass("boot.NativeLibs")），
 * 不能由 CsBoot 直接 new / 直接调用。
 */
public final class NativeLibs {
    private NativeLibs() {
    }

    /** 按依赖顺序加载（被依赖的先加载）。返回 `name:ok,name:fail(...)`。 */
    public static String load(String libDir) {
        String[] order = {
                "libimage_stitch.so",
                // deBlurImage 走 ImageProcessor，它 <clinit> 里 loadLibrary("imageprocessor")。
                // 不预先 load 的话 System.loadLibrary 找不到，会回落到 relinker，
                // 而 relinker 要解包到数据目录 —— app_process 的系统 Context 没有数据目录，
                // 直接抛 "No data directory found for package android"。
                // 预先 load 后 System.loadLibrary 命中已加载的 soname，relinker 不会触发。
                "libimageprocessor.so",
                "libpagescanner.so",
                "libmagicenhancer.so",
                "libscannercs.so",
        };
        StringBuilder sb = new StringBuilder();
        for (String name : order) {
            File f = new File(libDir, name);
            if (!f.isFile()) {
                continue;
            }
            if (sb.length() > 0) {
                sb.append(',');
            }
            try {
                System.load(f.getAbsolutePath());
                sb.append(name).append(":ok");
            } catch (Throwable t) {
                sb.append(name).append(":fail(").append(t.getClass().getSimpleName()).append(')');
            }
        }
        return sb.toString();
    }
}
