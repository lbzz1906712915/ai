import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Matrix;
import com.intsig.nativelib.PageScanner;
import com.intsig.scanner.ScannerEngine;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.FileReader;
import java.io.InputStream;

/**
 * 扫描王整页出图管道（顺序与 ImageProgressClient 一致）：
 *
 *   0. EXIF 摆正（native 不认 EXIF，扫描王在 Java 层自己转，这里照做）
 *   1. initEngine(license) + initThreadContext()（整批只做一次）
 *   2. decodeImageS → imageStruct
 *   3. DetectBorder 找四角 → CropDewarpImagePosPtrInplace 透视裁边
 *   4. enhanceImageS 出最终观感
 *   5. encodeImageS 存盘
 *
 * 单张：Main <in> <out> [mode] [flags]
 * 批量：Main --batch <jobfile>     每行 `mode|flags|in|out`，一次 JVM 处理整批
 *
 *   mode : 17=MAGIC(魔法/增强锐化) 19=BLACKWHITE(黑白) 10=GRAY(灰度) 11=BW(省墨)
 *   flags: 逗号分隔；nocrop 不裁边、warp 额外去弯、noenhance 只摆正裁边、png 输出 PNG
 */
public class Main {
    /** 扫描王 Manifest 的 meta-data com.intsig.camscanner.scanner，不是账号授权 */
    static final String LICENSE = "79421895ae6636767d7300455003-PnzFpnaare";
    /**
     * 会让进程直接 abort 的 enhance 码（实测 18=GRAY_2 触发 SIGABRT，rc=134）。
     * 批量模式下一个坏码会连带丢掉后面所有任务，所以进引擎前就挡掉。
     */
    static final int[] POISON_MODES = {18};
    /** 扫描王 `AppConfigJson.trim_image_boundary_param` 的默认值就是 5（不是拍脑袋定的 10） */
    static final int TRIM_PIXEL = 5;
    static final String IO_DIR = "/data/local/tmp/guard-scan/io";

    static int threadCtx = -1;

    public static void main(String[] args) {
        if (args.length >= 2 && "--batch".equals(args[0])) {
            runBatch(args[1]);
            return;
        }
        if (args.length < 2) {
            System.out.println("USAGE: Main <in> <out> [mode] [flags] | Main --batch <jobfile>");
            return;
        }
        ScannerEngine.setLogLevel(1);
        if (!boot()) {
            return;
        }
        String flags = args.length > 3 ? args[3] : "";
        int mode = args.length > 2 ? Integer.parseInt(args[2]) : 17;
        processOne(args[0], args[1], mode, flags);
        shutdown();
    }

    /** 批量：逐行处理，一行失败不影响后续 */
    static void runBatch(String jobFile) {
        ScannerEngine.setLogLevel(1);
        if (!boot()) {
            return;
        }
        int ok = 0, fail = 0;
        try (BufferedReader br = new BufferedReader(new FileReader(jobFile))) {
            String line;
            while ((line = br.readLine()) != null) {
                line = line.trim();
                if (line.isEmpty() || line.startsWith("#")) {
                    continue;
                }
                String[] parts = line.split("\\|", 4);
                if (parts.length < 4) {
                    System.out.println("BADJOB " + line);
                    fail++;
                    continue;
                }
                try {
                    if (processOne(parts[2], parts[3], Integer.parseInt(parts[0]), parts[1])) {
                        ok++;
                    } else {
                        fail++;
                    }
                } catch (Throwable e) {
                    System.out.println("JOB_FAIL " + parts[2] + " " + e);
                    fail++;
                }
            }
        } catch (Exception e) {
            System.out.println("BATCH_FAIL " + e);
        }
        shutdown();
        System.out.println("BATCH_DONE ok=" + ok + " fail=" + fail);
    }

    static boolean boot() {
        int init = ScannerEngine.initEngine(null, LICENSE);
        System.out.println("INIT=" + init);
        if (init != 0) {
            System.out.println("RESULT {\"ok\":false,\"error\":\"init\",\"code\":" + init + "}");
            return false;
        }
        threadCtx = ScannerEngine.initThreadContext();
        System.out.println("THREAD_CTX=" + threadCtx);
        return true;
    }

    static void shutdown() {
        if (threadCtx >= 0) {
            ScannerEngine.destroyThreadContext(threadCtx);
            threadCtx = -1;
        }
    }

