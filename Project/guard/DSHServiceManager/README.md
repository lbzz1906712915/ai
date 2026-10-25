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

## 工具页底座开发规范

### 定位

工具页只做**底座**：渲染并承载 Mac 网关注册的算法模块。APP 不实现任何算法逻辑、不内嵌 Python 运行时。新增算法 APP 端零代码改动。

### 模块来源与渲染

- 模块清单唯一来源是网关管理面（`/status` 的服务列表），字段：`id`、`name`、`port`、状态、启停操作、健康检查。
- 工具页按清单**动态生成卡片**；禁止在 APP 里硬编码服务名、端口或模块数量。清单里没有的卡片不允许存在。
- 未知新增字段忽略不报错，保证网关先扩展、APP 后适配。

### 算法执行位置

- 所有算法进程跑在 Mac 侧（独立解释器 + 仅回环 HTTP，指尖跟踪即此模式），APP 只把帧推给网关转发层，收结果。
- APP 不直连算法端口（算法端口只监听 127.0.0.1，也连不上）。

### 明确不做：APP 内嵌 Python

- 实测对比：当前 APK 5.3 MB；内嵌 Chaquopy（CPython + numpy + opencv-python，arm64 单架构）约增加 80–120 MB，体积翻 20 倍以上。
- 除体积外还有：opencv/onnxruntime 在 Android 轮子残缺、每个算法更新都要重新编译发版、算法与 APP 生命周期强耦合。
- 手机→Mac→回传的延迟问题不由"内嵌 Python"解决；若将来确需端侧推理，走原生方案（如 MediaPipe Hands，约 +10–15 MB），属独立立项，不改变底座定位。

### 新增算法流程（对照现状待改造）

1. 算法产物放 Mac 侧 `guard/modules/<id>/`，含清单（入口解释器或可执行文件、端口、健康检查路径、显示名）。
2. 网关扫描清单动态注册为服务（替代 `config.py` 的 `FIXED_SERVICES` 硬编码字典）。
3. APP 工具页自动出现该卡片。APP 不发版。
