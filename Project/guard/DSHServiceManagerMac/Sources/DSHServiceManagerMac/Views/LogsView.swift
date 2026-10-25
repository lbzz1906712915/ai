import SwiftUI

struct LogsView: View {
    @Environment(DaemonStore.self) private var store
    @Local private var port: Int = 8888
    @Local private var lines: [LogLine] = []
    @Local private var streaming = false
    @Local private var error: String?
    @Local private var seq = 0
    @Local private var streamTask: Task<Void, Never>?

    private let ports: [(Int, String)] = [(8888, "控制操作"), (10585, "隧道 frpc")]

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 10) {
                Picker("日志源", selection: $port) {
                    ForEach(ports, id: \.0) { Text("\($0.1)（:\($0.0)）").tag($0.0) }
                }
                .pickerStyle(.segmented)
                .fixedSize()
                .onChange(of: port) { _, _ in restart() }

                Toggle("实时推送", isOn: $streaming)
                    .toggleStyle(.button).controlSize(.small)
                    .onChange(of: streaming) { _, on in on ? start() : stop() }

                Button("清空") { lines = [] }
                    .buttonStyle(.bordered).controlSize(.small)
                Spacer()
                Text("\(lines.count) 行").font(.caption).foregroundStyle(.secondary)
            }
            .padding(10)

            if let error { ErrorBanner(message: error).padding(.horizontal, 10) }

            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 2) {
                        if lines.isEmpty {
                            Text(streaming ? "已连接，等待新日志…" : "日志为空")
                                .foregroundStyle(.secondary).padding(20)
                        }
                        ForEach(lines) { entry in
                            logRow(entry).id(entry.id)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(8)
                }
                .background(Color(nsColor: .textBackgroundColor))
                .onChange(of: lines.count) { _, _ in
                    if let last = lines.last { proxy.scrollTo(last.id, anchor: .bottom) }
                }
            }
        }
        .onAppear { start() }
        .onDisappear { stop() }
    }

    private func logRow(_ entry: LogLine) -> some View {
        HStack(spacing: 8) {
            if let d = entry.detail {
                Text(d.m ?? "·").font(.caption2.monospaced().weight(.semibold))
                    .foregroundStyle(methodColor(d.m))
                    .frame(width: 44, alignment: .leading)
                Text(d.path ?? "").font(.caption.monospaced()).lineLimit(1)
                Text(d.status.map(String.init) ?? "")
                    .font(.caption2.monospaced())
                    .foregroundStyle((d.status ?? 0) >= 400 ? DSHColor.red : DSHColor.green)
                if let via = d.via { Text(via).font(.caption2).foregroundStyle(DSHColor.ice) }
                Spacer()
                if let t = d.t { Text(t.suffix(15)).font(.caption2).foregroundStyle(.tertiary) }
            } else {
                Text(entry.text).font(.caption.monospaced()).lineLimit(1)
                Spacer()
            }
        }
        .padding(.horizontal, 8).padding(.vertical, 3)
        .background(RoundedRectangle(cornerRadius: 4).fill(entry.detail == nil ? Color.clear : Color.primary.opacity(0.05)))
    }

    private func methodColor(_ m: String?) -> Color {
        switch m {
        case "POST": return DSHColor.amber
        case "DELETE": return DSHColor.red
        default: return DSHColor.ice
        }
    }

    private func restart() { lines = []; if streaming { start() } }

    private func start() {
        stop()
        streaming = true
        error = nil
        streamTask = Task {
            let path = "/api/v1/logs/stream?port=\(port)&tail=50"
            do {
                for try await line in store.client.streamLines(path) {
                    if Task.isCancelled { break }
                    if line.hasPrefix(":") { continue } // 心跳
                    guard line.hasPrefix("data:") else { continue }
                    let json = String(line.dropFirst(5)).trimmingCharacters(in: .whitespaces)
                    guard let data = json.data(using: .utf8),
                          let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { continue }
                    let text = obj["line"] as? String ?? ""
                    var detail: LogDetail?
                    if let d = obj["detail"], let dd = try? JSONSerialization.data(withJSONObject: d) {
                        detail = try? JSONDecoder().decode(LogDetail.self, from: dd)
                    }
                    seq += 1
                    await MainActor.run {
                        lines.append(LogLine(text: text, detail: detail, id: seq))
                        if lines.count > 800 { lines.removeFirst(lines.count - 800) }
                    }
                }
                await MainActor.run { streaming = false }
            } catch {
                if !Task.isCancelled {
                    await MainActor.run { self.error = "日志流断开：\(error.localizedDescription)"; streaming = false }
                }
            }
        }
    }

    private func stop() {
        streamTask?.cancel()
        streamTask = nil
        streaming = false
    }
}
