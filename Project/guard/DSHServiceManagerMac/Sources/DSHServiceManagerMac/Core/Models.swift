import Foundation

// MARK: - 统一响应包（Envelope）：成功时 data 平铺进顶层；错误看 error{code,message} 或 error+message

struct EnvelopeError: Error, LocalizedError {
    let message: String
    var errorDescription: String? { message }
}

private func decodeEnvelope(_ data: Data) throws -> Data {
    guard let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
        throw EnvelopeError(message: "返回数据格式错误")
    }
    if let ok = obj["ok"] as? Bool, !ok {
        var msg = "请求失败"
        if let e = obj["error"] as? String { msg = e }
        if let e = obj["error"] as? [String: Any], let m = e["message"] as? String { msg = m }
        if let m = obj["message"] as? String { msg = m }
        throw EnvelopeError(message: msg)
    }
    return data
}

func decode<T: Decodable>(_ type: T.Type, from data: Data) throws -> T {
    let checked = try decodeEnvelope(data)
    return try JSONDecoder().decode(type, from: checked)
}

// MARK: - /status

struct ServiceInfo: Decodable, Identifiable {
    let id: String
    var name: String?
    var port: Int?
    var pid: Int?
    var process: String?
    var healthy: Bool?
    var running: Bool?
    var discovered: Bool?
    var category: String?
    var lifecycle: String?
}

struct DeviceMetrics: Decodable {
    var cpuPercent: Double?
    var memoryPercent: Double?
    var batteryPercent: Double?
    var temperatureC: Double?
}

struct DeviceInfo: Decodable, Identifiable {
    let key: String
    var id: String { key }
    var name: String?
    var deviceId: String?
    var serial: String?
    var discovered: Bool?
    var connection: String?
    var statusText: String?
    var hint: String?
    var busy: Bool?
    var debuggable: Bool?
    var isSelf: Bool?
    var metrics: DeviceMetrics?

    enum CodingKeys: String, CodingKey {
        case key, name, deviceId, serial, discovered, connection, statusText, hint, busy, debuggable, metrics
        case isSelf = "self"
    }
}

struct DebugTarget: Decodable {
    var usable: Bool?
    var key: String?
    var name: String?
    var serial: String?
    var transport: String?
    var reason: String?
}

struct ControlInfo: Decodable {
    var host: String?
    var port: Int?
    var pid: Int?
}

struct StatusSnapshot: Decodable {
    var version: String?
    var control: ControlInfo?
    var autoRelaunch: Bool?
    var services: [ServiceInfo]?
    var devices: [DeviceInfo]?
    var debugTarget: DebugTarget?

    private enum CodingKeys: String, CodingKey {
        case version, control, autoRelaunch, devices, debugTarget
        case servicesDict = "services"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        version = try c.decodeIfPresent(String.self, forKey: .version)
        control = try c.decodeIfPresent(ControlInfo.self, forKey: .control)
        autoRelaunch = try c.decodeIfPresent(Bool.self, forKey: .autoRelaunch)
        devices = try c.decodeIfPresent([DeviceInfo].self, forKey: .devices)
        debugTarget = try c.decodeIfPresent(DebugTarget.self, forKey: .debugTarget)
        // services 是 {id: {...}} 字典，转成数组并保证 id 字段
        if let dict = try c.decodeIfPresent([String: ServiceInfoRaw].self, forKey: .servicesDict) {
            services = dict.map { (k, v) in
                var info = v
                if info.id == nil { info.id = k }
                if info.name == nil { info.name = k }
                return ServiceInfo(id: info.id ?? k, name: info.name, port: info.port, pid: info.pid,
                                  process: info.process, healthy: info.healthy, running: info.running,
                                  discovered: info.discovered, category: info.category, lifecycle: info.lifecycle)
            }.sorted { $0.id < $1.id }
        }
    }
}

private struct ServiceInfoRaw: Decodable {
    var id: String?
    var name: String?
    var port: Int?
    var pid: Int?
    var process: String?
    var healthy: Bool?
    var running: Bool?
    var discovered: Bool?
    var category: String?
    var lifecycle: String?
}

// MARK: - /help（动态词典）

struct HelpRoute: Decodable, Identifiable {
    var method: String
    var path: String
    var purpose: String?
    var params: [String: String]?
    var id: String { method + " " + path }
}

struct HelpDoc: Decodable {
    var name: String?
    var version: String?
    var routes: [HelpRoute]?
    var conventions: [String: String]?
}

// MARK: - 定时任务

