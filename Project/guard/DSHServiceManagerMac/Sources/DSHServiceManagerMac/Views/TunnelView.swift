import SwiftUI

struct TunnelView: View {
    @Environment(DaemonStore.self) private var store
    @Local private var overview: TunnelOverview?
    @Local private var error: String?
    @Local private var checkinBusy = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                if let error { ErrorBanner(message: error) { Task { await load() } } }
                if overview == nil && error == nil {
                    LoadingCard(text: "正在读取隧道状态…")
                } else if let o = overview {
                    quotaCard(o)
                    tunnelList(o)
                    trafficCard(o)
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
        do { overview = try await store.client.get(TunnelOverview.self, "/api/v1/tunnel/overview") }
        catch { self.error = error.localizedDescription }
    }

    private func quotaCard(_ o: TunnelOverview) -> some View {
        HStack(spacing: 24) {
            VStack(alignment: .leading, spacing: 4) {
                Text("今日签到").font(.caption).foregroundStyle(.secondary)
                HonestDot(value: o.signedInToday, trueText: "已签到", falseText: "未签到")
            }
            VStack(alignment: .leading, spacing: 4) {
                Text("赠送流量").font(.caption).foregroundStyle(.secondary)
                Text(o.giftTrafficGb.map { String(format: "%.1f GB", $0) } ?? "未知").font(.body)
            }
            Spacer()
            Button {
                Task { await checkin() }
            } label: {
                if checkinBusy { ProgressView().controlSize(.small) } else { Text("手动签到") }
            }
            .buttonStyle(.borderedProminent).controlSize(.small)
            .tint(DSHColor.ice)
            .disabled(checkinBusy)
            .help(store.routePurpose(method: "POST", path: "/api/v1/tunnel/checkin") ?? "88FRP 面板手动签到")
        }
        .padding(14)
        .background(RoundedRectangle(cornerRadius: 10).fill(.background).shadow(radius: 1))
    }

    private func tunnelList(_ o: TunnelOverview) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            SectionTitle(title: "通道")
            if o.configured == false {
                Text("守护未配置隧道").foregroundStyle(.secondary)
            } else if let tunnels = o.tunnels {
                ForEach(tunnels) { t in
                    HStack(spacing: 10) {
                        Circle().fill(statusColor(t.status)).frame(width: 8, height: 8)
                        Text(t.name).font(.body.weight(.medium))
                        Text(t.proto ?? "").font(.caption).foregroundStyle(.secondary)
                        Spacer()
                        Text(":\(t.remotePort.map(String.init) ?? "—") → :\(t.localPort.map(String.init) ?? "—")")
                            .font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                        Text(t.status ?? "状态未知").font(.caption)
                            .foregroundStyle(t.status == "运行中" ? DSHColor.green : Color.secondary)
                    }
                    .padding(.horizontal, 12).padding(.vertical, 8)
                    .background(RoundedRectangle(cornerRadius: 8).fill(.background).shadow(radius: 1))
                }
            } else {
                LoadingCard()
            }
        }
    }

    private func statusColor(_ s: String?) -> Color {
        switch s {
        case "运行中": return DSHColor.green
        case .some: return .secondary
        case nil: return .secondary
        }
    }

    private func trafficCard(_ o: TunnelOverview) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            SectionTitle(title: "流量")
            if let t = o.traffic {
                HStack(spacing: 24) {
                    trafficItem("今天", t.today)
                    trafficItem("7 天", t.sevenDays)
                    trafficItem("30 天", t.thirtyDays)
                }
                if let days = t.days, !days.isEmpty {
                    TrafficBars(days: days)
                }
            } else {
                Text("流量数据未知").foregroundStyle(.secondary)
            }
        }
        .padding(14)
        .background(RoundedRectangle(cornerRadius: 10).fill(.background).shadow(radius: 1))
    }

    private func trafficItem(_ label: String, _ bytes: Double?) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(label).font(.caption).foregroundStyle(.secondary)
            Text(formatBytes(bytes)).font(.body.monospacedDigit())
        }
    }

    private func checkin() async {
        checkinBusy = true; error = nil
        do { _ = try await store.client.postVoid("/api/v1/tunnel/checkin", timeout: 30) }
        catch { self.error = "签到失败：\(error.localizedDescription)" }
        checkinBusy = false
        await load()
    }
}

struct TrafficBars: View {
    let days: [TrafficDay]
    var body: some View {
        let maxBytes = max(days.compactMap(\.bytes).max() ?? 1, 1)
        HStack(alignment: .bottom, spacing: 3) {
            ForEach(days.prefix(14)) { d in
                VStack(spacing: 2) {
                    RoundedRectangle(cornerRadius: 2)
                        .fill(DSHColor.ice.opacity(0.7))
                        .frame(width: 14, height: max(2, 44 * CGFloat((d.bytes ?? 0) / maxBytes)))
                    Text(String(d.date.suffix(5))).font(.system(size: 8)).foregroundStyle(.tertiary)
                }
            }
        }
    }
}
