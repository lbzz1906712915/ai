# DSH 服务管理器

## 统一构建入口

APK 构建、打包和安装统一使用 DSH Agent 工具 `dsh_android_build_install`，项目 ID 为 `service-manager`。底层服务地址为 `http://127.0.0.1:8888`（工具路由 /v1/*，仅本机回环可调），接口为 `POST /v1/android/build`。

## 独立构建与安装

构建工具不依赖 AI 或 IDE，直接在终端运行：

```bash
./build-install-debug.sh
```

默认工具会构建并安装到已授权设备；仅构建请使用 `--no-install`。工具会：

- 自动使用 Temurin 17 Java
- 自动使用项目配置的 Android SDK
- 执行单元测试任务和 debug 构建
- 输出 `app/build/outputs/apk/debug/app-debug.apk`

构建并安装到所有已授权设备：

```bash
./build-install-debug.sh --install
```

安装到指定设备：

```bash
./build-install-debug.sh --install DEVICE_SERIAL
```

安装只覆盖 APK、校验安装结果，不会启动应用。

## 状态显示约定

异步数据未返回前一律显示“读取中…”或加载动画；只有收到真实字段后才显示“开/关”“运行中/已停止”“可用/不可用”等结论。接口失败与尚未加载必须分开显示，禁止用 Android 控件默认的 `false` 作为业务状态。

可通过环境变量覆盖工具路径：

```bash
JAVA_HOME=/path/to/jdk ANDROID_HOME=/path/to/sdk ADB=/path/to/adb ./build-install-debug.sh
```
