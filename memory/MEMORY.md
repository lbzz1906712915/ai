# MEMORY.md

> Engramory 长期记忆入口。这里只索引已经确认、可跨任务复用的事实；具体事实放在本目录的 active memory 文件中。
>
> 只存接口和文档无法表达的内容（用户偏好、方法论、无自述接口的知识）；端口、路由、调用约定、项目结构等动态/可查信息一律动态查询（守护 `GET /help`、工具服务 `GET /v1/catalog/capabilities`、Practice `GET /api/v1/practice/help`）或看 `ai/README.md` 与各项目文档。
>
> 不把目录导航、项目文档、历史日志、当前状态或临时过程写入这里。

- [workspace-location-and-operator.md](workspace-location-and-operator.md) — 用户主要在 Mac 上操作，不能假定手机端能执行终端命令
- [diagnose-tools-from-evidence.md](diagnose-tools-from-evidence.md) — 工具和网络故障先按原始报错与实测链路定位，不先入为主归因
- [feedback-content-driven-math-rendering.md](feedback-content-driven-math-rendering.md) — 公式渲染应检测实际内容，不盲信可能错误的格式元数据
- [openclaw-gateway-daemon.md](openclaw-gateway-daemon.md) — 哈尔网关唯一监督者是 LaunchAgent，失联先查 launchctl 加载状态，bootstrap 复活
- [engramory-skill-body-custom-patch.md](engramory-skill-body-custom-patch.md) — engramory 正文是本地定制（写入门槛+AGENTS 纪律），dsh 更新会覆盖需重打
- [skills-root-is-symlink-to-repo.md](skills-root-is-symlink-to-repo.md) — ~/.dsh/skills 是指向 ai/skill 的软链，技能只放真相源，不再复制
- [feedback-commit-means-push.md](feedback-commit-means-push.md) — 用户说"提交"就是提交并推送，等同推送授权，不再追问
- [supervisor-handoff-avoids-sigterm.md](supervisor-handoff-avoids-sigterm.md) — 给监督进程换代码/交接子服务时禁走其 SIGTERM 重启路径，用 kill -9 + launchd 拉起
- [dsh-daemon-merge-plan.md](dsh-daemon-merge-plan.md) — DSH 网关完成态：统一身份 dsh-gateway v2.0.0，一进程两面 8888+18883
- [feedback-android-install-no-launch.md](feedback-android-install-no-launch.md) — 开发收尾：真机只静默安装，不自动启动 App，要看界面先征得同意
- [persona/](persona/模式.md) — 用户本人的原则、决策流水与重复模式；决策/取舍类请求必读（门槛独立于上面那条）
