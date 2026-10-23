#!/usr/bin/env python3
"""Practice /help 路由自检。

验证 GET /help 返回的路由表与后端 _dispatch 真实路由一致：
对表中每条路由用占位符发一次探测请求，断言响应不是 "no route" 404。
纯 HTTP，不 import 后端模块，不读写 SQLite；POST 发空 body（必填校验会 400，
不会创建真实数据；唯一例外 POST /wrong-book/practice：空 body 幂等地开始/继续
错题练习会话，不产生重复数据）。路由被删或路径改写而未同步 HELP_ROUTES 时，本脚本报错。
另附失败响应形状断言：全服务只允许 util.fail() 那一种错误写法。

用法：python3 self_check.py [base_url]
      默认 base 为 http://127.0.0.1:19531/api/v1/practice
"""
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

DUMMY = "selfcheck-x"


def request(method, url, body=None):
    req = urllib.request.Request(url, method=method)
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, data=data, timeout=10) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()
    except urllib.error.URLError as e:
        print(f"FAIL: 无法连接 {url}（{e.reason}）；服务未运行或端口不对")
        sys.exit(2)



def check_error_shape(base):
    """失败响应形状断言：全服务只允许 util.fail() 那一种写法。

    恒含 ok=false、error、message（同一句）；能机器分支的必须带 error_code。
    探针全部只读或只校验，不写运行数据。
    """
    probes = [
        ("绘图公式非法", "GET", "/plot/function?formula=" + urllib.parse.quote("x^"), 400, True),
        ("题集不存在", "GET", "/ai/question-sets/" + DUMMY + "/detail", 404, True),
        ("出题计划项数不符", "POST", "/ai/question-plans/validate", 400, True),
        ("练习记录不存在", "GET", "/records/" + DUMMY, 404, False),
        ("未知路由", "GET", "/no-such-route-" + DUMMY, 404, True),
    ]
    bad = []
    for name, method, path, want_status, want_code in probes:
        body = {"plan": ["A:1"]} if "question-plans" in path else None
        code, text = request(method, base + path, body)
        try:
            d = json.loads(text)
        except json.JSONDecodeError:
            bad.append(f"{name}: 响应不是 JSON（{code}）")
            continue
        err, msg = d.get("error"), d.get("message")
        if code != want_status:
            bad.append(f"{name}: 状态码 {code}，期望 {want_status}")
        if d.get("ok") is not False:
            bad.append(f"{name}: 失败响应 ok 字段不是 false")
        if not isinstance(err, str) or not err:
            bad.append(f"{name}: 缺 error 字段（前端只读它）")
        if msg != err:
            bad.append(f"{name}: message 与 error 不同值")
        if want_code and not d.get("error_code"):
            bad.append(f"{name}: 缺 error_code")
    print(f"错误响应形状：{len(probes) - len(bad)}/{len(probes)} 探针合规")
    return bad


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:19531/api/v1/practice"
    status, text = request("GET", f"{base}/help")
    if status != 200:
        print(f"FAIL: GET /help 返回 {status}")
        sys.exit(1)
    routes = json.loads(text).get("routes", [])
    if not routes:
        print("FAIL: /help 未返回路由表")
        sys.exit(1)

    failures = []
    for r in routes:
        method, path = r["method"], r["path"].split("?")[0]
        path = re.sub(r"\{[^}]+\}", DUMMY, path)
        url = f"{base}{path}"
        body = {} if method in ("POST", "PUT") else None
        code, text = request(method, url, body)
        if "no route" in text:
            failures.append(f"{method} {path} -> dispatch 无此路由（/help 表与实际不符）")
        else:
            print(f"  OK {method:<6} {r['path']}")

    failures.extend(check_error_shape(base))

    print()
    if failures:
        print(f"自检失败：{len(failures)} 条路由 /help 有但后端无：")
        for f in failures:
            print(f"  - {f}")
        sys.exit(1)
    print(f"自检通过：{len(routes)} 条路由全部与后端 dispatch 一致")


if __name__ == "__main__":
    main()
