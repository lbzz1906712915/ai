---
name: camscanner-scan-chain-adapted
description: 扫描王的效果直接跑它自己的代码（app_process 加载 APK）；增强权重加密不是障碍；本机算法只作回退
type: project
scope: global
created: 2026-11-27
updated: 2026-11-27
---

<!-- claim: id=C-9f31a2 kind=judgment since=2026-11-27 links=- -->
### 扫描全能王：能抄流程与接口，搬不走权重
实测（v7.27.0.2609220000，平板 192.168.1.60:41753）结论：JNI 接口全可读、流程可抄，但增强权重搬不动。

- 增强 `libmagicenhancer.so` 5.46MB，其中 `.rodata` 5.04MB 熵 7.60——权重确实内嵌在 SO 里；但同 SO 内有 `model_cipher`（`aes_core.cpp`，key 参数 16~48 字节，报错串 `encrypt failed, key is wrong`）与 `warp_key`，即权重是密文，明文 key 在运行时由加固层喂入。
- App 带加固：`libijm_linker.so`、`libijmdetect-drisk.so`、`libnative-encrypt.so`（MD5/签名摘要）。换包名或签名 -> 取不到 key -> 增强必失败。定角 `libpagescanner.so` 同理（`.rodata` 8.79MB）。
- `/sdcard/.../cache/files/{1..4}.bin` 不是权重，是 PAG 动效缓存（头部宽高与 `cache.cfg` 里 `capture_demo_v2_cn.pag.1280x887` 等一一对应）。assets 里只有条码 tflite。
- 可抄的部分（真实有用）：`com.intsig.nativelib.MagicEnhancer` 的分型接口——`classifyShadowTypeBitmap` 先判阴影类型，再分派 `deshadowBitmapNew`/`ImageSilverBulletBitmap`（银弹=字迹补全）/`MoireMaskExtractBitmap`（去摩尔纹）/`fingerDetectBitmap`（去手指）；ShadowType 常量含 DEFAULT/DESHADOW/PAGE_BACKGROUND/COLOR/COMPLEX_BACKGROUND_ADJUST/COMPLEX_BACKGROUND_REMOVE/STRONG_REMOVE_SHADOW。这套「先分型再分派」就是它比一刀切滤镜好的地方。

**Why:** 用户要求「直接从已安装的扫描全能王提取」，不希望再自研一套总是差一口气的算法。

**How to apply:** 别再尝试把 `.so` 拷进自己 App 里当普通 SDK 用（缺 key，白做）。但**权重和加密不是障碍**：不需要自己实现算法，只要让手机上的 `app_process` 用 `DexClassLoader` 加载**扫描王的 APK 本体**，再反射调它自己的 Java 编排层，解密/鉴权/权重全由它自己的加固层在进程内完成——这条路已经跑通，见下条。

<!-- claim: id=C-7d20b4 kind=judgment since=2026-11-27 links=C-9f31a2 -->
### 落地：主路径 = 跑扫描王自己的代码（2026-11-27 定版）
**用户拍板：能用它的就用它的，不要自己写。** 主路径不再自写算法。

做法：`app_process` + `DexClassLoader` 加载 `camscanner.apk`（dexPath 必须是 APK 本体；
拆成独立 dex 会丢 `META-INF/services`，`kotlinx-coroutines` 的 Main dispatcher 缺失，
`CsApplication.<init>` 抛 `ExceptionInInitializerError`），反射调它自己的
`ImageProgressClient.executeProgress`：decode → 定边框 → 去弯曲 → 摆正 → 裁边 → 增强 → 编码
全部是它自己的实现。Guard 只负责喂 Context 和档位码。

硬结论（改回去必坏）：
1. so 必须与扫描王的类在**同一个 DexClassLoader** 里 `System.load`；交给 system loader 会报
   `UnsatisfiedLinkError: No implementation found ... is the library loaded?`
2. 跑完必须 `Runtime.getRuntime().halt(0)`：它的 `ThreadTimeOutChecker` 用非守护 Timer，JVM 不自退。
3. **过渡码 18(GRAY_2) 会让进程 SIGABRT（rc=134）**，批量下连带丢掉后面所有任务，端口层必须拦。
4. 返回值不可当成败判据（`enhance=-99`/`CROP=1`/`DETECT=0` 都出过图），只看产物。
5. 引擎只出 JPEG（`encodeImageSWithFlexibleQuality` 不看扩展名），要 PNG 得 ffmpeg 转一次。
6. **开关组合必须跟 App 一致**：反编译 `PageParaUtil` / `ImageConsoleMainViewModel`，两条真实链路
   都只开 `enableTrim`/`setNeedCropDewrap`/`setNeedCropWhenNoBorder`/`setNeedDetectDirectionAndRotate`，
   **不开** `setNeedDeBlurImage`/`setNeedAutoDeMoire`/`setNeedDetectCurveBorder`。
   早前"全开"多做三步，成品偏暗，白度实测低 7 个百分点。

