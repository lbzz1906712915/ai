import SwiftUI

struct ProcessesView: View {
    @Environment(DaemonStore.self) private var store
    @Local private var processes: [MacProcess]?
    @Local private var error: String?
    @Local private var confirmTarget: MacProcess?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 10) {
                if let error { ErrorBanner(message: error) { Task { await load() } } }
                if processes == nil && error == nil {
                    LoadingCard(text: "正在读取高占用进程…")
                } else if let processes {
                    if processes.isEmpty { Text("没有高占用进程").foregroundStyle(.secondary) }
                    ForEach(processes) { row($0) }
                }
            }
            .padding(16)
        }
        .background(Color(nsColor: .windowBackgroundColor))
        .task { await load() }
        .toolbar {
            ToolbarItem { Button { Task { await load() } } label: { Label("刷新", systemImage: "arrow.clockwise") } }
        }
        .confirmationDialog(
            "确定关闭「\(confirmTarget?.name ?? "")」（PID \(confirmTarget?.pid ?? 0)）？",
            isPresented: Binding(get: { confirmTarget != nil }, set: { if !$0 { confirmTarget = nil } }),
            titleVisibility: .visible
        ) {
            Button("关闭进程", role: .destructive) {
                if let p = confirmTarget { Task { await close(p) } }
                confirmTarget = nil
            }
            Button("取消", role: .cancel) { confirmTarget = nil }
        }
    }

    private func row(_ p: MacProcess) -> some View {
        HStack(spacing: 10) {
            VStack(alignment: .leading, spacing: 2) {
                Text(p.name ?? "PID \(p.pid)").font(.body.weight(.medium))
                if let cmd = p.command {
                    Text(cmd).font(.caption2.monospaced()).foregroundStyle(.tertiary).lineLimit(1)
                }
            }
            Spacer()
            VStack(alignment: .trailing, spacing: 2) {
                Text("CPU \(p.cpuPercent.map { String(format: "%.1f%%", $0) } ?? "未知") · 内存 \(p.memoryPercent.map { String(format: "%.1f%%", $0) } ?? "未知")")
                    .font(.caption.monospacedDigit())
                Text("PID \(p.pid)").font(.caption2).foregroundStyle(.secondary)
            }
            if p.closable == true {
                Button("关闭") { confirmTarget = p }
                    .buttonStyle(.bordered).controlSize(.small).tint(DSHColor.red)
            } else {
                Text("受保护").font(.caption2).foregroundStyle(.tertiary)
            }
        }
        .padding(.horizontal, 12).padding(.vertical, 8)
        .background(RoundedRectangle(cornerRadius: 8).fill(.background).shadow(radius: 1))
    }

    private func load() async {
        error = nil
        do { processes = (try await store.client.get(MacProcessList.self, "/api/v1/mac/processes")).processes ?? [] }
        catch { self.error = error.localizedDescription }
    }

    private func close(_ p: MacProcess) async {
        do { _ = try await store.client.postVoid("/api/v1/mac/processes/close", body: ["pid": p.pid]) }
        catch { self.error = "关闭失败：\(error.localizedDescription)" }
        await load()
    }
}
