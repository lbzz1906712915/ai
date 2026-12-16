---
name: camscanner-scan-chain-adapted
description: 扫描链路整体已弃用删除（2026-11-28），只留「达不到扫描王效果就删干净」的定论与放弃依据
type: project
scope: global
layer: archive
created: 2026-11-27
updated: 2026-12-17
---

<!-- claim: id=C-9f31a2 kind=judgment since=2026-11-27 links=C-560688,C-f107e0 -->
### 扫描全能王：能抄流程与接口，搬不走权重
实测（v7.27.0.2609220000，平板 192.168.1.60:41753）结论：JNI 接口全可读、流程可抄，但增强权重搬不动。

<!-- claim: id=C-f107e0 kind=judgment since=2026-11-27 links=C-9f31a2,C-7d20b4 -->
### 增强 `libmagicenhancer.so` 5.46MB，其中 `.rod…
- 增强 `libmagicenhancer.so` 5.46MB，其中 `.rodata` 5.04MB 熵 7.60——权重确实内嵌在 SO 里；但同 SO 内有 `model_cipher`（`aes_core.cpp`，key 参数 16~48 字节，报错串 `encrypt failed, key is wrong`）与 `warp_key`，即权重是密文，明文 key 在运行时由加固层喂入。
- App 带加固：`libijm_linker.so`、`libijmdetect-drisk.so`、`libnative-encrypt.so`（MD5/签名摘要）。换包名或签名 -> 取不到 key -> 增强必失败。定角 `libpagescanner.so` 同理（`.rodata` 8.79MB）。
- `/sdcard/.../cache/files/{1..4}.bin` 不是权重，是 PAG 动效缓存（头部宽高与 `cache.cfg` 里 `capture_demo_v2_cn.pag.1280x887` 等一一对应）。assets 里只有条码 tflite。
- 可抄的部分（真实有用）：`com.intsig.nativelib.MagicEnhancer` 的分型接口——`classifyShadowTypeBitmap` 先判阴影类型，再分派 `deshadowBitmapNew`/`ImageSilverBulletBitmap`（银弹=字迹补全）/`MoireMaskExtractBitmap`（去摩尔纹）/`fingerDetectBitmap`（去手指）；ShadowType 常量含 DEFAULT/DESHADOW/PAGE_BACKGROUND/COLOR/COMPLEX_BACKGROUND_ADJUST/COMPLEX_BACKGROUND_REMOVE/STRONG_REMOVE_SHADOW。这套「先分型再分派」就是它比一刀切滤镜好的地方。

**Why:** 用户要求「直接从已安装的扫描全能王提取」，不希望再自研一套总是差一口气的算法。

**How to apply:** 别再尝试把 `.so` 拷进自己 App 里当普通 SDK 用（缺 key，白做）。但**权重和加密不是障碍**：不需要自己实现算法，只要让手机上的 `app_process` 用 `DexClassLoader` 加载**扫描王的 APK 本体**，再反射调它自己的 Java 编排层，解密/鉴权/权重全由它自己的加固层在进程内完成——这条路已经跑通，见下条。
<!-- claim: id=C-7d20b4 kind=judgment since=2026-11-27 links=C-9f31a2,C-560688,C-f107e0,C-3f15e1 -->
### 落地：主路径 = 跑扫描王自己的代码（2026-11-27 定版）
**用户拍板：能用它的就用它的，不要自己写。** 主路径不再自写算法。

<!-- claim: id=C-3f15e1 kind=rule since=2026-11-27 links=C-7d20b4,C-d03f3b -->
### 做法：`app_process` + `DexClassLoader` 加载 `…
做法：`app_process` + `DexClassLoader` 加载 `camscanner.apk`（dexPath 必须是 APK 本体；
拆成独立 dex 会丢 `META-INF/services`，`kotlinx-coroutines` 的 Main dispatcher 缺失，
`CsApplication.<init>` 抛 `ExceptionInInitializerError`），反射调它自己的
`ImageProgressClient.executeProgress`：decode → 定边框 → 去弯曲 → 摆正 → 裁边 → 增强 → 编码
全部是它自己的实现。Guard 只负责喂 Context 和档位码。

