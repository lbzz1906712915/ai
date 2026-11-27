"""重写 assets/runtime/camscanner/manifest.json：以当前磁盘文件为准算 sha256。

资产目录被 .gitignore 排除（专有二进制不入库），manifest 是唯一的完整性凭据：
换库、重编 dex、换 APK 之后必须重跑，否则 ensure_deployed 会按旧尺寸判断而漏推。

为什么连 APK 一起登记：扫描王没装时，Context 完全靠这份 APK（资源表 + dexPath），
它是运行时必需资产，不是「取证残留」，必须能被校验和同步。
"""
import hashlib
import json
import pathlib

ROOT = pathlib.Path('/Users/mac/AI/assets/runtime/camscanner')
LIB = ROOT / 'lib' / 'arm64-v8a'
APK = ROOT / 'camscanner.apk'


def digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def entry(path):
    return {'bytes': path.stat().st_size, 'sha256': digest(path)}


libs = {p.name: entry(p) for p in sorted(LIB.glob('*.so'))}
dex = {p.name: entry(p) for p in sorted(ROOT.glob('*.dex'))}

payload = {
    'source': 'com.intsig.camscanner APK (arm64-v8a)',
    'engine': {
        'scannercs': 'WB_v367_CC_SDK_r',
        'pagescanner': 'v0.1.2_dewarp_try_resize_imagestitch_crop_cancel_dewarp_bug-588ea80d',
        'magicenhancer': 'v0.0.9-4ea7ef5e',
    },
    'license': '79421895ae6636767d7300455003-PnzFpnaare',
    'licenseSource': 'AndroidManifest meta-data com.intsig.camscanner.scanner',
    'pipeline': 'ImageProgressClient.executeProgress（扫描王自己的编排方法，不打散重写）',
    'pipelineSteps': [
        'decodeImage', 'checkDocDirection', 'deBlurImage', 'rotateBeforeTrim',
        'checkAndDetectImageBorder', 'detectImageCurveBorder', 'rotateBorderAndRawImage',
        'autoScaleBeforeEnhance', 'trimImage', 'deMoireImage', 'detectRotation',
        'doImageDetectService', 'rotateImage', 'enhanceImage', 'saveImage',
    ],
    'trimPixel': 5,
    'trimPixelSource': 'AppConfigJson.trim_image_boundary_param 默认值；裁不裁由 enableTrim 开关控制',
    'modes': {'original': -1, 'brighten': 15, 'enhance': 17,
              'blackwhite': 19, 'saveink': 11, 'gray': 10},
    'modeAliases': {'magic': 'enhance', 'linear': 'brighten', 'color': 'original'},
    'modeLabels': {'original': '原图', 'brighten': '增亮', 'enhance': '增强锐化',
                   'blackwhite': '黑白', 'saveink': '省墨', 'gray': '灰度'},
    'poisonModes': [18],
    'libs': libs,
    'dex': dex,
    'apk': dict(entry(APK), role='DexClassLoader 的 dexPath（保住 META-INF/services）'
                                  ' 与自造 Context 的资源表来源'),
    'context': {
        'installed': 'createPackageContext("com.intsig.camscanner")，读真机那份偏好',
        'installedCondition': '仅当扫描王已安装；卸载后这条必然 NameNotFoundException',
        'portable': 'FsContext（boot/FsContext.java）：自造数据目录 + MemPrefs + APK 资源表',
        'verified': '同一张样张六档产物，装与不装扫描王逐字节一致（md5 相同）',
    },
    'deviceRoot': '/data/local/tmp/guard-scan',
}

(ROOT / 'manifest.json').write_text(json.dumps(payload, indent=1, ensure_ascii=False) + '\n',
                                    encoding='utf-8')
total = sum(v['bytes'] for v in libs.values())
print(f'{len(libs)} libs {total / 1048576:.1f} MB; dex {list(dex)}; apk {payload["apk"]["bytes"]}')
