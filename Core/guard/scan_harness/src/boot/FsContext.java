package boot;

import android.content.Context;
import android.content.ContextWrapper;
import android.content.SharedPreferences;
import android.content.pm.ApplicationInfo;
import android.content.res.AssetManager;
import android.content.res.Resources;
import android.os.Build;
import android.os.Process;
import android.util.DisplayMetrics;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileNotFoundException;
import java.io.FileOutputStream;
import java.util.HashMap;
import java.util.Map;

/**
 * 不依赖「已安装扫描王」的自造 Context。
 *
 * 为什么需要：ImageProgressClient 的构造链和 PreferenceUtil 初始化都要一个
 * 能读 SharedPreferences、有 filesDir 的 Context。原来用
 *   systemContext().createPackageContext("com.intsig.camscanner")
 * 它要求扫描王真的装在手机上，卸载后直接 NameNotFoundException，随后
 * filesDir 抛 "No data directory found for package android"，管道跑不出图。
 *
 * 现在：底座还是系统 Context（拿它的 ContentResolver / PackageManager /
 * 显示参数），只把「数据目录相关」的几项改成我们自己的可写目录，
 * 包名固定报成 com.intsig.camscanner（它很多代码按包名分支）。
 * 资源表直接挂 /data/local/tmp 下的 APK —— 那是真资源，不是伪造的。
 *
 * 与「已安装包 Context」的差别只有一处：读不到它在真机上存的那份偏好值，
 * 一律走代码里的默认值。扫描管道不依赖历史偏好，实测产物一致。
 */
public final class FsContext extends ContextWrapper {

    public static final String PKG = "com.intsig.camscanner";

    private final File base;
    private final String apkPath;
    private final String libDir;

    private final Map<String, SharedPreferences> prefs =
            new HashMap<String, SharedPreferences>();
    private final Map<String, SharedPreferences> prefsByName =
            new HashMap<String, SharedPreferences>();

    private ApplicationInfo appInfo;
    private Resources resources;

    public FsContext(Context baseContext, File dataDir, String apkPath, String libDir) {
        super(baseContext);
        this.base = dataDir;
        this.apkPath = apkPath == null ? "" : apkPath;
        this.libDir = libDir == null ? "" : libDir;
        base.mkdirs();
    }

    @Override
    public Context getApplicationContext() {
        return this;
    }

    @Override
    public String getPackageName() {
        return PKG;
    }

    @Override
    public String getOpPackageName() {
        return PKG;
    }

    private File dir(String name) {
        File f = new File(base, name);
        f.mkdirs();
        return f;
    }

    @Override
    public File getFilesDir() {
        return dir("files");
    }

    @Override
    public File getCacheDir() {
        return dir("cache");
    }

    @Override
    public File getNoBackupFilesDir() {
        return dir("no_backup");
    }

    @Override
    public File getCodeCacheDir() {
        return dir("code_cache");
    }

    @Override
    public File getDir(String name, int mode) {
        return dir(name);
    }

    @Override
    public File getDatabasePath(String name) {
        return new File(dir("databases"), name);
    }

    @Override
    public File getExternalFilesDir(String type) {
        return type == null ? dir("external") : dir("external/" + type);
    }

    @Override
    public File getExternalCacheDir() {
        return dir("external_cache");
    }

    @Override
    public File getObbDir() {
        return dir("obb");
    }

    @Override
    public String[] fileList() {
        String[] r = getFilesDir().list();
        return r == null ? new String[0] : r;
    }

    @Override
    public FileInputStream openFileInput(String name) throws FileNotFoundException {
        return new FileInputStream(new File(getFilesDir(), name));
    }

    @Override
    public FileOutputStream openFileOutput(String name, int mode)
            throws FileNotFoundException {
        return new FileOutputStream(new File(getFilesDir(), name));
    }

    @Override
    public boolean deleteFile(String name) {
        return new File(getFilesDir(), name).delete();
    }

    /**
     * 关键：默认 SharedPreferences。PreferenceManager 用的是
     * "<包名>_preferences" 这个名字，所以按名字各给一个实例，行为跟系统一致。
     */
    @Override
    public SharedPreferences getSharedPreferences(String name, int mode) {
        String key = name == null ? "null" : name;
        synchronized (prefsByName) {
            SharedPreferences p = prefsByName.get(key);
            if (p == null) {
                p = new MemPrefs();
                prefsByName.put(key, p);
            }
            return p;
        }
    }

    @Override
    public ApplicationInfo getApplicationInfo() {
        if (appInfo == null) {
            ApplicationInfo ai = new ApplicationInfo();
            ai.packageName = PKG;
            ai.dataDir = base.getAbsolutePath();
            ai.sourceDir = apkPath;
            ai.publicSourceDir = apkPath;
            ai.nativeLibraryDir = libDir;
            ai.uid = Process.myUid();
            ai.targetSdkVersion = Build.VERSION.SDK_INT;
            ai.minSdkVersion = 23;
            ai.flags = ApplicationInfo.FLAG_HAS_CODE;
            appInfo = ai;
        }
        return appInfo;
    }

    /**
     * 挂真资源表：APK 就在 /data/local/tmp 下，直接 addAssetPath。
     * 不挂的话，任何 getString(R.string.xxx) 都会拿系统资源去查扫描王的资源 id，
     * 查不到就抛 Resources$NotFoundException。
     */
    @Override
    public Resources getResources() {
        if (resources != null) {
            return resources;
        }
        try {
            if (!apkPath.isEmpty()) {
                AssetManager am = AssetManager.class.getConstructor().newInstance();
                java.lang.reflect.Method add =
                        AssetManager.class.getMethod("addAssetPath", String.class);
                Object ok = add.invoke(am, apkPath);
                if (ok instanceof Integer && ((Integer) ok).intValue() != 0) {
                    DisplayMetrics dm = super.getResources().getDisplayMetrics();
                    resources = new Resources(am, dm,
                                             super.getResources().getConfiguration());
                    return resources;
                }
            }
        } catch (Throwable t) {
            System.out.println("CTX4 挂 APK 资源失败 " + t);
        }
        return super.getResources();
    }
}