<!-- claim: id=C-d03f3b kind=rule since=2026-11-27 links=C-3f15e1,C-16b0db -->
### 硬结论（改回去必坏）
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

<!-- claim: id=C-16b0db kind=judgment since=2026-11-27 links=C-d03f3b,C-f5432f -->
### 卸载扫描王也能跑
卸载扫描王也能跑：Context 走 `FsContext`（自造数据目录 + MemPrefs + APK 资源表），
与装着 App 的设备出图**逐字节一致**（六档 md5 全同）。9 个 so + 205MB APK；
单张 0.35~0.55s，JVM 启动约 1.2s，批量一次进多张摊薄。

<!-- claim: id=C-f5432f kind=judgment since=2026-11-27 links=C-16b0db,C-2773ae -->
### 与 App 成品差距
与 App 成品差距：**不是编码、不是裁边、更不是纵向拉伸**（本轮实测推翻旧结论）：

<!-- claim: id=C-2773ae kind=judgment since=2026-11-27 links=C-f5432f,C-e494e1 -->
### 没有各向异性拉伸
- **没有各向异性拉伸**。引擎产物相对四点单应展开做 ECC 仿射，`sx=0.9987 / sy=0.9999`，
  `sy/sx=1.0012`；k 扫描最佳 `k=1.00`（SSIM 0.8465 独占峰值）；笔画竖/横厚度比 `1.000`。
  早前「裁边把纸拉长 1.29 倍」是把斜视角下 border 纵向投影跨度当成纸张真实长度去比画布高，
  属透视常识误读。`math-raw-aligned.png` 实际就是 2644×4064，没有 3544 那版。
- **真因是笔画偏细 + 基线偏弯**（驾照页有真值，三方量化）：横厚 真值 4 / 我们(17档) 3；
  竖厚 3 / 2；字块填充率 0.454~0.436 / 0.414；基线弯曲/字高 0.039 / 0.063。这正是用户说的
  「字迹补全」和「字体对齐」不到位的量化来源。

<!-- claim: id=C-e494e1 kind=judgment since=2026-11-28 links=C-2773ae,C-2a2e92 -->
### 默认档不是 `enhance`(17) 而是 `blackwhite`(19)
**默认档不是 `enhance`(17) 而是 `blackwhite`(19)**（2026-11-28 定）：驾照页 26 档全扫，
真值 → 缩到产物尺寸 → ECC 仿射 → 比较 SSIM/L1：

<!-- claim: id=C-2a2e92 kind=judgment since=2026-11-27 links=C-e494e1,C-9c6762 -->
### | 档 | SSIM | L1 | 横厚 | 竖厚 | 填充 | 对比 | |-…
| 档 | SSIM | L1 | 横厚 | 竖厚 | 填充 | 对比 |
|---|---|---|---|---|---|---|
| 19 黑白 | **0.9681** | **5.72** | 4 | 3 | 0.467 | 246 |
| 17 增强（旧默认） | 0.9621 | 6.44 | 4 | 3 | 0.414 | 239 |
| 11 省墨 | 0.9584 | 6.85 | 4 | 4 | 0.493 | 247 |
| 15 增亮 | 0.9547 | 8.24 | 3 | 3 | 0.406 | 208 |
| 真值本身 | — | — | 4 | 3 | 0.436 | 255 |

<!-- claim: id=C-9c6762 kind=rule since=2026-11-27 links=C-2a2e92,C-2bdcc1 -->
### 19 档笔画厚度与真值一致、填充率最贴、SSIM/L1 全面压过 17 档
19 档笔画厚度与真值一致、填充率最贴、SSIM/L1 全面压过 17 档。`-1/0/10/12/13/21~25` 全部同图
（SSIM 0.9135），说明这些码是 App 的组合预设而非独立档。**选档判据必须是有真值那一页的
SSIM，不要凭「App 默认哪档」推断。**

<!-- claim: id=C-2bdcc1 kind=rule since=2026-11-27 links=C-9c6762,C-b229a7 -->
### 验收口径（别再用错的）
**验收口径（别再用错的）**：真值比产物大 1.4%，必须先把真值缩到产物尺寸再 ECC 对齐，
否则 1 像素位移就能把 SSIM 从 0.95 打到 0.47（那 0.46 是假差距，不是画质差距）。