    static boolean processOne(String in, String out, int mode, String flags) {
        long t0 = System.currentTimeMillis();
        String src = in;
        try {
            src = normalizeExif(in);
        } catch (Throwable e) {
            System.out.println("EXIF_FAIL " + e);
        }
        boolean doCrop = !flags.contains("nocrop");
        boolean doWarp = flags.contains("warp");
        boolean doEnhance = !flags.contains("noenhance");
        boolean asPng = flags.contains("png");
        for (int poison : POISON_MODES) {
            if (poison == mode) {
                // 这个码会让本进程 abort，连带毁掉同批其它任务，直接拒绝。
                System.out.println("RESULT {\"ok\":false,\"input\":\"" + in + "\",\"error\":\"poison_mode\",\"mode\":" + mode + "}");
                return false;
            }
        }
        int trim = TRIM_PIXEL;
        for (String f : flags.split(",")) {
            if (f.startsWith("trim=")) {
                try {
                    trim = Integer.parseInt(f.substring(5));
                } catch (NumberFormatException ignored) {
                }
            }
        }

        int s = ScannerEngine.decodeImageS(src, 1024);
        int w = ScannerEngine.getImageWidth(s);
        int h = ScannerEngine.getImageHeight(s);
        System.out.println("DECODE " + in + " handle=" + s + " size=" + w + "x" + h);
        if (w <= 0 || h <= 0) {
            System.out.println("RESULT {\"ok\":false,\"input\":\"" + in + "\",\"error\":\"decode\",\"code\":" + s + "}");
            return false;
        }

        long ptr = ScannerEngine.getImageStructPointer(s);
        String cropState = "skip";
        if (doCrop) {
            int ds = PageScanner.initDetectBorder(4);
            int[] corners = new int[8];
            int d = PageScanner.DetectBorder(ptr, corners, ds, trim);
            PageScanner.releaseDetectBorder(ds);
            if (d >= 0 && plausible(corners, w, h)) {
                int cs = PageScanner.initCropDewarp(4);
                int c = PageScanner.CropDewarpImagePosPtrInplace(ptr, corners, cs, false);
                PageScanner.releaseCropDewarp(cs);
                cropState = c >= 0 ? "ok" : "fail:" + c;
            } else {
                cropState = "noborder";
            }
        }

        if (doWarp) {
            int cs = PageScanner.initCropDewarp(4);
            PageScanner.DewarpImgPtrInplaceNew(ptr, cs);
            PageScanner.releaseCropDewarp(cs);
        }

        int enh = -99;
        if (doEnhance) {
            enh = ScannerEngine.enhanceImageS(threadCtx, s, mode);
        }
        int fw = ScannerEngine.getImageWidth(s);
        int fh = ScannerEngine.getImageHeight(s);

        int enc = ScannerEngine.encodeImageS(s, out, 92, !asPng);
        ScannerEngine.releaseImageS(s);
        long cost = System.currentTimeMillis() - t0;
        // 成功判据只看产物：扫描王自己调 enhanceImageS 时也不检查返回值
        // （BooksplitterUtils:157、GreetCardProcessTask:170、ImageOpenApiActivity:518
        // 三处都直接丢弃），且这些 native 函数并不遵守 0=成功——CROP 成功回的是 2，
        // LINEAR(15) 增强成功回的是 1。按返回值判会把 linear 错杀。
        boolean done = enc == 0 && new File(out).length() > 0;
        System.out.println("RESULT {\"ok\":" + done + ",\"input\":\"" + in + "\",\"output\":\"" + out
                + "\",\"mode\":" + mode + ",\"crop\":\"" + cropState + "\",\"width\":" + fw
                + ",\"height\":" + fh + ",\"enhance\":" + enh + ",\"encode\":" + enc
                + ",\"costMs\":" + cost + "}");
        return done;
    }

    /** 四角是否可信：包围盒够大 */
    static boolean plausible(int[] c, int w, int h) {
        int minX = Math.min(Math.min(c[0], c[2]), Math.min(c[4], c[6]));
        int maxX = Math.max(Math.max(c[0], c[2]), Math.max(c[4], c[6]));
        int minY = Math.min(Math.min(c[1], c[3]), Math.min(c[5], c[7]));
        int maxY = Math.max(Math.max(c[1], c[3]), Math.max(c[5], c[7]));
        return (maxX - minX) > w / 4 && (maxY - minY) > h / 4;
    }

