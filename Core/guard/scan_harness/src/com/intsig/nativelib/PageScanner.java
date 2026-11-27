package com.intsig.nativelib;

import android.graphics.Bitmap;

/** libpagescanner.so 的 JNI 声明（只取主链所需子集） */
public class PageScanner {
    static {
        System.loadLibrary("pagescanner");
    }

    public static native String GetVersion();

    public static native int initCropDewarp(int i);

    public static native int releaseCropDewarp(int i);

    public static native int DewarpImgFileNew(String src, String dst, int sessionId);

    public static native int DewarpImgPtrInplaceNew(long ptr, int sessionId);

    public static native int initDetectBorder(int i);

    public static native int releaseDetectBorder(int i);

    /** 检测四角：iArr 是 8 个 int（4 点 x/y），sessionId 来自 initDetectBorder */
    public static native int DetectBorder(long ptr, int[] iArr, int sessionId, int trimPixel);

    /** 按四角透视裁剪（原地），session 来自 initCropDewarp */
    public static native int CropDewarpImagePosPtrInplace(long ptr, int[] iArr, int session, boolean big);

    public static native int CropDewarpImagePosPtrInplace2(long ptr, int[] iArr, int session, boolean big);

    /** 曲线版：适合弯曲书页 */
    public static native int CurveCropDewarpImagePosPtrInplace(long ptr, int[] iArr, int session,
                                                               boolean big, int numConnectPoints, int[] curveBorder);

    public static native int CropDewarpImagePosFile(String src, int[] iArr, String dst, int i, boolean z);

    public static native int getDocDirectionPath(String str, int i, float f);
}