<!-- claim: id=C-b229a7 kind=judgment since=2026-11-27 links=C-2bdcc1,C-aa6c42 -->
### `trim` 不是旋钮，别再找它
**`trim` 不是旋钮，别再找它**：`TRIM_PIXEL=5` 只在废弃的 `src/Main.java`（自串 JNI 的
`harness.dex`）里；主路径 `CsPipeline` 只传布尔 `enableTrim`，像素阈值由扫描王自己的
`AppConfigJson` 决定。早前「源码 5 / 实测 0 更好」的所谓矛盾，是在验证一个不参与执行的常量。

<!-- claim: id=C-aa6c42 kind=rule since=2026-11-28 links=C-b229a7,C-ce7619 -->
### 去弯曲/裁边的开关判决（2026-11-28 实测）
**去弯曲/裁边的开关判决（2026-11-28 实测）**：
- `usingDewarpNewModel`（flags bit12 = 4096）**是正收益**：数学页行基线弯曲/字高 0.113 → 0.092，
  再叠加曲线边框（`appLike=0`）可到 0.075。但它会把产物按「重新编辑」路径重采样放大
  （1132×776 → 3006×2056，2.65 倍），在**平纸页上纯损失**：驾照页 SSIM 从 0.9681 掉到 0.8564。
  所以默认不开，只对弯曲纸有意义，且必须处理尺寸。
- `setNeedDetectCurveBorder`（`appLike=0`）也会换 border（683,392…），但 `curveBorder` 仍 null；
  单独开时驾照页 SSIM 0.9604（略低于 base），数学页弯曲略降。
- `cropDewarpOpt`（旧 bit15/bit16）**不是开关**：0/1/2 三组产物字节完全相同（581838 B），
  真开关是 `PreferenceHelper.〇000〇〇08()`（静态无参 int getter，当前 0 → 走最老的
  `CropDewarpImagePos`）。**这几位的代码应从 `CsPipeline.java` 删掉。**
- 两趟法（先裁到 border 再喂）、补黑边（pad200/pad600）**均无效**：产物比例仍 0.653。
  画布尺寸规则不是「输入高−32」这么简单，但不构成拉伸，该方向已关闭。
- `trimImageMaxSide`(bit13/bit14)、`swapSize`/`setBorder`/`setImageBorder` 回喂四点、JPEG 质量
  （0/95/100 字节全同）**全部无效**，不必再试。

<!-- claim: id=C-ce7619 kind=judgment since=2026-11-27 links=C-aa6c42,C-4a1360 -->
### `original` 与 `gray` 产物字节相同不是 bug
**`original` 与 `gray` 产物字节相同不是 bug**：样本无彩度（`|R-B|` 均值 0.00）时灰度化
不做功。彩色样张复验：`original` 彩度 48.69 / 93,989B，`gray` 彩度 0.00 / 77,844B，两档分得开。

<!-- claim: id=C-4a1360 kind=judgment since=2026-11-27 links=C-ce7619,C-a3dd76 -->
### 代码：`Core/guard/scan_harness/`（dex 源码 + b…
代码：`Core/guard/scan_harness/`（dex 源码 + build.sh + update_manifest.py）、
`Core/guard/ports/scan_engine.py`、`Core/scripts/build_scan_harness.sh`。

<!-- claim: id=C-a3dd76 kind=rule since=2026-11-27 links=C-4a1360,C-5eeb6d -->
### 回退路径（本机算法，保留但不许当主路径） 能力挂在 Mac 守护上，三条接口
### 回退路径（本机算法，保留但不许当主路径）
能力挂在 Mac 守护上，三条接口：`GET /api/v1/scan/status`、`POST /api/v1/scan/enhance`、`POST /api/v1/scan/pdf`。代码分层照 `Core/README.md` 的硬规则：算法在 `guard/scan_runner.py`（独立子进程，不 import 进常驻进程），出站适配在 `guard/ports/scan.py`，HTTP 形状在 `guard/api/files.py`，自述在 `control.py` 的 routes 表 + `openapi.yaml`。依赖走 `uv run --with numpy --with opencv-python-headless --with pillow`，不进 `Core/.venv`。仅在没有 adb 设备 / 引擎资产缺失时启用，返回值 `engine=local` 明示。

