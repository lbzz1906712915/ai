# MEMORY.md

> Engramory 长期记忆入口：`/Users/mac/Library/Application Support/DeepSeekHarness/ai/memory/MEMORY.md`。这里只索引已经确认、可跨任务复用的事实；具体事实放在本目录的 active memory 文件中。
>
> 只存接口和文档无法表达的内容（用户偏好、方法论、无自述接口的知识）；端口、路由、调用约定、项目结构等动态/可查信息一律动态查询（守护 `GET /help`、工具服务 `GET /v1/catalog?kind=capabilities`、Practice `GET /api/v1/practice/help`）或看 `ai/README.md` 与各项目文档。
>
> 不把目录导航、项目文档、历史日志、当前状态或临时过程写入这里。

- [workspace-location-and-operator.md](workspace-location-and-operator.md) — 用户主要在 Mac 上操作，不能假定手机端能执行终端命令
- [diagnose-tools-from-evidence.md](diagnose-tools-from-evidence.md) — 工具和网络故障先按原始报错与实测链路定位，不先入为主归因
- [feedback-content-driven-math-rendering.md](feedback-content-driven-math-rendering.md) — 公式渲染应检测实际内容，不盲信可能错误的格式元数据
- [engramory-skill-body-custom-patch.md](engramory-skill-body-custom-patch.md) — engramory 正文是本地定制（写入门槛+AGENTS 纪律），dsh 更新会覆盖需重打
- [skills-root-is-symlink-to-repo.md](skills-root-is-symlink-to-repo.md) — ~/.dsh/skills 是指向当前 Harness ai/skill 的软链，技能只放真相源，不再复制
- [feedback-commit-means-push.md](feedback-commit-means-push.md) — 用户说"提交"就是提交并推送，等同推送授权，不再追问
- [supervisor-handoff-avoids-sigterm.md](supervisor-handoff-avoids-sigterm.md) — 给监督进程换代码/交接子服务时禁走其 SIGTERM 重启路径，用 kill -9 + launchd 拉起
- [dsh-daemon-merge-plan.md](dsh-daemon-merge-plan.md) — DSH 网关完成态：统一身份 dsh-gateway v2.0.0，一进程两面 8888+18883
- [dsh-plugin-inject-fatal-load.md](dsh-plugin-inject-fatal-load.md) — 插件启动读未声明服务抛 cannot get property "X" without inject，插件树 apply 失败 fatal 使整站起不来
- [feedback-android-install-no-launch.md](feedback-android-install-no-launch.md) — 开发收尾：真机只静默安装，不自动启动 App，要看界面先征得同意
- [android-build-environment-diagnosis.md](android-build-environment-diagnosis.md) — Android 壳构建需继承守护程序注入的 Java/Gradle/SDK 环境，直接构建可能误报缺 Java
- [bridge-proxy-host-identity-root-cause.md](bridge-proxy-host-identity-root-cause.md) — dsh-bridge 的 3082 代理需声明本机身份，否则模型页误判为远程浏览器；插件更新需保留此根因修复
- [valuation-expectation-framework.md](valuation-expectation-framework.md) — 估值框架：涨跌由价格里已预支的预期与业绩兑现的差值决定（土豆看财报）
- [leek-index-methodology.md](leek-index-methodology.md) — 韭菜指数指标构成与判读规则：六维分/五级韭菜/热度分，公式未公开、推断已标注
- [csi-dividend-channel-rule.md](csi-dividend-channel-rule.md) — 中证红利画线法：4% 年化通道、不抄顶回测、红利科技跷跷板（土豆看财报）
- [liehuo-yanjing-methodology.md](liehuo-yanjing-methodology.md) — 烈火眼镜交易方法论：箱体低买高卖、放量大涨出货识别、不割肉+分仓纪律；"大棋局"仅个人推断
- [persona/](persona/模式.md) — 用户本人的原则、决策流水与重复模式；决策/取舍类请求必读（门槛独立于上面那条）
- [archived-d751f87c.md](archived-d751f87c.md) — 来自归档会话 session-d751f87c-17b9-4b40-8dc7-b2cd614b134d 的提炼
- [archived-3da9147b.md](archived-3da9147b.md) — 来自归档会话 session-3da9147b-2302-4bce-b56a-4fb0b9ffcd55 的提炼
- [archived-6e4fa8cb.md](archived-6e4fa8cb.md) — 来自归档会话 session-6e4fa8cb-0e42-4b91-8b00-f4b69887052d 的提炼
- [user-practice-question-quality.md](user-practice-question-quality.md) — 时政题偏好政策内涵、重大事件与去重考点
- [user-interactive-prototype-first.md](user-interactive-prototype-first.md) — 交互先网页草稿确认，滑动必须真实可拖动
- [user-engineering-audit-discipline.md](user-engineering-audit-discipline.md) — 全项目审计与入口分层偏好
- [user-model-selection-and-audit.md](user-model-selection-and-audit.md) — 模型动态选择与契约文档一致性偏好
- [user-storage-and-runtime-boundaries.md](user-storage-and-runtime-boundaries.md) — 统一配置存档、动态发现连接、第三方插件外围接入
