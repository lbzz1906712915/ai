import { useEffect, useRef, useState, type MouseEvent as 鼠标事件 } from "react";
import "./App.css";
import ChatPane from "./modules/chat/ChatPane";
import CodePane, { type 定位请求 } from "./modules/code/CodePane";
import { api, type SessionMeta } from "./lib/api";
import { 存主题, 读主题, type 主题模式 } from "./lib/主题";
import 方寸标 from "./components/方寸标";
import { 存字号, 读字号, 字号最小, 字号最大 } from "./lib/字号";

/** 会话标签只露前 8 个字，超了打省略号。 */
function 短名(名: string) {
  const 净 = (名 || "").trim() || "新会话";
  const 字 = [...净];
  return 字.length > 8 ? 字.slice(0, 8).join("") + "…" : 净;
}

// 聊天固定宽度，开不开代码面板都一样，正文不重排
const 聊天宽 = 400;
// 展开代码面板时给它的宽度（目录树 232 + 预览区，太窄会把代码挤成一列）
const 代码宽 = 760;

/** 顶栏代码面板开关的图标（参考 OpenCode 那种细线条图标）。 */
function 代码图标() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path
        d="M9 6.5 3.8 12 9 17.5M15 6.5 20.2 12 15 17.5"
        stroke="currentColor"
        strokeWidth="1.7"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
