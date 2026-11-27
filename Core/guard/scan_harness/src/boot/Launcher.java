package boot;

import dalvik.system.DexClassLoader;

import java.io.File;
import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.List;

/**
 * app_process 的入口，唯一允许出现在 CLASSPATH 上的类（单文件 launcher.dex）。
 *
 * 它只做一件事：建 DexClassLoader，再反射调 boot.CsBoot / boot.CsRun。
 *
 * 为什么这里不能直接 `new` / 直接调 CsBoot：
 * DexClassLoader 是「父优先」委派。只要 CsBoot 能被 system loader 找到
 * （例如 helper.dex 也挂在 CLASSPATH 上），拿到的就是 system loader 的那一份，
 * 里面 System.load 就会把 so 挂到 system loader，ScannerEngine 的 JNI 全部报
 *   UnsatisfiedLinkError: No implementation found ... is the library loaded?
 * 所以：launcher.dex 只含本类；CsBoot / NativeLibs / CsRun 只在 helper.dex 里，
 * 而 helper.dex 只出现在 DexClassLoader 的 classpath 上，不出现在 CLASSPATH 环境变量里。
 */
public final class Launcher {
    private Launcher() {
    }

    private static String arg(String[] a, String key, String dflt) {
        for (int i = 0; i < a.length - 1; i++) {
            if (key.equals(a[i])) {
                return a[i + 1];
            }
        }
        return dflt;
    }

    /** classes.dex → 0，classes2.dex → 2，classes16.dex → 16。 */
    private static int num(String name) {
        if ("classes.dex".equals(name)) {
            return 1;
        }
        int i = name.indexOf("classes");
        int j = name.indexOf(".dex");
        if (i == 0 && j > 7) {
            try {
                return Integer.parseInt(name.substring(7, j));
            } catch (NumberFormatException ignored) {
            }
        }
        return 99;
    }

    public static void main(String[] args) throws Exception {
        // app_process 不像 App 进程那样先跑 ActivityThread.main，主线程没有 Looper。
        // 扫描王要建 Handler（ActivityThread.systemMain 建 H、各种回调），没有 Looper
        // 会直接抛 "Can't create handler inside thread main that has not called Looper.prepare()"。
        // 这里补上；已经在跑 Looper 的环境下会被忽略。
        try {
            android.os.Looper.prepareMainLooper();
        } catch (Throwable ignored) {
        }

        String dexDir = arg(args, "--dex", "/data/local/tmp/guard-scan/apkdex");
        String helper = arg(args, "--helper", "/data/local/tmp/guard-scan/helper.dex");
        String libDir = arg(args, "--lib", "/data/local/tmp/guard-scan/lib");
        String odex = arg(args, "--odex", "/data/local/tmp/guard-scan/odex");

        String skip = arg(args, "--skip", "");
        // --apk <path>：直接拿 APK 当 dexPath，资源（META-INF/services 等）与 dex 在一起。
        // 拆成独立 .dex 文件后这些资源会丢，kotlinx-coroutines 的 Main dispatcher
        // 就是靠 META-INF/services 注册的，缺了会抛 "Module with the Main dispatcher is missing"。
        String apk = arg(args, "--apk", "");

        List<File> all = new ArrayList<File>();
        File h = new File(helper);
        if (h.isFile()) {
            all.add(h);
        }
        if (!apk.isEmpty() && new File(apk).isFile()) {
            all.add(new File(apk));
            System.out.println("USE_APK " + apk);
        } else {
            File[] dexes = new File(dexDir).listFiles();
            if (dexes != null) {
                // 按数字序排（classes.dex 最先），保证原版类优先于补丁 dex
                java.util.Arrays.sort(dexes, new java.util.Comparator<File>() {
                    public int compare(File a, File b) {
                        return num(a.getName()) - num(b.getName());
                    }
                });
                for (File f : dexes) {
                    String n = f.getName();
                    if (!n.endsWith(".dex")) {
                        continue;
                    }
                    if (!skip.isEmpty() && n.equals(skip)) {
                        System.out.println("SKIP_DEX " + n);
                        continue;
                    }
                    all.add(f);
                }
            }
        }
        if (all.isEmpty()) {
            System.out.println("LAUNCH_FAIL no dex");
            return;
        }
        StringBuilder cp = new StringBuilder();
        for (File f : all) {
            if (cp.length() > 0) {
                cp.append(':');
            }
            cp.append(f.getAbsolutePath());
        }

        DexClassLoader ld = new DexClassLoader(cp.toString(), odex, libDir,
                                              ClassLoader.getSystemClassLoader());
        Method run = ld.loadClass("boot.CsRun").getMethod("run", DexClassLoader.class, String[].class);
        run.invoke(null, ld, args);
    }
}
