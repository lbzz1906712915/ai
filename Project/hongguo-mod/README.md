# 红果去更新弹窗

改包作者在 AndroidManifest 里塞了隐藏 ContentProvider `okhttp3.Cookiee$Init`
（authorities `com.phoenix.read.preview.init`），配合 `lib/arm64-v8a/libcookiee.so`
在应用启动时联网拉取更新文案并弹窗。弹窗标题/正文不在安装包里，是服务器下发的。

改法：只把该 provider 的 `android:enabled` 改成 false，其余文件零改动。

- `hongguo-original.apk` 平板原始包（作者签名）
- `hongguo_noupdate_signed.apk` 成品（v2+v3，CN=hg 自签）
- `hongguo-mod.keystore` 自签密钥，口令 `hongguo123`，别名 `hg`
  **以后升级必须用同一密钥签，否则又要卸载重装。**

重打步骤：
1. `python3 patch_manifest.py` 生成 patched manifest
2. `python3 repack.py` 重打包
3. `zipalign -P 16 -f -v 4 <in> <aligned>`
4. `apksigner sign --ks hongguo-mod.keystore --ks-pass pass:hongguo123 --key-pass pass:hongguo123 --ks-key-alias hg --v1-signing-enabled false --v2-signing-enabled true --v3-signing-enabled true --out <out> <aligned>`
