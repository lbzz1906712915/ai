package com;

import android.app.Application;

import java.lang.reflect.Field;

/**
 * 空壳，顶替破解壳 `com.m`（ApkSignatureKillerEx）。
 *
 * 为什么需要它：安装在你手机上的是破解版，破解者往 `classes16.dex` 里塞了一个
 * `com.m`（superclass = Application），它在 `<clinit>` 里调 `killPM`/`killOpen`，
 * 靠反射改写 `android.content.pm.PackageInfo.CREATOR` 伪造签名。
 * 这在 `app_process` 下必然抛 IllegalAccessException（public static final 字段
 * 在新版 ART 上不可 set），于是任何碰它的链路都会 ExceptionInInitializerError。
 *
 * 更狠的一处：破解者把 `androidx.multidex.MultiDexApplication`（在 classes.dex）
 * 的父类也改成了 `com.m`，所以这个壳必须能当 Application 用。
 *
 * 这不是扫描王的代码，是加壳工具的授权绕过壳。运行扫描链路完全不需要它，
 * 所以这里给一个签名一致、全部空转的替身。helper.dex 排在 classpath 最前，
 * 优先于 classes16.dex 里的那个，破解壳就被挡住、不会执行。
 *
 * 签名必须与 classes16.dex 里的完全一致（dexdump 已核对）：
 *   static final String URL
 *   static Field a(Class, String)
 *   static boolean b(String, String)
 *   static void killPM(String, String)
 *   static void killOpen(String, String, String, String)
 *
 * 注意必须 **非 final** 且继承 Application：MultiDexApplication 继承它。
 */
public class m extends Application {
    /** 保留同名字段，防止有代码 sget 它。 */
    public static final String URL = "";

    public m() {
    }

    public static Field a(Class<?> cls, String name) {
        try {
            Field f = cls.getDeclaredField(name);
            f.setAccessible(true);
            return f;
        } catch (Throwable t) {
            return null;
        }
    }

    public static boolean b(String a, String b) {
        return false;
    }

    /** 原用于伪造 PackageManager 签名校验，这里空转。 */
    public static void killPM(String pkg, String cert) {
    }

    /** 原用于伪造签名/打开校验，这里空转。 */
    public static void killOpen(String a, String b, String c, String d) {
    }
}
