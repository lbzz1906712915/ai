"""引导器：在一台新机器（或刚克隆的仓库）上把运行时装齐。

这是唯一允许用系统 Python 跑的部分（`py -3` / `python3`）。它只做三件事：
1. 读 catalog/units.toml 的运行时期望（id / version / provider）；
2. 用版本控制器把缺的运行时装到 assets/runtime，并改写运行时登记表（mac 写共用的 runtime.json，
   Windows 写本机私有的 runtime.local.json，两台机器不会互相覆盖）；
3. 打印还缺什么（人工维护的 ffmpeg/zstd、需要 sdkmanager 的 android-sdk）。

用法（在仓库根目录）：
    python -m guard.bootstrap              # 只装守护自身要用的：python / node / opencode
    python -m guard.bootstrap --all        # 连 uv / frpc / gradle / jdk 一起装
    python -m guard.bootstrap --only node  # 只装指定单元
    python -m guard.bootstrap --check      # 只查上游最新版，不下载
"""

import argparse
import os
import pathlib
import sys
import tomllib

# 仓库布局：Core/guard/bootstrap.py；Windows 包布局：<包根>/app/guard/bootstrap.py。
# 两种布局里父目录都是程序根（仓库的 Core、包里的 app），catalog 也跟着它走。
CORE = pathlib.Path(__file__).resolve().parents[1]
ROOT = CORE.parent
CATALOG = CORE / 'catalog' / 'units.toml'

# 默认只装守护跑起来需要的；工具链按 --all 再装，避免新机首启就下几个 G。
CORE_UNITS = ('python', 'node', 'opencode')
ORDER = ('python', 'node', 'opencode', 'uv', 'frpc', 'gradle', 'jdk', 'android-sdk', 'ffmpeg', 'zstd')


def _prepare():
    """让 guard 包用仓库根的 assets 目录，而不是 ~/AI（克隆到别处也能跑）。"""
    os.environ.setdefault('GUARD_AI_ROOT', str(ROOT))
    if str(CORE) not in sys.path:
        sys.path.insert(0, str(CORE))
    os.chdir(CORE)


def declared_runtimes():
    try:
        data = tomllib.loads(CATALOG.read_text(encoding='utf-8'))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise SystemExit(f'读不了 {CATALOG}：{exc}')
    out = {}
    for item in data.get('unit') or []:
        if item.get('kind') == 'runtime':
            out[str(item['id'])] = item
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(prog='python -m guard.bootstrap',
                                     description='安装缺失的运行时（幂等，已就绪的不动）')
    parser.add_argument('--all', action='store_true', help='连工具链一起装')
    parser.add_argument('--only', default='', help='逗号分隔的单元 id，只装这些')
    parser.add_argument('--check', action='store_true', help='只查上游版本，不下载')
    args = parser.parse_args(argv)

    _prepare()
    from guard import env_control

    declared = declared_runtimes()
    if args.only:
        wanted = [x.strip() for x in args.only.split(',') if x.strip()]
        unknown = [x for x in wanted if x not in declared]
        if unknown:
            raise SystemExit(f'catalog 里没有这些运行时：{", ".join(unknown)}')
    elif args.all:
        wanted = list(ORDER)
    else:
        wanted = list(CORE_UNITS)

    failed, skipped = [], []
    for unit_id in wanted:
        meta = declared.get(unit_id)
        if not meta:
            continue
        version = meta.get('version')
        provider = meta.get('provider', 'manual')
        if args.check:
            result = env_control.check(unit_id)
            print(f'{unit_id:12} 当前 {result.get("current")}  上游 {result.get("latest") or "-"}'
                  f'  {result.get("note") or ""}')
            continue
        if provider == 'manual' or not env_control.env_providers.supported(unit_id):
            skipped.append(unit_id)
            print(f'{unit_id:12} 跳过：{provider} 没有自动安装口径，按文档手工放置')
            continue
        try:
            print(f'{unit_id:12} 安装 {version} …', flush=True)
            result = env_control.ensure(unit_id, version)
            state = '已就绪' if result.get('present') else '已安装'
            print(f'{unit_id:12} {state}：{version}')
        except Exception as exc:  # 单个失败不拖垮整轮，最后统一报
            failed.append(unit_id)
            print(f'{unit_id:12} 失败：{exc}')

    if failed:
        print(f'\n失败：{", ".join(failed)}；修好网络/上游后重跑本命令即可（已就绪的不会重装）')
        return 1
    if skipped and not args.check:
        print(f'\n未自动安装：{", ".join(skipped)}（见 catalog/units.toml 的 provider 说明）')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
