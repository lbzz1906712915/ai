/**
 * Memory Gate / 构建纪律闸门（PI 侧，2026-10-29）
 *
 * 目的：把「动手前先检索长期记忆」「Android 构建安装只走守护工具」从软规则变成机制。
 * 之前这两条只写在 AGENTS.md 与记忆里，agent 可以完全无视就去跑 ./gradlew；本扩展直接拦。
 *
 * 规则：
 * 1) 会话开始后，未调用过 guard_memory_search 之前，除检索本身外的所有工具调用一律拒绝
 *    （读文件、搜代码、跑命令都在内）。理由：开头就错了，后面全都错——先检索再动手是硬前置。
 *    紧急绕行：启动环境变量 PI_MEMORY_GATE=off 可关掉本闸门（MCP 故障时用）。
 * 2) bash 命令真的调用本地构建/调试工具链（gradle/gradlew/adb/sdkmanager/avdmanager/emulator）一律拒绝，
 *    要求改用守护 MCP 工具 android.build-install。
 *    只看每段命令的第一个词（可带路径），所以 grep/cat 里提到这些词不算违规；
 *    heredoc 正文不参与判断，但 sh -c "…" 里的实际命令会被追进去看。
 *    每次拦截都记入 ~/AI/.tmp/pi-policy-violations.log 供人工回看。
 * 3) 检索一旦发生即解锁，不强制按任务粒度重复检索。
 */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { appendFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

/** 本机禁止直连的构建/调试工具链：一律走守护 MCP 的 android.build-install。 */
const FORBIDDEN_TOOLS = ["gradlew", "gradle", "adb", "sdkmanager", "avdmanager", "emulator"];

/** 变体拼接常见残片（用于识别绕过滤写法）。 */
const OBFUSCATION_HINTS = ["grad", "adb", "emul", "sdkman"];

function violationLogPath(): string {
	return join(homedir(), "AI", ".tmp", "pi-policy-violations.log");
}

function logViolation(kind: string, detail: string): void {
	try {
		appendFileSync(
			violationLogPath(),
			`${new Date().toISOString()} [${kind}] ${detail.replace(/\n/g, " ")}\n`,
			"utf-8",
		);
	} catch {
		// 日志写不进去不能影响拦截本身
	}
}

/** 只剥掉 heredoc 正文，保留引号内文本（引号里可能正是真命令，如 sh -c "./gradlew x"）。 */
function stripHeredoc(command: string): string {
	return command.replace(/<<-?\s*['"]?(\w+)['"]?[\s\S]*?^\s*\1\s*$/gm, " ");
}

/** 取命令名（去掉路径前缀）。 */
function baseName(token: string): string {
	const clean = token.replace(/^['"]|['"]$/g, "");
	return (clean.split("/").pop() ?? clean).toLowerCase();
}

/** 按命令分隔符切段，但引号内的内容不切开（引号里的竖线不是管道）。 */
function splitSegments(code: string): string[] {
	const seps = new Set(["\n", ";", "|", "&", "(", ")", "`"]);
	const out: string[] = [];
	let cur = "";
	let quote: string | null = null;
	for (const ch of code) {
		if (quote) {
			cur += ch;
			if (ch === quote) quote = null;
			continue;
		}
		if (ch === '"' || ch === "'") {
			quote = ch;
			cur += ch;
			continue;
		}
		if (seps.has(ch)) {
			out.push(cur);
			cur = "";
			continue;
		}
		cur += ch;
	}
	out.push(cur);
	return out.map((s) => s.trim()).filter(Boolean);
}

/** 把命令切成段，逐段取第一个词。 */
function commandHeads(command: string): string[] {
	const heads: string[] = [];
	const segments = splitSegments(stripHeredoc(command));
	for (const seg of segments) {
		const tokens = seg.match(/"[^"]*"|'[^']*'|\S+/g) ?? [];
		let i = 0;
		// 跳过环境变量赋值前缀（A=1 ./gradlew ...）
		while (i < tokens.length && /^[A-Za-z_][A-Za-z0-9_]*=/.test(tokens[i])) i++;
		// 跳过 sudo/env/nohup/time 这类包装
		while (i < tokens.length && ["sudo", "env", "command", "nohup", "time", "xcrun", "exec"].includes(baseName(tokens[i]))) i++;
		const first = tokens[i];
		if (!first) continue;
		heads.push(baseName(first));
		// sh -c "…" / bash -c '…'：追进引号里的真命令
		if (["sh", "bash", "zsh", "dash"].includes(baseName(first)) && tokens[i + 1] === "-c") {
			const rest = tokens.slice(i + 2).join(" ").replace(/^['"]|['"]$/g, "").trim();
			const inner = rest.match(/\S+/);
			if (inner) heads.push(baseName(inner[0]));
		}
	}
	return heads;
}

/** 判断一条 bash 命令是否在调用本地构建/调试工具链。 */
function buildToolViolation(command: string): string | undefined {
	for (const head of commandHeads(command)) {
		if (FORBIDDEN_TOOLS.includes(head)) return head;
	}
	// 变量拼接绕过：既有变量展开/赋值，又出现工具名残片
	const code = stripHeredoc(command);
	const flat = code.toLowerCase().replace(/[^a-z0-9]/g, "");
	const hasExpansion = /\$\{|\$\(|\$[A-Za-z_]|`/.test(code);
	const hasAssignment = /(^|[;\s&|])[A-Za-z_][A-Za-z0-9_]*=/.test(code);
	if (hasExpansion && hasAssignment) {
		for (const hint of OBFUSCATION_HINTS) {
			if (flat.includes(hint)) return `${hint}*（变量拼接绕过）`;
		}
	}
	return undefined;
}

export default function (pi: ExtensionAPI) {
	if (process.env.PI_MEMORY_GATE === "off") return;

	let memorySearched = false;
	// guard-hub 不在线时（守护停了、MCP 没连上）就不拿检索当门闩，否则会话彻底做不了事
	let gateEnabled = false;

	const hasGuardHub = (): boolean => {
		try {
			const servers = pi.getMcpServers?.() ?? {};
			return Object.keys(servers).some((k) => k.toLowerCase().includes("guard"));
		} catch {
			return false;
		}
	};

	pi.on("session_start", async () => {
		memorySearched = false;
		gateEnabled = hasGuardHub();
	});

	pi.on("mcp_servers_change", async () => {
		gateEnabled = hasGuardHub();
	});

	pi.on("tool_call", async (event) => {
		const toolName = event.toolName;

		// 检索记忆：codemode 脚本里调用 guard_memory_search，或直接调用 MCP 记忆工具
		const isSearchCall =
			toolName.includes("guard_memory_search") ||
			(typeof event.input?.code === "string" && event.input.code.includes("guard_memory_search"));
		if (isSearchCall) {
			memorySearched = true;
			return undefined;
		}

		// 规则 2：本地构建/调试工具链一律拒绝（与是否检索过无关）
		if (toolName === "bash") {
			const command = String(event.input?.command ?? "");
			const hit = buildToolViolation(command);
			if (hit) {
				logViolation("build-tool", `${hit} :: ${command}`);
				return {
					block: true,
					reason:
						`本地构建/调试命令（${hit}）已被禁用：Android 构建与安装只走守护工具 ` +
						`guard_android_build_install（project=service-manager），设备状态以守护实时发现为准。` +
						`禁止用变量拼接等方式绕过本闸门（已记录）。`,
				};
			}
		}

		// 规则 1：未检索记忆不放行任何操作（检索本身除外）
		if (!memorySearched && gateEnabled) {
			logViolation("memory-gate", `未检索记忆即调用 ${toolName}`);
			return {
				block: true,
				reason:
					"动手前先检索长期记忆：调用 guard_memory_search（kind=search，q=本次任务关键词）一次即可解锁，" +
					"命中条目后用 read 读原文（记忆全量目录用 kind=index 查，索引只是标题级，不等于记忆全貌）。" +
					"在检索之前读代码、跑命令都被拦，因为开头判断错后面全错。",
			};
		}

		return undefined;
	});
}
