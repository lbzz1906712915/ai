package boot;

import android.content.SharedPreferences;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * 内存版 SharedPreferences。
 *
 * 只为一个目的：扫描王卸载后，没有它自己的数据目录，PreferenceManager
 * 仍然要能拿到一个可用的 SharedPreferences（否则 PreferenceUtil 构造就抛
 * "No data directory found for package android"）。
 *
 * 语义按 Android 的实现来（get 的类型不匹配返回默认值、getStringSet 返回副本、
 * Editor 先改副本再 commit）。不落盘：这些偏好只影响运行时行为，
 * 扫描管道本身不吃历史配置。
 */
public final class MemPrefs implements SharedPreferences {

    private final Map<String, Object> map = new HashMap<String, Object>();
    private final List<OnSharedPreferenceChangeListener> listeners =
            new ArrayList<OnSharedPreferenceChangeListener>();

    @Override
    public Map<String, ?> getAll() {
        synchronized (map) {
            return new HashMap<String, Object>(map);
        }
    }

    @Override
    public String getString(String key, String defValue) {
        Object v = get(key);
        return v instanceof String ? (String) v : defValue;
    }

    @Override
    public Set<String> getStringSet(String key, Set<String> defValues) {
        Object v = get(key);
        if (v instanceof Set) {
            @SuppressWarnings("unchecked")
            Set<String> s = (Set<String>) v;
            return new HashSet<String>(s);
        }
        return defValues;
    }

    @Override
    public int getInt(String key, int defValue) {
        Object v = get(key);
        return v instanceof Integer ? ((Integer) v).intValue() : defValue;
    }

    @Override
    public long getLong(String key, long defValue) {
        Object v = get(key);
        return v instanceof Long ? ((Long) v).longValue() : defValue;
    }

    @Override
    public float getFloat(String key, float defValue) {
        Object v = get(key);
        return v instanceof Float ? ((Float) v).floatValue() : defValue;
    }

    @Override
    public boolean getBoolean(String key, boolean defValue) {
        Object v = get(key);
        return v instanceof Boolean ? ((Boolean) v).booleanValue() : defValue;
    }

    @Override
    public boolean contains(String key) {
        synchronized (map) {
            return map.containsKey(key);
        }
    }

    private Object get(String key) {
        synchronized (map) {
            return map.get(key);
        }
    }

    @Override
    public Editor edit() {
        return new EditorImpl();
    }

    @Override
    public void registerOnSharedPreferenceChangeListener(
            OnSharedPreferenceChangeListener listener) {
        synchronized (listeners) {
            listeners.add(listener);
        }
    }

    @Override
    public void unregisterOnSharedPreferenceChangeListener(
            OnSharedPreferenceChangeListener listener) {
        synchronized (listeners) {
            listeners.remove(listener);
        }
    }

    private final class EditorImpl implements Editor {
        private final Map<String, Object> changes = new HashMap<String, Object>();
        private boolean clear;

        @Override
        public Editor putString(String key, String value) {
            changes.put(key, value);
            return this;
        }

        @Override
        public Editor putStringSet(String key, Set<String> values) {
            changes.put(key, values == null ? null : new HashSet<String>(values));
            return this;
        }

        @Override
        public Editor putInt(String key, int value) {
            changes.put(key, Integer.valueOf(value));
            return this;
        }

        @Override
        public Editor putLong(String key, long value) {
            changes.put(key, Long.valueOf(value));
            return this;
        }

        @Override
        public Editor putFloat(String key, float value) {
            changes.put(key, Float.valueOf(value));
            return this;
        }

        @Override
        public Editor putBoolean(String key, boolean value) {
            changes.put(key, Boolean.valueOf(value));
            return this;
        }

        @Override
        public Editor remove(String key) {
            changes.put(key, this);
            return this;
        }

        @Override
        public Editor clear() {
            clear = true;
            return this;
        }

        @Override
        public boolean commit() {
            Set<String> changed = new HashSet<String>();
            synchronized (map) {
                if (clear) {
                    map.clear();
                    clear = false;
                }
                for (Map.Entry<String, Object> e : changes.entrySet()) {
                    if (e.getValue() == this) {
                        map.remove(e.getKey());
                    } else if (e.getValue() == null) {
                        map.remove(e.getKey());
                    } else {
                        map.put(e.getKey(), e.getValue());
                    }
                    changed.add(e.getKey());
                }
                changes.clear();
            }
            synchronized (listeners) {
                for (OnSharedPreferenceChangeListener l : listeners) {
                    for (String k : changed) {
                        l.onSharedPreferenceChanged(MemPrefs.this, k);
                    }
                }
            }
            return true;
        }

        @Override
        public void apply() {
            commit();
        }
    }
}
