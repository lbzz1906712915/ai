import SwiftUI

struct LowxiView: View {
    @Environment(DaemonStore.self) private var store
    @Local private var stocks: [LowxiStock]?
    @Local private var error: String?
    @Local private var input = ""

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 8) {
                TextField("6 位股票代码", text: $input)
                    .textFieldStyle(.roundedBorder)
                    .frame(width: 140)
                    .onSubmit { Task { await add() } }
                Button("加自选") { Task { await add() } }
                    .buttonStyle(.borderedProminent).controlSize(.small).tint(DSHColor.ice)
                    .disabled(input.trimmingCharacters(in: .whitespaces).count != 6)
                Spacer()
            }
            .padding(12)

            ScrollView {
                VStack(alignment: .leading, spacing: 8) {
                    if let error { ErrorBanner(message: error) { Task { await load() } } }
                    if stocks == nil && error == nil {
                        LoadingCard(text: "正在读取自选列表…")
                    } else if let stocks {
                        if stocks.isEmpty { Text("自选为空，先加一只").foregroundStyle(.secondary) }
                        ForEach(stocks) { s in
                            HStack {
                                Text(s.symbol).font(.body.monospaced().weight(.medium))
                                Text(s.addedAt ?? "").font(.caption).foregroundStyle(.secondary)
                                Spacer()
                                Button(role: .destructive) {
                                    Task { await remove(s.symbol) }
                                } label: { Image(systemName: "trash") }
                                .buttonStyle(.borderless).controlSize(.small)
                            }
                            .padding(.horizontal, 12).padding(.vertical, 8)
                            .background(RoundedRectangle(cornerRadius: 8).fill(.background).shadow(radius: 1))
                        }
                    }
                }
                .padding(.horizontal, 16)
            }
        }
        .background(Color(nsColor: .windowBackgroundColor))
        .task { await load() }
        .toolbar {
            ToolbarItem { Button { Task { await load() } } label: { Label("刷新", systemImage: "arrow.clockwise") } }
        }
    }

    private func load() async {
        error = nil
        do { stocks = (try await store.client.get(LowxiList.self, "/api/v1/lowxi/stocks")).stocks ?? [] }
        catch { self.error = error.localizedDescription }
    }

    private func add() async {
        let symbol = input.trimmingCharacters(in: .whitespaces)
        guard symbol.count == 6, symbol.allSatisfy(\.isNumber) else { error = "需要 6 位数字代码"; return }
        do {
            stocks = (try await store.client.post(LowxiList.self, "/api/v1/lowxi/stocks", body: ["symbol": symbol])).stocks ?? stocks
            input = ""
            error = nil
        } catch { self.error = "加自选失败：\(error.localizedDescription)" }
    }

    private func remove(_ symbol: String) async {
        do {
            stocks = (try await decode(LowxiList.self, from: try await store.client.fetch("/api/v1/lowxi/stocks/\(symbol)", method: "DELETE"))).stocks ?? []
            error = nil
        } catch { self.error = "删除失败：\(error.localizedDescription)" }
    }
}