export default function App() {
  const [会话, set会话] = useState<SessionMeta[]>([]);
  const [当前, set当前] = useState<string | null>(null);
  const [看代码, set看代码] = useState(false);
  const [目标, set目标] = useState<定位请求 | null>(null);
  const [错误, set错误] = useState("");
  const [设置开, set设置开] = useState(false);
  const [主题, set主题] = useState<主题模式>(() => 读主题());
  const [字号, set字号] = useState(() => 读字号());
  const 是全屏 = useRef(false);

  /** 换外观：存盘 + 立刻落到 <html data-theme>，代码面板自己跟着重上色。 */
  const 换主题 = (m: 主题模式) => {
    set主题(m);
    存主题(m);
  };

  /** 换字号：直接落到 <html> 的 --字号，正文与代码一起变。 */
  const 换字号 = (n: number) => {
    set字号(n);
    存字号(n);
  };

  // macOS 菜单「设置…」在 Rust 侧 emit，这里收；点左上角 App 图标开的是同一个面板
  useEffect(() => {
    let 卸: (() => void) | undefined;
    (async () => {
      try {
        const { listen } = await import("@tauri-apps/api/event");
        卸 = await listen("fangcun-settings", () => set设置开(true));
      } catch {
        /* 浏览器预览里没有 Tauri 事件，忽略 */
      }
    })();
    return () => 卸?.();
  }, []);

  // 设置面板打开时 Esc 关掉；顺带锁住后面的键盘操作
  useEffect(() => {
    if (!设置开) return;
    const 按 = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") set设置开(false);
    };
    window.addEventListener("keydown", 按);
    return () => window.removeEventListener("keydown", 按);
  }, [设置开]);

  const 拉列表 = async (选中?: string | null) => {
    try {
      const list = await api.sessions();
      set会话(list);
      set错误("");
      if (选中 !== undefined) set当前(选中);
      // 首屏默认落在最近一个会话上，避免一进来是空页
      else set当前((cur) => cur ?? list[0]?.id ?? null);
    } catch (e) {
      set错误(`连不上后端：${(e as Error).message}`);
    }
  };

  useEffect(() => {
    拉列表();
  }, []);

  /**
   * 顶栏拖动窗口。
   * WKWebView 不认 -webkit-app-region，必须在 mousedown 里显式调 startDragging；
   * 顶栏上的按钮自己处理点击，不要抢它们的鼠标事件。
   */
  const 拖窗 = async (e: 鼠标事件<HTMLElement>) => {
    if (e.button !== 0) return;
    if ((e.target as HTMLElement).closest("button, input, a")) return;
    try {
      const { getCurrentWindow } = await import("@tauri-apps/api/window");
      await getCurrentWindow().startDragging();
    } catch {
      /* 浏览器预览，忽略 */
    }
  };

  /**
   * 是否在原生全屏。直接看窗口有没有铺满整个屏幕（全屏时菜单栏隐藏，高度也到位），
   * 不去问系统接口——那条路被拒过一次，整段逻辑就哑了。
   */
  const 满屏 = () => {
    const s = window.screen;
    if (!s) return false;
    const 根 = document.documentElement;
    return 根.clientWidth >= s.availWidth - 2 && 根.clientHeight >= s.height - 2;
  };

  /**
   * 按 CSS 像素改窗口宽度（高度不动）。
   * 浏览器里没有 Tauri API，直接忽略；原生窗口里按实测宽度补差，避免边框误差。
   */
  const 设窗宽 = async (目标: number) => {
    if (!("__TAURI_INTERNALS__" in window)) return; // 浏览器预览
    if (满屏()) return;
    try {
      const { getCurrentWindow, LogicalSize } = await import("@tauri-apps/api/window");
      const 窗 = getCurrentWindow();
      const 物理 = await 窗.innerSize();
      const 缩放 = window.devicePixelRatio || 1;
      const 高 = Math.round(物理.height / 缩放);
      let 宽 = Math.round(目标);
      for (let i = 0; i < 2; i++) {
        await 窗.setSize(new LogicalSize(宽, 高));
        const 实际 = document.documentElement.clientWidth;
        const 差 = 目标 - 实际;
        if (Math.abs(差) < 2) break;
        宽 += 差;
      }
    } catch (e) {
      set错误(`调整窗口宽度失败：${(e as Error).message}`);
    }
  };

  /** 展开代码面板要的窗口宽度：屏幕不够宽就按屏幕来，聊天仍占 400。 */
  const 开面板宽 = () => {
    const 屏宽 = window.screen?.availWidth || 0;
    const 理想 = 聊天宽 + 代码宽;
    return 屏宽 > 0 ? Math.min(理想, 屏宽) : 理想;
  };

  // 开/关代码面板：窗口跟着加宽或收窄，聊天那 400px 一直不变
  const 切代码 = async () => {
    if (看代码) {
      set看代码(false);
      await 设窗宽(聊天宽);
    } else {
      set看代码(true);
      await 设窗宽(开面板宽());
      // setSize 被拒时别装作没事，至少让人知道
      if (
        "__TAURI_INTERNALS__" in window &&
        !满屏() &&
        document.documentElement.clientWidth < 聊天宽 + 200
      ) {
        set错误(`窗口没能加宽（当前 ${document.documentElement.clientWidth}px）`);
      }
    }
  };

  /**
   * 启动时把窗口宽度对齐到当前面板状态：面板收着就收成聊天宽。
   * 热更新重载后窗口会保留旧宽度，不校一次右边就是一整块空白。
   */
  useEffect(() => {
    const 校 = () => {
      void 设窗宽(看代码 ? 开面板宽() : 聊天宽);
    };
    const 时 = window.setTimeout(校, 150);
    return () => window.clearTimeout(时);
    // 只在首帧校一次，之后的开合各有自己的处理
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  /** 点消息里的文件路径：代码面板没开就先开，再让面板定位到那个文件。 */  const 开文件 = async (path: string) => {
    set目标({ 路径: path, 序: Date.now() });
    if (!看代码) {
      set看代码(true);
      await 设窗宽(开面板宽());
    }
  };

  /** 删会话：删的是当前会话就退到最近一个，列表一起刷新。 */
  const 删会话 = async (id: string) => {
    try {
      await api.removeSession(id);
      const list = await api.sessions();
      set会话(list);
      if (当前 === id) set当前(list[0]?.id ?? null);
      set错误("");
    } catch (e) {
      set错误(`删除会话失败：${(e as Error).message}`);
    }
  };

  /**
   * 全屏联动：没展开代码就自动展开，退出全屏后保持展开，
   * 并把窗口宽度补回能放下代码面板的宽度（退出全屏窗口会回到进屏前的尺寸）。
   */
  useEffect(() => {
    let 计时: number | undefined;
    let 补时: number | undefined;

    const 查 = () => {
      const fs = 满屏();
      if (fs === 是全屏.current) return;
      是全屏.current = fs;

      if (fs) {
        set看代码(true); // 全屏宽度足够，直接铺开
      } else if (补时 === undefined) {
        // 退出全屏时窗口在动画中，等它落定再补宽度
        补时 = window.setTimeout(async () => {
          补时 = undefined;
          if (!document.querySelector(".右")) return;
          await 设窗宽(开面板宽());
        }, 600);
      }
    };

    const 调度 = () => {
      if (计时) window.clearTimeout(计时);
      计时 = window.setTimeout(查, 120);
    };

    window.addEventListener("resize", 调度);
    return () => {
      window.removeEventListener("resize", 调度);
      if (计时) window.clearTimeout(计时);
      if (补时) window.clearTimeout(补时);
    };
  }, []);

  return (
    <div className="框">
      <header className="顶栏" onMouseDown={拖窗}>
        <button className="品牌钮" onClick={() => set设置开(true)} title="方寸 · 设置">
          <方寸标 size={22} />
        </button>

        <nav className="会话条">
          {会话.map((s) => (
            <div
              key={s.id}
              className={s.id === 当前 ? "会话 选中" : "会话"}
              onClick={() => set当前(s.id)}
              title={s.name || "未命名会话"}
              role="button"
              tabIndex={0}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") set当前(s.id);
              }}
            >
              <span className="会话名">{短名(s.name)}</span>
              <button
                className="关闭"
                title="删除会话"
                onClick={(e) => {
                  e.stopPropagation();
                  删会话(s.id);
                }}
              >
                <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true">
                  <path
                    d="M1.6 1.6 8.4 8.4M8.4 1.6 1.6 8.4"
                    stroke="currentColor"
                    strokeWidth="1.5"
                    strokeLinecap="round"
                  />
                </svg>
              </button>
            </div>
          ))}
        </nav>

        <button
          className="加号"
          onClick={() => set当前(null)}
          title="新会话（发出第一条消息时创建）"
        >
          +
        </button>

        <button
          className={看代码 ? "代码钮 开" : "代码钮"}
          onClick={切代码}
          title={看代码 ? "收起代码面板" : "展开代码面板"}
        >
          {代码图标()}
        </button>
      </header>

      {错误 && <div className="错误 顶部">{错误}</div>}

      <div className="主体">
        <section className="左">
          <ChatPane
            sessionId={当前}
            onOpenFile={开文件}
            onCreated={(id) => {
              set当前(id);
              拉列表(id);
            }}
          />
        </section>

        {看代码 && (
          <aside className="右 开">
            <CodePane 打开={目标} />
          </aside>
        )}
      </div>

      {设置开 && (
        <div
          className="设置蒙层"
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) set设置开(false);
          }}
        >
          <div className="设置卡" role="dialog" aria-label="设置">
            <div className="设置头">
              <span>设置</span>
              <button className="设置关" onClick={() => set设置开(false)} title="关闭">
                <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
                  <path
                    d="M2 2 10 10M10 2 2 10"
                    stroke="currentColor"
                    strokeWidth="1.6"
                    strokeLinecap="round"
                  />
                </svg>
              </button>
            </div>

            <div className="设置组">
              <div className="设置项">
                <div className="设置名">
                  外观
                  <span className="设置注">跟随系统时，系统换深浅会立刻跟着变</span>
                </div>
                <div className="分段">
                  {(
                    [
                      ["auto", "跟随系统"],
                      ["light", "浅色"],
                      ["dark", "深色"],
                    ] as [主题模式, string][]
                  ).map(([值, 标题]) => (
                    <button
                      key={值}
                      className={主题 === 值 ? "段 选" : "段"}
                      onClick={() => 换主题(值)}
                    >
                      {标题}
                    </button>
                  ))}
                </div>
              </div>

              <div className="设置项">
                <div className="设置名">字体大小</div>
                <div className="滑杆">
                  <input
                    type="range"
                    min={字号最小}
                    max={字号最大}
                    step={1}
                    value={字号}
                    onChange={(e) => 换字号(Number(e.target.value))}
                    aria-label="字体大小"
                  />
                  <span className="滑杆值">{字号}</span>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