卸载扫描王也能跑：Context 走 `FsContext`（自造数据目录 + MemPrefs + APK 资源表），
与装着 App 的设备出图**逐字节一致**（六档 md5 全同）。9 个 so + 205MB APK；
单张 0.35~0.55s，JVM 启动约 1.2s，批量一次进多张摊薄。

与 App 成品差距（真值口径已收敛）：`brighten` 直方 L1 7.50、白度 78.65%（真值 80.21%），
六档 SSIM 0.91~0.96 —— 引擎已到位，剩余差异是编码与裁边，不是增强强度。

**验收口径（别再用错的）**：真值比产物大 1.4%，必须先把真值缩到产物尺寸再 ECC 对齐，
否则 1 像素位移就能把 SSIM 从 0.95 打到 0.47（那 0.46 是假差距，不是画质差距）。

**`trim` 不是旋钮，别再找它**：`TRIM_PIXEL=5` 只在废弃的 `src/Main.java`（自串 JNI 的
`harness.dex`）里；主路径 `CsPipeline` 只传布尔 `enableTrim`，像素阈值由扫描王自己的
`AppConfigJson` 决定。早前「源码 5 / 实测 0 更好」的所谓矛盾，是在验证一个不参与执行的常量。

**`original` 与 `gray` 产物字节相同不是 bug**：样本无彩度（`|R-B|` 均值 0.00）时灰度化
不做功。彩色样张复验：`original` 彩度 48.69 / 93,989B，`gray` 彩度 0.00 / 77,844B，两档分得开。

代码：`Core/guard/scan_harness/`（dex 源码 + build.sh + update_manifest.py）、
`Core/guard/ports/scan_engine.py`、`Core/scripts/build_scan_harness.sh`。

### 回退路径（本机算法，保留但不许当主路径）
能力挂在 Mac 守护上，三条接口：`GET /api/v1/scan/status`、`POST /api/v1/scan/enhance`、`POST /api/v1/scan/pdf`。代码分层照 `Core/README.md` 的硬规则：算法在 `guard/scan_runner.py`（独立子进程，不 import 进常驻进程），出站适配在 `guard/ports/scan.py`，HTTP 形状在 `guard/api/files.py`，自述在 `control.py` 的 routes 表 + `openapi.yaml`。依赖走 `uv run --with numpy --with opencv-python-headless --with pillow`，不进 `Core/.venv`。仅在没有 adb 设备 / 引擎资产缺失时启用，返回值 `engine=local` 明示。

实测数据（1116x1488 一张 A4）：
- 增强单张 0.2 秒（缓存命中），冷启动约 1.6 秒；上传+增强+出 PDF 全链路 1.96 秒。
- 与扫描王同页成品比：笔画宽度 2.8px vs 2.0px，墨迹完整、无丢字。

四条踩过的坑（改回去必坏）：
1. Sauvola 判据必须是 `f < thresh`（墨比纸暗）。写成 `>` 会把整张纸判成前景，ink_ratio 从 0.13 翻到 0.85。
2. 掩膜「墨=255」，输出要 `255 - 掩膜` 才是白纸黑字。
3. **不能按面积删小连通块**：字符「1」「、」和噪点面积同量级，一设阈值就丢字（实测「B1、B2」被删成「B B」）。Sauvola 之后本来就没脏点。
4. **不要靠膨胀补笔**：目标笔画 2.0px，3x3 膨胀一次就到 4.0px，墨量 0.156→0.231，离扫描王更远。闭运算接断就够，`grow` 默认 0。

两个只有实测才发现的坑：
- `cv2.imread(IMREAD_UNCHANGED)` **不应用 EXIF 方向**：手机竖拍（Orientation=6）会读成横躺。实测 200x100 图出来还是 (100,200)，必须走 PIL 的 `ImageOps.exif_transpose`。
- 定四角不能只认「面积最大的四边形」：已裁好的扫描件里表格外框比纸边还规整，按面积取会把标题裁掉。判据要改成**纸比周围亮、且周围结构更干净**（实测纸内 200/桌面 62；表格外 225/内 213 基本一样）。模拟拍照图定角误差 1.9px。

PDF 体积：二值图必须走 Flate 1bit，不能走 JPEG——同一张图 30.6KB vs 350KB，差 11 倍（二值边缘是 DCT 的最坏情况）。灰度图反过来，JPEG 更小。
