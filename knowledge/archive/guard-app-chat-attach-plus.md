---
name: guard-app-chat-attach-plus（已退役）
description: 聊天加号上传契约——输入框左侧加号弹图片/文件选择、附件 chip 条、端上重编码 JPEG 后走 files/upload、prompt
aliases: 聊天加号, 上传附件, 图片上传, 发文件, 附件 chip
type: project
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-b7425a kind=judgment since=2026-11-10 links=- -->
### 聊天加号上传（2026-11-10 用户定，全链路实装）
**聊天加号上传（2026-11-10 用户定，全链路实装）**：手机聊天输入框发图片/文件给 AI，入口是输入框左侧 42dp 加号（不是桌面/web 那种"框内加号"——终端与纯原生页都可以有入口，形态按各自技术办）。

<!-- claim: id=C-c693a7 kind=rule since=2026-11-10 links=- -->
### 端上（GuardServiceManager）
**端上（GuardServiceManager）**：
① `page_chat.xml` 输入行加 `chat_attach`（ic_plus，bg_input 底）＋输入框上方 `chat_attached_scroll`/`chat_attached` 附件条；两个矢量新增：`ic_plus.xml`、`ic_close.xml`（Lucide，描边语言照 ic_arrow_down，尺寸 18/14dp 视觉）。
② 点加号弹无框实底菜单（照会话分支/删除弹层同款：bg_inner、白字、pressScale、宽度按两行裸量取宽；PopupWindow 单例 `attachMenuPop`），两行：**图片**＝`ActivityResultContracts.PickVisualMedia(ImageOnly)`、**文件**＝`GetContent("*/*")`。选择器注册挂在 Activity 属性（`chatImagePick`/`chatDocPick`），落点统一 `chatAttachSink`——聊天页是构造期才建的，`registerForActivityResult` 不能放 buildChatPage。
③ 附件态放**类字段**（`chatAttach`/`chatAttachStrip`/`renderAttachStripNow()`）：`fun send()` 定义在附件态代码之前，局部变量挂不住；chatPage 是单例，随页同寿就是作用域。chip＝图标（ic_file_image/ic_file_doc，accent 色）＋名字（168dp maxLines1 MIDDLE 截断）＋叉（ic_close 灰）。
④ 上传链：选完先 `prepareChatAttach` 备本机缓存（`cr.getType` 判型；**引擎不收的图 HEIC/AVIF 等一律 BitmapFactory 解码重编码 JPEG92，超 2000px 先降采样**；引擎只直接收 JPEG/PNG/GIF/WebP）→ 流式上传既有 `POST /api/v1/files/upload`（memory: guard-app-file-share-and-upload，先写完正文再取响应码）→ 回包 `path`（电脑侧绝对路径）挂 `macPath`；本机缓存文件用后即删。上传名加毫秒戳（守护重名后缀只到 HHMMSS，同秒同名的第二件会互相覆盖）。
⑤ 发送：`text` 与附件**至少有一样**；`files=[{uri:"file://"+path, name}]` 塞进 prompt 请求体；**附件名必须看得见（2026-11-10 用户报"不展示名字以为没引用成功"），且图片不走正文气泡（同日用户定"图片和消息气泡不要用同一个"）**——活气泡与历史回放统一把 `[附件 名字]` 行拆出来：**图片名转「引用」附件条同款 chip**（`makeSentAttChip`：bg_input 实底＋ic_file_image accent 图标＋名字超 168dp 中间截断，右对齐排在气泡**之前**——先看到带了什么再看说了什么，2026-11-10 用户定；无叉），文件名维持文本标记留在气泡里；拆分走 `splitAttTags` 一个函数（两端同款格式），纯图片发送正文为空时空气泡藏掉（user 与 assistant 同一复位口径）；这些都只是本地展示，发给引擎的 text 仍是原文；**发送成功（Envelope 有 sessionId）才清附件条**，失败留着好重发。

