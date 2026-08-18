# 股票工具维护记忆

- 技能归档在 `skill/stock-quote/`，可复用工具归档在 `tools/stock-quote/`。
- 行情主渠道：东方财富 push2/push2his；备用：新浪 hq/quotes、腾讯 qt/ifzq。
- 公告主渠道：巨潮资讯网 `cninfo.com.cn`，先用 topSearch 获取 orgId，再用 hisAnnouncement/query 获取公告列表，PDF 从 static.cninfo.com.cn 下载。
- 恒力石化示例：代码 `600346`，巨潮 orgId 形如 `gssh0600346`。
- 不把 API Token、Cookie、私钥、动态设备信息和运行缓存放入仓库。
- 行情和公告工具的目标是减少 Web Search 使用；新闻、研报和非公告外部信息仍需单独查证。
