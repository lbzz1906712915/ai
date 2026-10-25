import SwiftUI

struct ModelsView: View {
    @Environment(DaemonStore.self) private var store
    @Local private var providers: [ModelProvider]?
    @Local private var error: String?
    @Local private var busyKey: String?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                if let error { ErrorBanner(message: error) { Task { await load() } } }
                if providers == nil && error == nil {
                    LoadingCard(text: "正在读取模型清单…")
                } else if let providers {
                    ForEach(providers) { provider in
                        VStack(alignment: .leading, spacing: 6) {
                            HStack(spacing: 6) {
                                Text(provider.name ?? provider.id).font(.headline)
                                if provider.configured == false {
                                    Text("未配置").font(.caption2).foregroundStyle(DSHColor.amber)
                                }
                            }
                            ForEach(provider.models ?? []) { model in
                                HStack {
                                    Text(model.name ?? model.id)
                                    Spacer()
                                    if busyKey == "\(provider.id)/\(model.id)" {
                                        ProgressView().controlSize(.small)
                                    } else {
                                        Toggle("启用", isOn: Binding(
                                            get: { model.enabled ?? false },
                                            set: { v in Task { await toggle(provider, model, v) } }
                                        ))
                                        .toggleStyle(.switch).controlSize(.small)
                                        .help(store.routePurpose(method: "POST", path: "/api/v1/harness/models/toggle") ?? "模型开关")
                                    }
                                }
                                .padding(.horizontal, 12).padding(.vertical, 6)
                                .background(RoundedRectangle(cornerRadius: 6).fill(.quaternary.opacity(0.3)))
                            }
                        }
                        .padding(12)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(RoundedRectangle(cornerRadius: 10).fill(.background).shadow(radius: 1))
                    }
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

    private func load() async {
        error = nil
        do { providers = (try await store.client.get(ModelList.self, "/api/v1/harness/models")).providers ?? [] }
        catch { self.error = error.localizedDescription }
    }

    private func toggle(_ provider: ModelProvider, _ model: ModelEntry, _ enabled: Bool) async {
        busyKey = "\(provider.id)/\(model.id)"
        error = nil
        do {
            _ = try await store.client.post(ModelList.self, "/api/v1/harness/models/toggle",
                                            body: ["provider": provider.id, "model": model.id, "enabled": enabled])
        } catch {
            self.error = "开关失败：\(error.localizedDescription)"
        }
        busyKey = nil
        await load()
    }
}
