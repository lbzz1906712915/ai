---
name: guard-app-chat-attach-plus
description: 聊天加号上传契约——输入框左侧加号弹图片/文件选择、附件 chip 条、端上重编码 JPEG 后走 files/upload、prompt 带 files 三层校验、历史回放补 [附件 name]、空正文只带附件放行
type: project
scope: global
created: 2026-11-10
updated: 2026-11-10
---
**聊天加号上传（2026-11-10 用户定，全链路实装）**：手机聊天输入框发图片/文件给 AI，入口是输入框左侧 42dp 加号（不是桌面/web 那种"框内加号"——终端与纯原生页都可以有入口，形态按各自技术办）。

**端上（DSHServiceManager）**：
① `page_chat.xml` 输入行加 `chat_attach`（ic_plus，bg_input 底）＋输入框上方 `chat_attached_scroll`/`chat_attached` 附件条；两个矢量新增：`ic_plus.xml`、`ic_close.xml`（Lucide，描边语言照 ic_arrow_down，尺寸 18/14dp 视觉）。
② 点加号弹无框实底菜单（照会话分支/删除弹层同款：bg_inner、白字、pressScale、宽度按两行裸量取宽；PopupWindow 单例 `attachMenuPop`），两行：**图片**＝`ActivityResultContracts.PickVisualMedia(ImageOnly)`、**文件**＝`GetContent("*/*")`。选择器注册挂在 Activity 属性（`chatImagePick`/`chatDocPick`），落点统一 `chatAttachSink`——聊天页是构造期才建的，`registerForActivityResult` 不能放 buildChatPage。
③ 附件态放**类字段**（`chatAttach`/`chatAttachStrip`/`renderAttachStripNow()`）：`fun send()` 定义在附件态代码之前，局部变量挂不住；chatPage 是单例，随页同寿就是作用域。chip＝图标（ic_file_image/ic_file_doc，accent 色）＋名字（168dp maxLines1 MIDDLE 截断）＋叉（ic_close 灰）。
④ 上传链：选完先 `prepareChatAttach` 备本机缓存（`cr.getType` 判型；**引擎不收的图 HEIC/AVIF 等一律 BitmapFactory 解码重编码 JPEG92，超 2000px 先降采样**；引擎只直接收 JPEG/PNG/GIF/WebP）→ 流式上传既有 `POST /api/v1/files/upload`（memory: guard-app-file-share-and-upload，先写完正文再取响应码）→ 回包 `path`（电脑侧绝对路径）挂 `macPath`；本机缓存文件用后即删。上传名加毫秒戳（守护重名后缀只到 HHMMSS，同秒同名的第二件会互相覆盖）。
⑤ 发送：`text` 与附件**至少有一样**；`files=[{uri:"file://"+path, name}]` 塞进 prompt 请求体；有附件无文字时气泡显示 `[附件 名字1、名字2]`；**发送成功（Envelope 有 sessionId）才清附件条**，失败留着好重发。

**守护（guard/bridge.py、control.py、openapi_bridge）**：
① `bridge.send_prompt(..., files=None)`：`_validate_attach_files` 门口拦明面问题——必须 file:// 且 paths 真实存在于这台 Mac、是文件不是目录、非空，一批≤8 个，单个≤20MiB（serve 同拒，但守护先翻译成人话）；过验后按 serve 契约整形 {uri, name?, description?} 透传。
② `control.py` /api/v1/bridge/prompt：`files` 必须是对象数组；正文校验放宽为"text 与 files 至少有一样"；HELP 自述与 openapi.yaml 同步补 files（required 文案、maxItems 8、20MiB、file:// 必须真实存在）。**files 的校验块必须在 text 校验之前**（text 校验要先读 files 判"至少有一样"，顺序倒了就是 referenced before assignment）。
③ 历史回放：`opencode_bridge._messages_v1` 给 user 消息的每个 file 补一条 `[附件 名字]` 文本 part（不外泄 base64 data）——回放里看得到附件用过；APP 打开历史/静默回填自动继承。
④ serve 端实拍（v2.2.6）：prompt 收 files 后**按文件字节判型读入并 base64 内联进 user 消息**，file:// 指向 cwd 以外的路径也放行；模型层照旧按支持度取舍——**图片必须发给支持视觉输入的模型**（如 glm-5.3-flash），纯文本模型收不到图只会得到一撮说明文字。

**Why:** 手机端和电脑聊天会话共用同一引擎，桌面端的拖图/拖文件能力手机端没有入口就是功能缺口；上传复用 files/upload 不新增接口，附件又不该在发送后无限期留在临时区。

**How to apply:** 改这条链先对照两端：端上 send() 的附件收集与清条逻辑、守护 `_validate_attach_files` 的口径、serve 的判型行为。守护侧测试在 `tests/test_bridge.py::AttachFilesTest`；改动后跑 test_bridge+test_control，装机走 `guard_android_build_install`。改完 daemon 代码要用 launchctl kickstart 重启守护，桥的健康看 `/status.services.bridge`。架构参考 service-manager-chat-bridge，聊天流口径参考 service-manager-chat-stream，文件分享/上传细则参考 guard-app-file-share-and-upload。
