"""模型库：守护侧模型清单的唯一真相源（只投影到 Goose，与 Harness 无关）。

- 存储：SQLite 单表（~/.dsh/models.db，DSH_MODELS_DB_PATH 可覆写），表 models：
  provider + model_id 主键，name/context_window/max_tokens/enabled/extra/updated_at。
  进程内单连接 + 锁，建表幂等（与 lowxi.db 同一套惯例）。
- 只存模型清单：供应商的 baseURL/apiKeyEnv/displayName 不在这里抄第二份，
  投影层直接沿用 Goose 供应商文件里现有的值。
- extra 存模型对象里我们不管理的字段（JSON），需要时原样带回，
  免得接口改一个 maxTokens 就把别的字段吃掉。
- 本模块不对外：外部一律走 HTTP（/api/v1/harness/models/*），投影层是唯一调用方。
"""
import json
import sqlite3
import threading
from datetime import datetime, timezone

from . import config

_lock = threading.RLock()
_conn = None

_SCHEMA = (
    'CREATE TABLE IF NOT EXISTS models ('
    'provider TEXT NOT NULL, model_id TEXT NOT NULL, name TEXT, '
    'context_window INTEGER, max_tokens INTEGER, enabled INTEGER NOT NULL DEFAULT 1, '
    'extra TEXT, updated_at TEXT NOT NULL, PRIMARY KEY (provider, model_id))')


def _db():
    """进程内单连接；建表幂等。"""
    global _conn
    if _conn is None:
        config.MODELS_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        _conn = sqlite3.connect(str(config.MODELS_DB_PATH), check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.execute(_SCHEMA)
        _conn.commit()
    return _conn


def reset_connection():
    """丢开进程内连接（测试换库路径时用）。"""
    global _conn
    with _lock:
        if _conn is not None:
            _conn.close()
            _conn = None


def _now():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')


def _extra_of(row):
    try:
        value = json.loads(row['extra']) if row['extra'] else {}
    except ValueError:
        value = {}
    return value if isinstance(value, dict) else {}


def _row_to_model(row):
    return {'provider': row['provider'], 'id': row['model_id'], 'name': row['name'] or row['model_id'],
            'contextWindow': row['context_window'], 'maxTokens': row['max_tokens'],
            'enabled': bool(row['enabled']), 'extra': _extra_of(row)}


def _rows(provider=None):
    if provider is None:
        return _db().execute(
            'SELECT * FROM models ORDER BY provider, rowid').fetchall()
    return _db().execute(
        'SELECT * FROM models WHERE provider = ? ORDER BY rowid', (provider,)).fetchall()


def list_models(provider=None):
    """模型清单：先按供应商、再按加入顺序。"""
    with _lock:
        return [_row_to_model(row) for row in _rows(provider)]


def providers():
    with _lock:
        return [row[0] for row in _db().execute(
            'SELECT DISTINCT provider FROM models ORDER BY provider').fetchall()]


def get_model(provider, model_id):
    with _lock:
        row = _db().execute('SELECT * FROM models WHERE provider = ? AND model_id = ?',
                            (provider, model_id)).fetchone()
    return _row_to_model(row) if row else None


def count(provider=None):
    with _lock:
        if provider is None:
            return _db().execute('SELECT COUNT(*) FROM models').fetchone()[0]
        return _db().execute('SELECT COUNT(*) FROM models WHERE provider = ?',
                             (provider,)).fetchone()[0]


def is_empty():
    return count() == 0


def upsert_model(provider, model_id, name=None, context_window=None, max_tokens=None,
                 enabled=True, extra=None):
    """新增或更新一个模型；未给的字段保留库里原值。返回更新后的模型。"""
    provider, model_id = (provider or '').strip(), (model_id or '').strip()
    if not provider or not model_id:
        raise ValueError('provider 和 model 必须是非空字符串')
    with _lock:
        current = get_model(provider, model_id) or {}
        merged_extra = dict(current.get('extra') or {})
        if extra:
            merged_extra.update(extra)
        row = (provider, model_id,
               name if name is not None else current.get('name') or model_id,
               context_window if context_window is not None else current.get('contextWindow'),
               max_tokens if max_tokens is not None else current.get('maxTokens'),
               1 if enabled else 0,
               json.dumps(merged_extra, ensure_ascii=False) if merged_extra else None,
               _now())
        _db().execute(
            'INSERT INTO models (provider, model_id, name, context_window, max_tokens, '
            'enabled, extra, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) '
            'ON CONFLICT(provider, model_id) DO UPDATE SET name=excluded.name, '
            'context_window=excluded.context_window, max_tokens=excluded.max_tokens, '
            'enabled=excluded.enabled, extra=excluded.extra, updated_at=excluded.updated_at', row)
        _db().commit()
        return get_model(provider, model_id)


def set_enabled(provider, model_id, enabled):
    """只翻开关；模型不在库里返回 None。"""
    with _lock:
        if get_model(provider, model_id) is None:
            return None
        _db().execute('UPDATE models SET enabled = ?, updated_at = ? '
                      'WHERE provider = ? AND model_id = ?',
                      (1 if enabled else 0, _now(), provider, model_id))
        _db().commit()
        return get_model(provider, model_id)


def remove_model(provider, model_id):
    """删除；不存在返回 False。"""
    with _lock:
        cursor = _db().execute('DELETE FROM models WHERE provider = ? AND model_id = ?',
                               (provider, model_id))
        _db().commit()
        return cursor.rowcount > 0


def replace_provider(provider, models):
    """整组替换某供应商的模型（种子/同步用）：一个事务里先清后写，不半途留残缺。"""
    provider = (provider or '').strip()
    if not provider:
        raise ValueError('provider 必须是非空字符串')
    with _lock:
        _db().execute('DELETE FROM models WHERE provider = ?', (provider,))
        for model in models:
            model_id = (model.get('id') or '').strip()
            if not model_id:
                continue
            extra = model.get('extra') or {}
            _db().execute(
                'INSERT INTO models (provider, model_id, name, context_window, max_tokens, '
                'enabled, extra, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                (provider, model_id, model.get('name') or model_id,
                 model.get('contextWindow'), model.get('maxTokens'),
                 1 if model.get('enabled', True) else 0,
                 json.dumps(extra, ensure_ascii=False) if extra else None, _now()))
        _db().commit()
        return list_models(provider)
