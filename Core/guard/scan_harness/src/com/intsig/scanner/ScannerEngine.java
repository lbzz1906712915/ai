package com.intsig.scanner;

/** libscannercs.so 的 JNI 声明（只取主链所需子集，语义已按真实签名核对）。 */
public class ScannerEngine {
    static {
        System.loadLibrary("scannercs");
    }

    public static native String GetVersion();

    /** 初始化引擎；license 是扫描王 Manifest 里那条 meta-data 明文，不能为空 */
    public static native int initEngine(Object context, String license);

    public static native void setLogLevel(int level);

    public static native int initThreadContext();

    public static native int destroyThreadContext(int ctx);

    /** 解码图片，返回 imageStruct 句柄；第二个参数是解码标志位（主链用 1024） */
    public static native int decodeImageS(String path, int flag);

    public static native int getImageWidth(int handle);

    public static native int getImageHeight(int handle);

    /** imageStruct 的 native 指针，detect/dewarp/enhance 都吃这个 */
    public static native long getImageStructPointer(int handle);

    public static native int releaseImageS(int handle);

    /** mode: 17=MAGIC 19=BLACK_WHITE 10=GRAY 15=LINEAR；native 只有 3 个参数 */
    public static native int enhanceImageS(int threadCtx, int imageStruct, int mode);

    /** 首参是 imageStruct 句柄，不是 threadCtx */
    public static native int encodeImageS(int imageStruct, String path, int quality, boolean isJpeg);
}