struct ScheduleTask: Decodable, Identifiable {
    let id: String
    var name: String?
    var tag: String?
    var purpose: String?
    var enabled: Bool?
    var time: String?
    var defaultTime: String?
    var scheduleLabel: String?
    var nextRunAt: Double?
    var lastRunAt: Double?
    var lastOk: Bool?
    var lastResult: String?
    var lastTrigger: String?
    var timeEditable: Bool?
}

struct ScheduleList: Decodable {
    var tasks: [ScheduleTask]?
}

struct ScheduleRun: Decodable, Identifiable {
    var at: Double?
    var trigger: String?
    var ok: Bool?
    var seconds: Double?
    var summary: String?
    var id: Double { at ?? 0 }
}

struct ScheduleDetail: Decodable {
    var task: ScheduleTask?
    var runs: [ScheduleRun]?
}

// MARK: - 隧道与额度

struct TunnelInfo: Decodable, Identifiable {
    var name: String
    var proto: String?
    var remotePort: Int?
    var localPort: Int?
    var active: Bool?
    var status: String?
    var id: String { name }

    enum CodingKeys: String, CodingKey {
        case name, remotePort, localPort, active, status
        case proto = "protocol"
    }
}

struct TrafficDay: Decodable, Identifiable {
    var date: String
    var bytes: Double?
    var id: String { date }
}

struct Traffic: Decodable {
    var today: Double?
    var sevenDays: Double?
    var thirtyDays: Double?
    var days: [TrafficDay]?
}

struct TunnelOverview: Decodable {
    var configured: Bool?
    var signedInToday: Bool?
    var giftTrafficGb: Double?
    var tunnels: [TunnelInfo]?
    var traffic: Traffic?
}

struct QuotaInfo: Decodable {
    var configured: Bool?
    var signedInToday: Bool?
    var giftTrafficGb: Double?
    var subscription: [String: JSONValue]?
}

// MARK: - 低吸自选

struct LowxiStock: Decodable, Identifiable {
    var symbol: String
    var addedAt: String?
    var id: String { symbol }
}

struct LowxiList: Decodable {
    var stocks: [LowxiStock]?
}

// MARK: - 模型清单

struct ModelEntry: Decodable, Identifiable {
    var id: String
    var name: String?
    var enabled: Bool?
}

struct ModelProvider: Decodable, Identifiable {
    var id: String
    var name: String?
    var configured: Bool?
    var models: [ModelEntry]?
}

struct ModelList: Decodable {
    var providers: [ModelProvider]?
}

// MARK: - Mac 进程

struct MacProcess: Decodable, Identifiable {
    var pid: Int
    var id: Int { pid }
    var name: String?
    var command: String?
    var cpuPercent: Double?
    var memoryPercent: Double?
    var usagePercent: Double?
    var status: String?
    var closable: Bool?
}

struct MacProcessList: Decodable {
    var processes: [MacProcess]?
    var apps: [JSONValue]?
}

// MARK: - 日志

struct LogDetail: Decodable, Identifiable {
    var m: String?
    var path: String?
    var status: Int?
    var t: String?
    var n: Int?
    var via: String?
    var id: Int { n ?? 0 }
}

struct LogLine: Identifiable {
    let text: String
    let detail: LogDetail?
    let id: Int
}

struct LogsPage: Decodable {
    var port: Int?
    var lines: [String]?
    var details: [LogDetail]?
    var total: Int?
    var hasEarlier: Bool?
    var nextBefore: Int?
}

// MARK: - 静默播放

struct LoopStatus: Decodable {
    var active: Bool?
    var engineAlive: Bool?
    var state: String?
    var kind: String?
    var name: String?
    var songName: String?
    var count: Double?
    var target: Double?
    var gap: Double?
    var progressSec: Double?
    var progressDurationSec: Double?
}

// MARK: - 宽松 JSON 值（用于结构不固定的字段）

enum JSONValue: Decodable {
    case string(String), number(Double), bool(Bool), null, object([String: JSONValue]), array([JSONValue])

    init(from decoder: Decoder) throws {
        let c = try decoder.singleValueContainer()
        if c.decodeNil() { self = .null }
        else if let b = try? c.decode(Bool.self) { self = .bool(b) }
        else if let n = try? c.decode(Double.self) { self = .number(n) }
        else if let s = try? c.decode(String.self) { self = .string(s) }
        else if let o = try? c.decode([String: JSONValue].self) { self = .object(o) }
        else if let a = try? c.decode([JSONValue].self) { self = .array(a) }
        else { throw DecodingError.dataCorruptedError(in: c, debugDescription: "unknown JSON") }
    }
}
