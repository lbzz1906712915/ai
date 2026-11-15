/**
 * 正文字号：设置里一个滑块，存 localStorage，落到 <html> 的 --字号 上。
 * 聊天正文、目录名、代码编辑器都读这个变量，改一处全跟着变。
 */

const 存储键 = "fangcun-font";

export const 字号最小 = 11;
export const 字号最大 = 17;
export const 字号默认 = 13;

export function 读字号(): number {
  const n = Number(localStorage.getItem(存储键));
  if (!Number.isFinite(n) || n <= 0) return 字号默认;
  return Math.min(字号最大, Math.max(字号最小, Math.round(n)));
}

export function 应用字号(n: number = 读字号()) {
  document.documentElement.style.setProperty("--字号", `${n}px`);
}

export function 存字号(n: number) {
  localStorage.setItem(存储键, String(n));
  应用字号(n);
}
