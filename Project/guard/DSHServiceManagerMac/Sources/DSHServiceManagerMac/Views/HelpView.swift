import SwiftUI

struct HelpView: View {
    @Environment(DaemonStore.self) private var store

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                if let help = store.help {
                    HStack(spacing: 16) {
                        Text(help.name ?? "DSH Gateway").font(.headline)
                        Text(help.version ?? "").font(.caption).foregroundStyle(.secondary)
                        Spacer()
                    }
                    if let conv = help.conventions, !conv.isEmpty {
                        VStack(alignment: .leading, spacing: 6) {
                            ForEach(conv.keys.sorted(), id: \.self) { k in
                                HStack(alignment: .top, spacing: 8) {
                                    Text(k).font(.caption.weight(.medium)).foregroundStyle(DSHColor.amber)
                                        .frame(width: 60, alignment: .trailing)
                                    Text(conv[k] ?? "").font(.caption).foregroundStyle(.secondary)
                                        .fixedSize(horizontal: false, vertical: true)
                                }
                            }
                        }
                        .padding(12)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(RoundedRectangle(cornerRadius: 10).fill(.background).shadow(radius: 1))
                    }
                    ForEach(help.routes ?? []) { route in
                        VStack(alignment: .leading, spacing: 4) {
                            HStack(spacing: 8) {
                                Text(route.method)
                                    .font(.caption2.monospaced().weight(.semibold))
                                    .foregroundStyle(methodColor(route.method))
                                    .frame(width: 56, alignment: .leading)
                                Text(route.path).font(.callout.monospaced())
                                Spacer()
                            }
                            if let purpose = route.purpose {
                                Text(purpose).font(.caption).foregroundStyle(.secondary)
                            }
                            if let params = route.params, !params.isEmpty {
                                ForEach(params.keys.sorted(), id: \.self) { k in
                                    Text("\(k)：\(params[k] ?? "")").font(.caption2).foregroundStyle(.tertiary)
                                }
                            }
                        }
                        .padding(.horizontal, 12).padding(.vertical, 8)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(RoundedRectangle(cornerRadius: 8).fill(.background).shadow(radius: 1))
                    }
                } else {
                    LoadingCard(text: "正在读取接口自述…")
                        .task { await store.loadHelpIfNeeded(); await store.refreshStatus() }
                }
            }
            .padding(16)
        }
        .background(Color(nsColor: .windowBackgroundColor))
    }

    private func methodColor(_ m: String) -> Color {
        switch m {
        case "POST": return DSHColor.amber
        case "DELETE": return DSHColor.red
        default: return DSHColor.ice
        }
    }
}
