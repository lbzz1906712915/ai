"""LLM 调用客户端：出题流水线专用。

- 模型配置首选 DSH 工具服务（GET 8888 /v1/secret/llm）：全部 provider 名称、Key、
  模型清单由此下发；工具服务不可达时回退本地 `~/.dsh/config-vault.json`。
- 模型选择：由运行时清单动态解析，优先使用当前选择；选择可经 /ai/llm/config 接口在线切换，
  可用环境变量 PRACTICE_LLM_PROVIDER / PRACTICE_LLM_MODEL 临时覆盖。runtime/data/ai_llm.json
  仅保存用户最后一次选择，不是固定默认模型。
- 接口形态：OpenAI chat.completions 兼容（`{base_url}/chat/completions`）。
- thinking 差异（实测教训）：
  * deepseek 必须显式 disabled——思考型模型会把 max_tokens 耗在推理上导致正文为空；
  * bai 按模型分：GLM 始终思考、不支持关闭，必须显式 {"type":"enabled"}（关思考会 400，
    不传字段它自己思考）；qwen 类模型支持关闭，关不掉就等于每批多烧一千个 reasoning token
    并把一批题的耗时推到 300s 以上（详见 `_thinking_payload` 的实测数字）；
  * 其余 provider 不传该字段，由服务端用默认行为。
- 只依赖标准库；网络失败/HTTP 非 200/响应缺字段都抛 LLMError，由调用方决定重试。
- 配置读取有 5 秒 TTL 进程内缓存（provider 清单 + 选择文件），秘钥库/选择文件按 mtime
  变化即时失效；改配置最迟 5 秒对出题流水线生效。
- 凭证不写入项目文件、不进日志。
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

VAULT_PATH = Path(os.environ.get("DSH_CONFIG_VAULT", str(Path.home() / ".dsh" / "config-vault.json")))
TOOL_BASE = os.environ.get("DSH_TOOL_BASE", "http://127.0.0.1:8888")
SELECTION_PATH = Path(os.environ.get(
    "PRACTICE_LLM_SELECTION",
    str(Path(__file__).resolve().parents[1] / "data" / "ai_llm.json"),
))

# 配置缓存：出题流水线每批 chat 前都要解析 provider/selection，旧写法每次都
# 打一次工具服务 + 读两个文件。5 秒 TTL 的进程内缓存把重读频率压到最多每 5 秒一次；
# 秘钥库与选择文件额外按 mtime 即时失效（改文件不用等满 TTL），本进程内
# save_selection 直接失效缓存，切换模型立刻生效。
_CONFIG_TTL_SECONDS = 5.0
_UNRESOLVED = object()


def _file_mtime(path):
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return None


_providers_lock = threading.Lock()
_providers_cache = {"at": 0.0, "value": None, "vault_mtime": None}  # value: None = 未解析过

_selection_lock = threading.Lock()
_selection_cache = {"at": 0.0, "value": None, "mtime": None}


class LLMError(RuntimeError):
    """LLM 调用失败的统一错误；message 为具体原因。"""


def _providers_from_tool_service(timeout=5):
    """从 DSH 工具服务读全部模型配置；不可达/空配置返回 None（调用方回退本地）。"""
    try:
        request = urllib.request.Request(
            f"{TOOL_BASE}/v1/secret/llm", headers={"Accept": "application/json"})
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        raw = ((data or {}).get("data") or {}).get("providers") or []
    except Exception:
        return None
    providers = []
    for item in raw:
        api_key = item.get("apiKey") or ""
        base_url = str(item.get("baseURL") or "").rstrip("/")
        models = [m.get("id") for m in item.get("models") or [] if m.get("id")]
        if not api_key or not base_url or not models:
            continue
        providers.append({
            "id": item.get("id"), "name": item.get("name") or item.get("id"),
            "base_url": base_url, "api_key": api_key, "models": models,
        })
    return providers or None


def _providers_from_vault():
    """回退：直接读本地 config-vault（与工具服务同源文件）。"""
    try:
        vault = json.loads(VAULT_PATH.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError, OSError):
        return None
    providers = []
    for item in (vault.get("llm") or {}).get("providers") or []:
        api_key = item.get("apiKey") or ""
        base_url = str(item.get("baseURL") or "").rstrip("/")
        models = [m.get("id") for m in item.get("models") or [] if m.get("id")]
        if not api_key or not base_url or not models:
            continue
        providers.append({
            "id": item.get("id"), "name": item.get("name") or item.get("id"),
            "base_url": base_url, "api_key": api_key, "models": models,
        })
    return providers or None


def _cached_providers():
    """TTL 内的问题服务商清单（工具服务优先，vault 兜底）。

    连「两边都拿不到」的失败也缓存 5 秒，避免工具服务故障时每个批次都吃满
    连接超时；vault 文件 mtime 一变（含失败期间被修好）立即强制重查。
    """
    now = time.monotonic()
    vault_mtime = _file_mtime(VAULT_PATH)
    with _providers_lock:
        entry = _providers_cache
        if entry.get("value") is not None and now - entry["at"] < _CONFIG_TTL_SECONDS \
                and entry["vault_mtime"] == vault_mtime:
            return None if entry["value"] is _UNRESOLVED else entry["value"]
        providers = _providers_from_tool_service() or _providers_from_vault()
        entry["at"] = time.monotonic()
        entry["value"] = providers or _UNRESOLVED
        entry["vault_mtime"] = vault_mtime
        return providers or None


def available_providers():
    """返回 (脱敏 provider 清单, 来源)；/ai/llm/config 专用，绝不含 apiKey。

    这是给人看的配置面板，保持每次直读（不走 TTL 缓存），切换后回显才是实况。
    """
    providers = _providers_from_tool_service()
    if providers:
        return providers, "tool-service"
    providers = _providers_from_vault()
    if providers:
        return providers, "vault-file"
    raise LLMError("工具服务与本地秘钥库都没有可用的 LLM 配置")


def _resolve_selection(provider_id, model_id):
    """选择优先级：显式参数 > 环境变量 > 选择文件；未选择时交给动态清单首项。"""
    if not provider_id:
        provider_id = os.environ.get("PRACTICE_LLM_PROVIDER") or ""
    if not model_id:
        model_id = os.environ.get("PRACTICE_LLM_MODEL") or ""
    if not provider_id or not model_id:
        stored = load_selection()
        provider_id = provider_id or stored.get("provider") or ""
        model_id = model_id or stored.get("model") or ""
    return provider_id or "", model_id or ""


def _read_selection_file():
    try:
        data = json.loads(SELECTION_PATH.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError, OSError):
        return {"provider": "", "model": ""}
    if not isinstance(data, dict):
        return {"provider": "", "model": ""}
    return {"provider": str(data.get("provider") or ""), "model": str(data.get("model") or "")}


def load_selection():
    """读出题模型选择文件；缺失/损坏时返回空选择。

    带 5 秒 TTL 的进程内缓存：mtime 一变立刻重读，本进程 save_selection 直接失效。
    """
    now = time.monotonic()
    mtime = _file_mtime(SELECTION_PATH)
    with _selection_lock:
        entry = _selection_cache
        if entry.get("value") is not None and now - entry["at"] < _CONFIG_TTL_SECONDS \
                and entry["mtime"] == mtime:
            return dict(entry["value"])
        data = _read_selection_file()
        entry["at"] = time.monotonic()
        entry["value"] = data
        entry["mtime"] = _file_mtime(SELECTION_PATH)
        return dict(data)


def invalidate_selection_cache():
    """测试/外部改写选择文件后可显式失效（本进程 save_selection 会自动做）。"""
    with _selection_lock:
        _selection_cache["value"] = None


def save_selection(provider_id, model_id):
    """校验并持久化出题模型选择；provider/model 必须在工具服务清单里。"""
    providers = _providers_from_tool_service() or _providers_from_vault()
    if not providers:
        raise LLMError("没有可用的 LLM 配置，无法切换模型")
    provider = next((p for p in providers if p["id"] == provider_id), None)
    if provider is None:
        ids = "、".join(p["id"] for p in providers)
        raise LLMError(f"没有这个模型服务商：{provider_id}（可选：{ids}）")
    if model_id not in provider["models"]:
        raise LLMError(f"{provider_id} 没有模型 {model_id}（可选：{'、'.join(provider['models'])}）")
    SELECTION_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = SELECTION_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"provider": provider_id, "model": model_id},
                              ensure_ascii=False), encoding="utf-8")
    tmp.replace(SELECTION_PATH)
    invalidate_selection_cache()
    return {"provider": provider_id, "model": model_id}


def load_provider(provider_id=None, model_id=None):
    """解析出题用模型配置（含 apiKey）；缺配置或凭证时抛 LLMError。"""
    providers = _cached_providers()
    if not providers:
        raise LLMError("没有可用的 LLM 配置（工具服务不可达且本地秘钥库无配置）")
    want_p, want_m = _resolve_selection(provider_id, model_id)
    provider = next((p for p in providers if p["id"] == want_p), None) if want_p else None
    if provider is None:
        provider = providers[0]
    model = want_m if want_m in provider["models"] else provider["models"][0]
    return {"id": provider["id"], "name": provider["name"], "base_url": provider["base_url"],
            "api_key": provider["api_key"], "model": model}


def _thinking_payload(provider, thinking):
    """按 provider + 模型决定 thinking 字段：见模块 docstring 的实测教训。

    bai 不能按服务商一刀切（2026-09-25 实测）：
    - GLM 关不掉思考，传 disabled 直接 400，必须显式 enabled；
    - qwen 类模型 disabled 有效且差距巨大：同一道 2 题小请求，disabled 12.5s / 508 completion
      token，enabled 15.9s / 649，不传字段 23.9s / 1225（其中 958 是 reasoning token）。
      按服务商强制 enabled 时，出题一批 5 题要 265–539s，正好撞在 300s 墙钟上反复重试，
      一整套还没生成完就把 30 分钟任务预算烧光（任务 gen-827f5f733b 即此因判死）。
    """
    if provider.get("id") == "deepseek":
        return {"type": "disabled"}
    if provider.get("id") == "bai":
        if "glm" in str(provider.get("model") or "").lower():
            return {"type": "enabled"}   # GLM 始终思考：不支持 disabled，必须显式 enabled
        # 其余 bai 模型：关得掉就关掉。注意不能像别的 provider 那样"不传字段"——
        # 实测不传时服务端仍自己思考（2 题小请求多烧 958 个 reasoning token、耗时翻倍）。
        return {"type": "disabled" if thinking == "disabled" else thinking}
    if thinking == "disabled":
        return None  # 其他 provider 缺省不传
    return {"type": thinking}


def chat(provider, messages, max_tokens=4096, temperature=0.9, timeout=240, thinking="disabled"):
    """一次对话补全调用；返回 assistant 文本。网络/协议错误抛 LLMError。"""
    url = f"{provider['base_url']}/chat/completions"
    payload = {
        "model": provider["model"],
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "stream": False,
    }
    think = _thinking_payload(provider, thinking)
    if think is not None:
        payload["thinking"] = think
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {provider['api_key']}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8")[:200]
        except Exception:
            pass
        raise LLMError(f"LLM HTTP {exc.code}：{detail or exc.reason}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise LLMError(f"LLM 连接失败：{exc}") from exc
    except ValueError as exc:
        raise LLMError(f"LLM 响应不是 JSON：{exc}") from exc
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMError(f"LLM 响应缺 choices/message：{str(data)[:200]}") from exc
    if not isinstance(content, str) or not content.strip():
        raise LLMError("LLM 返回了空内容")
    usage = data.get("usage") or {}
    return {
        "text": content.strip(),
        "prompt_tokens": int(usage.get("prompt_tokens") or 0),
        "completion_tokens": int(usage.get("completion_tokens") or 0),
    }
