import SwiftUI

enum Page: String, CaseIterable, Identifiable {
    case overview = "总览"
    case schedule = "定时任务"
    case tunnel = "隧道与额度"
    case logs = "日志"
    case processes = "Mac 进程"
    case lowxi = "低吸自选"
    case models = "模型"
    case loop = "静默播放"
    case help = "接口清单"

    var id: String { rawValue }

    var icon: String {
        switch self {
        case .overview: return "square.grid.2x2"
        case .schedule: return "clock"
        case .tunnel: return "network"
        case .logs: return "doc.text.magnifyingglass"
        case .processes: return "cpu"
        case .lowxi: return "chart.line.uptrend.xyaxis"
        case .models: return "brain"
        case .loop: return "music.note"
        case .help: return "list.bullet.rectangle"
        }
    }
}

struct RootView: View {
    @Environment(DaemonStore.self) private var store
    @Local private var page: Page = .overview

    var body: some View {
        NavigationSplitView {
            List(Page.allCases, selection: $page) {
                Label($0.rawValue, systemImage: $0.icon).tag($0)
            }
            .navigationSplitViewColumnWidth(min: 160, ideal: 180)
        } detail: {
            detail
                .navigationTitle(page.rawValue)
                .toolbar {
                    ToolbarItem {
                        HStack(spacing: 8) {
                            LinkBadge(kind: store.link)
                            connectionBadge
                        }
                    }
                    ToolbarItem {
                        Button {
                            Task { await store.refreshStatus() }
                        } label: { Label("刷新", systemImage: "arrow.clockwise") }
                    }
                }
        }
    }

    @ViewBuilder private var detail: some View {
        switch page {
        case .overview: OverviewView()
        case .schedule: ScheduleView()
        case .tunnel: TunnelView()
        case .logs: LogsView()
        case .processes: ProcessesView()
        case .lowxi: LowxiView()
        case .models: ModelsView()
        case .loop: LoopView()
        case .help: HelpView()
        }
    }

    @ViewBuilder private var connectionBadge: some View {
        switch store.connection {
        case .unknown, .connecting:
            HStack(spacing: 4) { ProgressView().controlSize(.small); Text("连接中").font(.caption).foregroundStyle(.secondary) }
        case .online:
            HonestDot(value: true, trueText: "在线 \(store.status?.version ?? "")", showText: true)
        case .failed(let msg):
            HonestDot(value: false, trueText: "", falseText: "连不上：\(msg.prefix(30))")
        }
    }
}
