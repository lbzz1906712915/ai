import Foundation
import Observation

enum LinkKind: String {
    case local = "本地"
    case lan = "局域网"
    case tunnel = "隧道"

    /// 链路颜色沿用守护 APP 契约：本地冰蓝、局域网绿、隧道紫
    var color: String {
        switch self {
        case .local: return "#83C9F4"
        case .lan: return "#70DEA7"
        case .tunnel: return "#C5A0F5"
        }
    }
}

enum ConnectionState {
    case unknown
    case connecting
    case online
    case failed(String)
}

@Observable
@MainActor
final class DaemonStore {
    static let shared = DaemonStore()

    let client: APIClient
    var baseURL: String
    var link: LinkKind = .local
    var connection: ConnectionState = .unknown
    var status: StatusSnapshot?
    var help: HelpDoc?
    var lastError: String?
    var statusUpdatedAt: Date?

    init() {
        let saved = UserDefaults.standard.string(forKey: "dsh.baseURL") ?? "http://127.0.0.1:8888"
        baseURL = saved
        client = APIClient(baseURL: saved)
        applyLinkKind(saved)
    }

    func setBaseURL(_ url: String) {
        baseURL = url
        client.baseURL = url
        applyLinkKind(url)
        UserDefaults.standard.set(url, forKey: "dsh.baseURL")
        status = nil
        connection = .unknown
    }

    private func applyLinkKind(_ url: String) {
        guard let host = URL(string: url)?.host else { link = .tunnel; return }
        if host == "127.0.0.1" || host == "localhost" || host == "::1" { link = .local }
        else if host.hasPrefix("192.168.") || host.hasPrefix("10.") || host.hasPrefix("172.") { link = .lan }
        else { link = .tunnel }
    }

    // MARK: - 读取

    func refreshStatus() async {
        if case .unknown = connection { connection = .connecting }
        do {
            let snap = try await client.get(StatusSnapshot.self, "/status")
            status = snap
            connection = .online
            statusUpdatedAt = Date()
            lastError = nil
        } catch {
            connection = .failed(error.localizedDescription)
        }
    }

    func loadHelpIfNeeded() async {
        guard help == nil else { return }
        help = try? await client.get(HelpDoc.self, "/help")
    }

    /// 接口用途的动态词典：优先取守护自述，取不到就返回 nil（界面不猜文案）
    func routePurpose(method: String, path: String) -> String? {
        help?.routes?.first { $0.method == method && $0.path == path }?.purpose
    }

    // MARK: - 写操作

    func serviceOperation(id: String, operation: String) async -> Bool {
        await runAction { try await self.client.postVoid("/api/v1/services/\(id)/\(operation)") }
    }

    func setAutoRelaunch(_ enabled: Bool) async -> Bool {
        await runAction { try await self.client.postVoid("/api/v1/services/auto-relaunch", body: ["enabled": enabled]) }
    }

    func setDeviceBusy(key: String, busy: Bool) async -> Bool {
        await runAction { try await self.client.postVoid("/api/v1/devices/\(key)/busy", body: ["busy": busy]) }
    }

    private func runAction(_ action: () async throws -> Void) async -> Bool {
        do {
            try await action()
            lastError = nil
            await refreshStatus()
            return true
        } catch {
            lastError = error.localizedDescription
            return false
        }
    }
}
