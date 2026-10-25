import SwiftUI

struct LoopView: View {
    @Environment(DaemonStore.self) private var store
    @Local private var status: LoopStatus?
    @Local private var error: String?
    @Local private var input = ""
    @Local private var resolved: [String: JSONValue]?
    @Local private var target = "650"
    @Local private var gap = "20"
    @Local private var busy = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                if let error { ErrorBanner(message: error) }

                statusCard

                VStack(alignment: .leading, spacing: 8) {
                    SectionTitle(title: "启动新任务")
                    HStack {
                        TextField("网易云链接 / 数字 ID", text: $input)
                            .textFieldStyle(.roundedBorder)
                        Button("解析") { Task { await resolve() } }
                            .buttonStyle(.bordered).disabled(busy || input.isEmpty)
                    }
                    if let resolved { preview(resolved) }
                    HStack(spacing: 8) {
                        TextField("目标遍数", text: $target).textFieldStyle(.roundedBorder).frame(width: 80)
                        TextField("间隔秒", text: $gap).textFieldStyle(.roundedBorder).frame(width: 70)
                        Button("开始播放") { Task { await start() } }
                            .buttonStyle(.borderedProminent).tint(DSHColor.green)
                            .disabled(busy || resolved == nil)
                    }
                    Text("解析拿到清单后才能启动；播放只走官方网页链路、静音计数。")
                        .font(.caption).foregroundStyle(.secondary)
                }
                .padding(12)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(RoundedRectangle(cornerRadius: 10).fill(.background).shadow(radius: 1))

                HStack(spacing: 8) {
                    Button("打开登录窗口扫码") { Task { await login() } }
                        .buttonStyle(.bordered)
                    Button("停止播放", role: .destructive) { Task { await stop() } }
                        .buttonStyle(.bordered).tint(DSHColor.red)
                        .disabled(status?.active != true)
                }
            }
            .padding(16)
        }
        .background(Color(nsColor: .windowBackgroundColor))
        .task { await load() }
        .toolbar {
            ToolbarItem { Button { Task { await load() } } label: { Label("刷新", systemImage: "arrow.clockwise") } }
        }
    }

    private var statusCard: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                SectionTitle(title: "当前状态")
                Spacer()
                if let s = status {
                    HonestDot(value: s.active, trueText: s.active == true ? "播放中" : "未激活", falseText: "未激活")
                }
            }
            if status == nil {
                LoadingCard(text: "正在读取播放状态…")
            } else if let s = status {
                HStack(spacing: 16) {
                    info("曲目", s.songName ?? "—")
                    info("类型", s.kind ?? "—")
                    info("计数", "\(s.count.map { String(format: "%.0f", $0) } ?? "—") / \(s.target.map { String(format: "%.0f", $0) } ?? "—")")
                    info("引擎", s.engineAlive == true ? "存活" : (s.engineAlive == false ? "未运行" : "未知"))
                }
                if let count = s.count, let target = s.target, target > 0 {
                    ProgressView(value: min(count / target, 1))
                        .tint(DSHColor.ice)
                }
            }
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 10).fill(.background).shadow(radius: 1))
    }

    private func info(_ label: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(label).font(.caption).foregroundStyle(.secondary)
            Text(value).font(.callout)
        }
    }

    private func preview(_ r: [String: JSONValue]) -> some View {
        let songs: [JSONValue] = { if case .array(let a)? = r["songs"] { return a }; return [] }()
        let name: String = { if case .string(let s)? = r["name"] { return s }; return "" }()
        return HStack {
            Image(systemName: "checkmark.circle.fill").foregroundStyle(DSHColor.green)
            Text("已解析：\(name)（\(songs.count) 首）").font(.callout)
            Spacer()
        }
    }

    private func load() async {
        do { status = try await store.client.get(LoopStatus.self, "/api/v1/loop/status") }
        catch { self.error = error.localizedDescription }
    }

    private func resolve() async {
        busy = true; error = nil; resolved = nil
        do {
            let data = try await store.client.fetch("/api/v1/loop/resolve", method: "POST",
                                                    body: ["input": input], timeout: 30)
            if let obj = try? JSONSerialization.jsonObject(with: data) as? [String: JSONValue] {
                resolved = obj
            } else { error = "解析回包格式异常" }
        } catch { self.error = "解析失败：\(error.localizedDescription)" }
        busy = false
    }

    private func start() async {
        guard let resolved else { error = "先解析再启动"; return }
        var playlist: [[String: String]] = []
        if case .array(let songs)? = resolved["songs"] {
            for case .object(let s) in songs {
                var entry: [String: String] = [:]
                if case .string(let id)? = s["id"] { entry["id"] = id }
                if case .string(let n)? = s["name"] { entry["name"] = n }
                playlist.append(entry)
            }
        }
        guard !playlist.isEmpty else { error = "清单是空的，无法启动"; return }
        var name = ""
        if case .string(let n)? = resolved["name"] { name = n }
        var kind = ""
        if case .string(let k)? = resolved["kind"] { kind = k }
        busy = true; error = nil
        do {
            _ = try await store.client.postVoid("/api/v1/loop/start", body: [
                "playlist": playlist, "name": name, "kind": kind,
                "target": Int(target) ?? 650, "gap": Int(gap) ?? 20,
            ], timeout: 30)
        } catch { self.error = "启动失败：\(error.localizedDescription)" }
        busy = false
        await load()
    }

    private func stop() async {
        error = nil
        do { try await store.client.postVoid("/api/v1/loop/stop") }
        catch { self.error = "停止失败：\(error.localizedDescription)" }
        await load()
    }

    private func login() async {
        error = nil
        do { try await store.client.postVoid("/api/v1/loop/login", timeout: 30) }
        catch { self.error = "登录窗口打开失败：\(error.localizedDescription)" }
    }
}