<!-- claim: id=C-5eeb6d kind=judgment since=2026-11-27 links=C-a3dd76,C-15909a -->
### 实测数据（1116x1488 一张 A4）
实测数据（1116x1488 一张 A4）：
- 增强单张 0.2 秒（缓存命中），冷启动约 1.6 秒；上传+增强+出 PDF 全链路 1.96 秒。
- 与扫描王同页成品比：笔画宽度 2.8px vs 2.0px，墨迹完整、无丢字。

<!-- claim: id=C-15909a kind=rule since=2026-11-27 links=C-5eeb6d,C-7b309f -->
### 四条踩过的坑（改回去必坏）
四条踩过的坑（改回去必坏）：
1. Sauvola 判据必须是 `f < thresh`（墨比纸暗）。写成 `>` 会把整张纸判成前景，ink_ratio 从 0.13 翻到 0.85。
2. 掩膜「墨=255」，输出要 `255 - 掩膜` 才是白纸黑字。
3. **不能按面积删小连通块**：字符「1」「、」和噪点面积同量级，一设阈值就丢字（实测「B1、B2」被删成「B B」）。Sauvola 之后本来就没脏点。
4. **不要靠膨胀补笔**：目标笔画 2.0px，3x3 膨胀一次就到 4.0px，墨量 0.156→0.231，离扫描王更远。闭运算接断就够，`grow` 默认 0。

<!-- claim: id=C-7b309f kind=rule since=2026-11-27 links=C-15909a,C-e0e8ce -->
### 两个只有实测才发现的坑
两个只有实测才发现的坑：
- `cv2.imread(IMREAD_UNCHANGED)` **不应用 EXIF 方向**：手机竖拍（Orientation=6）会读成横躺。实测 200x100 图出来还是 (100,200)，必须走 PIL 的 `ImageOps.exif_transpose`。
- 定四角不能只认「面积最大的四边形」：已裁好的扫描件里表格外框比纸边还规整，按面积取会把标题裁掉。判据要改成**纸比周围亮、且周围结构更干净**（实测纸内 200/桌面 62；表格外 225/内 213 基本一样）。模拟拍照图定角误差 1.9px。

<!-- claim: id=C-e0e8ce kind=rule since=2026-11-27 links=C-7b309f,C-80ef1e -->
### PDF 体积
PDF 体积：二值图必须走 Flate 1bit，不能走 JPEG——同一张图 30.6KB vs 350KB，差 11 倍（二值边缘是 DCT 的最坏情况）。灰度图反过来，JPEG 更小。
<!-- claim: id=C-80ef1e kind=rule since=2026-11-29 links=C-829a55,C-e0e8ce -->
### 已弃用：扫描功能整体删除，只留「已放弃」定论（2026-11-28）
用户先判「先把最新的链路的处理效果给我看看…如果达不到，就如实汇报」，看完确认达不到扫描全能王效果（字迹补全、字体对齐差），随即拍板：「达不到的话 就清理整掉个功能 删干净」「除了记忆以外的其他痕迹都要删干净」。现行链路 = 扫描能力从守护与 App 整体移除（端口层、引擎适配、回退算法、harness、接口路由、资产与设备残留、实验产物全删），只剩记忆里这一句定论。上面所有档位/开关/参数结论一律不再是现行方案，只作为「为什么放弃」的依据。

**Why:** 差距不在颜色与裁边，真因是笔画偏细 + 基线偏弯，而这条链路拿不到它的完整编排（相机侧预计算边框、超级滤镜、字迹补全），自写编排永远差一口气；用户判定不值得继续。

**How to apply:** 再被问到扫描/OCR 出图，先说明该功能已整体删除、不要再按本文任何参数复活它；要重启必须由用户明确要求重做，且从「能不能整链搬过来」先给结论。
