# 市场晨报 Dashboard

固定网页读取 `data/current.json`，每天只替换这一份数据，不生成按日期堆积的网页。

本地查看：在项目根目录运行 `python3 -m http.server 19532 --directory .`，然后打开 `http://127.0.0.1:19532/web/`。

更新清理：先把新报告写入 `data/next.json`，再执行 `python3 scripts/cleanup.py data/next.json`。脚本先校验，再原子替换 current.json，成功后清理临时文件和旧报告；失败时保留上一份有效报告。