<!-- claim: id=C-ac8791 kind=rule since=2026-11-10 links=- -->
### 守护（guard/bridge.py、control.py、openapi_bridge）
**守护（guard/bridge.py、control.py、openapi_bridge）**：
① `bridge.send_prompt(..., files=None)`：`_validate_attach_files` 门口拦明面问题——必须 file:// 且 paths 真实存在于这台 Mac、是文件不是目录、非空，一批≤8 个，单个≤20MiB（serve 同拒，但守护先翻译成人话）；过验后按 serve 契约整形 {uri, name?, description?} 透传。
② `control.py` /api/v1/bridge/prompt：`files` 必须是对象数组；正文校验放宽为"text 与 files 至少有一样"；HELP 自述与 openapi.yaml 同步补 files（required 文案、maxItems 8、20MiB、file:// 必须真实存在）。**files 的校验块必须在 text 校验之前**（text 校验要先读 files 判"至少有一样"，顺序倒了就是 referenced before assignment）。
③ 历史回放：`opencode_bridge._messages_v1` 给 user 消息的每个 file 补一条 `[附件 名字]` 文本 part（不外泄 base64 data）——回放里看得到附件用过；APP 打开历史/静默回填自动继承。
④ serve 端实拍（v2.2.6）：prompt 收 files 后**按文件字节判型读入并 base64 内联进 user 消息**，file:// 指向 cwd 以外的路径也放行；模型层照旧按支持度取舍——**图片必须发给支持视觉输入的模型**（如 glm-5.3-flash），纯文本模型收不到图只会得到一撮说明文字。

**Why:** 手机端和电脑聊天会话共用同一引擎，桌面端的拖图/拖文件能力手机端没有入口就是功能缺口；上传复用 files/upload 不新增接口，附件又不该在发送后无限期留在临时区。

<!-- claim: id=C-aa8d06 kind=fact since=2026-11-10 links=- -->
### 文件页「引用」进聊天（2026-11-10 用户定，全链路实装）
**文件页「引用」进聊天（2026-11-10 用户定，全链路实装）**：文件页编辑栏「全选」右侧新增 `edit_refer`（ic_quote＝Lucide message-square-quote，accent 色，32dp+6dp 口径照 editbar 五钮）。点「引用」＝选中项直接挂进聊天附件条：`ChatAttach(macPath = t.path)`——文件本来就在电脑上，**不走上传**，发送时 send() 照旧把 ready 附件按 `file://` 绝对路径塞 prompt.files。多选天然支持（同一套 selectedPaths）；拦截口径：目录不能引用（同下载）、一批 >8 个人话拦截（与守护 `_validate_attach_files` 同限）、已挂过的按 macPath 去重。挂完 `clearSelection()`＋`openChatOverStack()` 滑到聊天页——子页面栈不拆，往左滑回文件页（2026-10-30 导航契约）。同日补一处自愈：buildChatPage 绑定 `chat_attached` 视图后补调 `renderAttachStripNow()`，页面重建时把已在挂的附件条画回来（旧版只在增删时重画，重建后空白）。

**Why:** 手机聊天要带电脑侧已有的文件（截图、日志、apk），加号上传得先把文件传回电脑再发——文件明明就在电脑上，绕一圈；文件页选中态本来就拿着绝对路径，直接挂附件是最短路径。
**How to apply:** 改引用链只动端上（`referSelectedFilesToChat()` 在 downloadSelectedFiles 旁）；守护与引擎侧的 files 校验口径不变。装机走 `guard_android_build_install`（2026-11-10 构建通过，手机 7PZHLB6DQKXWYDJN 与平板 c43806ba 均已装）。

**How to apply:** 改这条链先对照两端：端上 send() 的附件收集与清条逻辑、守护 `_validate_attach_files` 的口径、serve 的判型行为。守护侧测试在 `tests/test_bridge.py::AttachFilesTest`；改动后跑 test_bridge+test_control，装机走 `guard_android_build_install`。改完 daemon 代码要用 launchctl kickstart 重启守护，桥的健康看 `/status.services.bridge`。架构参考 service-manager-chat-bridge，聊天流口径参考 service-manager-chat-stream，文件分享/上传细则参考 guard-app-file-share-and-upload。
