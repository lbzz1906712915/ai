package boot;

import dalvik.system.DexClassLoader;

import java.io.File;
import java.util.ArrayList;
import java.util.List;

/**
 * 引导扫描王自己的 Rewritten dex。
 *
 * 踩过的坑（别改回去）：
 * 1. so 的 System.load 必须由与扫描王类相同的 classloader 执行，否则 JNI 查找
 *    会报 No implementation found —— 所以 NativeLibs 也放在这个 DexClassLoader 里。
 * 2. 本类（boot.CsBoot）绝不能出现在 app_process 的 CLASSPATH 上：DexClassLoader
 *    是父优先委派，CLASSPATH 上有的话会加载到 system loader 那一份，so 又挂错。
 *    入口只放一个 Launcher（见 boot.Launcher），由它反射进来。
 * 3. 加载顺序：被依赖的 so 先加载（pagescanner → magicenhancer → scannercs）。
 * 4. 16 个 dex 用 : 拼成一个 DexPathList，不用 multidex 那套。
 */
public final class CsBoot {
    private CsBoot() {
    }

    private static DexClassLoader sLoader;

    /** helper dex 与扫描王 dex 拼成同一个 classloader。 */
    public static DexClassLoader loader(String dexDir, String helperDex, String libDir, String odexDir) {
        if (sLoader != null) {
            return sLoader;
        }
        List<File> all = new ArrayList<File>();
        if (helperDex != null && new File(helperDex).isFile()) {
            all.add(new File(helperDex));
        }
        File[] dexes = new File(dexDir).listFiles();
        if (dexes == null) {
            throw new IllegalStateException("dex dir 不存在: " + dexDir);
        }
        for (File f : dexes) {
            if (f.getName().endsWith(".dex")) {
                all.add(f);
            }
        }
        StringBuilder cp = new StringBuilder();
        for (File f : all) {
            if (cp.length() > 0) {
                cp.append(':');
            }
            cp.append(f.getAbsolutePath());
        }
        sLoader = new DexClassLoader(cp.toString(), odexDir, libDir,
                                     ClassLoader.getSystemClassLoader());
        return sLoader;
    }

    /**
     * 加载 so 并初始化引擎。返回 init 码（0 = 成功）。
     *
     * `context` 传 null：扫描王 App 里 initEngine 收的是 Application，
     * 但 native 侧只用它取文件路径/包名，app_process 下传 null 实测可用。
     */
    public static int boot(DexClassLoader ld, String libDir, String license) throws Exception {
        System.out.println("LIBS " + NativeLibs.load(libDir));

        Class<?> eng = ld.loadClass("com.intsig.scanner.ScannerEngine");
        Object code = eng.getMethod("initEngine", Class.forName("android.content.Context"),
                                    String.class).invoke(null, null, license);
        return ((Integer) code).intValue();
    }
}