    /** 按 EXIF Orientation 把像素转正；不需要转就原样返回路径 */
    static String normalizeExif(String src) throws Exception {
        int orientation = readExifOrientation(src);
        if (orientation <= 1) {
            return src;
        }
        Matrix m = new Matrix();
        switch (orientation) {
            case 2: m.postScale(-1, 1); break;
            case 3: m.postRotate(180); break;
            case 4: m.postScale(1, -1); break;
            case 5: m.postRotate(90); m.postScale(-1, 1); break;
            case 6: m.postRotate(90); break;
            case 7: m.postRotate(270); m.postScale(-1, 1); break;
            case 8: m.postRotate(270); break;
            default: return src;
        }
        Bitmap bmp = BitmapFactory.decodeFile(src);
        if (bmp == null) {
            return src;
        }
        Bitmap rotated = Bitmap.createBitmap(bmp, 0, 0, bmp.getWidth(), bmp.getHeight(), m, true);
        String tmp = IO_DIR + "/_exif_" + Math.abs(src.hashCode()) + ".jpg";
        new File(tmp).getParentFile().mkdirs();
        FileOutputStream fos = new FileOutputStream(tmp);
        rotated.compress(Bitmap.CompressFormat.JPEG, 98, fos);
        fos.close();
        System.out.println("EXIF_ROTATE=" + orientation + " " + bmp.getWidth() + "x" + bmp.getHeight()
                + " -> " + rotated.getWidth() + "x" + rotated.getHeight());
        if (rotated != bmp) {
            bmp.recycle();
        }
        rotated.recycle();
        return tmp;
    }

    /**
     * 自己读 JPEG 的 APP1/EXIF 拿 Orientation。
     * 不用 android.media.ExifInterface：它要 Context 拿 PackageManager，app_process 下是 null。
     */
    static int readExifOrientation(String path) {
        try (InputStream in = new FileInputStream(path)) {
            byte[] head = new byte[2];
            if (in.read(head) != 2 || (head[0] & 0xFF) != 0xFF || (head[1] & 0xFF) != 0xD8) {
                return 1;
            }
            while (true) {
                int m0 = in.read();
                int m1 = in.read();
                if (m0 != 0xFF) {
                    return 1;
                }
                while (m1 == 0xFF) {
                    m1 = in.read();
                }
                if (m1 < 0 || m1 == 0xD9 || m1 == 0xDA) {
                    return 1;
                }
                int len = (in.read() << 8) | in.read();
                if (len < 2) {
                    return 1;
                }
                byte[] seg = new byte[len - 2];
                int read = 0;
                while (read < seg.length) {
                    int n = in.read(seg, read, seg.length - read);
                    if (n < 0) {
                        return 1;
                    }
                    read += n;
                }
                if (m1 == 0xE1 && seg.length > 14
                        && seg[0] == 'E' && seg[1] == 'x' && seg[2] == 'i' && seg[3] == 'f') {
                    return parseTiffOrientation(seg, 6);
                }
            }
        } catch (Exception e) {
            return 1;
        }
    }

    static int parseTiffOrientation(byte[] seg, int base) {
        if (base + 8 > seg.length) {
            return 1;
        }
        boolean little = seg[base] == 'I' && seg[base + 1] == 'I';
        if (!little && !(seg[base] == 'M' && seg[base + 1] == 'M')) {
            return 1;
        }
        int ifd = readInt(seg, base + 4, little);
        int p = base + ifd;
        if (p < 0 || p + 2 > seg.length) {
            return 1;
        }
        int count = readShort(seg, p, little);
        p += 2;
        for (int i = 0; i < count && p + 12 <= seg.length; i++, p += 12) {
            if (readShort(seg, p, little) == 0x0112) {
                return readShort(seg, p + 8, little);
            }
        }
        return 1;
    }

    static int readShort(byte[] b, int off, boolean little) {
        int x = b[off] & 0xFF, y = b[off + 1] & 0xFF;
        return little ? (y << 8) | x : (x << 8) | y;
    }

    static int readInt(byte[] b, int off, boolean little) {
        int a = b[off] & 0xFF, c = b[off + 1] & 0xFF, d = b[off + 2] & 0xFF, e = b[off + 3] & 0xFF;
        return little ? (e << 24) | (d << 16) | (c << 8) | a : (a << 24) | (c << 16) | (d << 8) | e;
    }
}
