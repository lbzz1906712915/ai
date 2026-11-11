// 方向感应：手机倾斜 → 移动向量。
// 优先走 App 原生桥：扩展页是明文 http，不是安全上下文，Chromium 不派发
// deviceorientation/devicemotion，网页自己监听永远是「设备不支持」；
// 原生桥不可用时才退回网页事件（浏览器/本地调试用）。
export function createTilt() {
  const nativeBridge = (typeof window !== 'undefined' && window.GuardNative) || null;
  const hasNative = !!nativeBridge && typeof nativeBridge.startTilt === 'function';
  const hasOrientation = typeof window !== 'undefined' && 'DeviceOrientationEvent' in window;
  const hasMotion = typeof window !== 'undefined' && 'DeviceMotionEvent' in window;
  let source = null;           // 'native' | 'web'
  let active = false;
  let hasData = false;
  let denied = false;
  let listening = false;
  let nx = 0, ny = 0;          // 平滑后的输入
  let zero = null;             // 校准零点（度）
  let cal = [];
  let vec = { x: 0, y: 0 };

  const DEAD = 3;    // 死区，度
  const FULL = 20;   // 打满，度

  function screenAngle() {
    if (screen.orientation && typeof screen.orientation.angle === 'number') return screen.orientation.angle;
    return window.orientation || 0;
  }

  // 把设备坐标系的角度换算到屏幕方向，再扣零点、去死区、归一化
  function feed(rx, ry) {
    hasData = true;
    const a = screenAngle() * Math.PI / 180;
    const cs = Math.cos(a), sn = Math.sin(a);
    const x = rx * cs + ry * sn;
    const y = -rx * sn + ry * cs;

    if (cal.length < 30) {
      cal.push([x, y]);
      if (cal.length === 30) {
        let sx = 0, sy = 0;
        for (const [px, py] of cal) { sx += px; sy += py; }
        zero = { x: sx / 30, y: sy / 30 };
      }
      return;
    }
    if (!zero) return;
    let dx = x - zero.x, dy = y - zero.y;
    const m = Math.hypot(dx, dy);
    if (m < DEAD) { dx = 0; dy = 0; }
    else {
      const k = Math.min(1, (m - DEAD) / (FULL - DEAD)) / m;
      dx *= k; dy *= k;
    }
    nx += (dx - nx) * 0.22;
    ny += (dy - ny) * 0.22;
    vec.x = Math.max(-1, Math.min(1, nx));
    vec.y = Math.max(-1, Math.min(1, ny));
  }

  function onOrient(e) {
    if (e.beta == null && e.gamma == null) return;
    // 竖屏：gamma 左右倾，beta 前后倾（顶边往下压=beta变小=向上走）
    feed(e.gamma || 0, e.beta || 0);
  }

  function onMotion(e) {
    const g = e.accelerationIncludingGravity;
    if (!g || (g.x == null && g.y == null)) return;
    // 沿用真机验证过的手感：原生值直接乘 57.3，不做 m/s² → g 的换算
    feed(-(g.x || 0) * 57.3, (g.y || 0) * 57.3);
  }

  // App 原生桥推来的设备坐标重力分量，口径与 accelerationIncludingGravity 一致
  function onNative(gx, gy) {
    if (!active || source !== 'native') return;
    feed(-(gx || 0) * 57.3, (gy || 0) * 57.3);
  }

  function attach() {
    if (listening) return;
    listening = true;
    window.addEventListener('deviceorientation', onOrient);
    window.addEventListener('devicemotion', onMotion);
  }

  function detach() {
    if (!listening) return;
    listening = false;
    window.removeEventListener('deviceorientation', onOrient);
    window.removeEventListener('devicemotion', onMotion);
  }

  function resetState() {
    hasData = false;
    cal = [];
    zero = null;
    nx = ny = 0;
    vec = { x: 0, y: 0 };
  }

  function detachNative() {
    try { nativeBridge && nativeBridge.stopTilt && nativeBridge.stopTilt(); } catch (_) {}
    window.onNativeTilt = null;
  }

  async function enable() {
    if (denied) return false;
    resetState();
    // 一、App 原生桥（真机扩展页的唯一可用路径）
    if (hasNative) {
      let ok = false;
      window.onNativeTilt = onNative;
      try { ok = !!nativeBridge.startTilt(); } catch (_) { ok = false; }
      if (ok) {
        source = 'native';
        active = true;
        const got = await new Promise(res => setTimeout(() => res(hasData), 1200));
        if (got) return true;
        detachNative();
        source = null;
        active = false;
        // 传感器在但数据没进来：继续试网页事件，两条路都空才算不支持
      } else {
        window.onNativeTilt = null;
      }
    }
    // 二、网页传感器事件（浏览器或本地调试）
    if (!hasOrientation && !hasMotion) return false;
    try {
      if (hasOrientation && typeof DeviceOrientationEvent.requestPermission === 'function') {
        const r = await DeviceOrientationEvent.requestPermission();
        if (r !== 'granted') { denied = true; return false; }
      }
    } catch (_) {
      denied = true;
      return false;
    }
    resetState();
    attach();
    source = 'web';
    active = true;
    // 600ms 内一个数据都没有，就当这台机器没有可用的方向传感器
    const ok = await new Promise(res => setTimeout(() => res(hasData), 600));
    if (!ok) { detach(); active = false; source = null; }
    return ok;
  }

  // 归零：把当前持机姿势当作正中，重新采 30 帧
  function reset() {
    cal = [];
    zero = null;
    nx = ny = 0;
    vec = { x: 0, y: 0 };
  }

  function disable() {
    active = false;
    if (source === 'native') detachNative();
    source = null;
    detach();
    reset();
  }

  function vector() {
    return active && hasData ? vec : { x: 0, y: 0 };
  }

  return {
    enable, disable, reset, vector,
    get active() { return active; },
    get denied() { return denied; },
    get source() { return source; }
  };
}
