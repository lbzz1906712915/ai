import SwiftUI

extension Color {
    init(hex: String) {
        var s = hex
        if s.hasPrefix("#") { s.removeFirst() }
        var v: UInt64 = 0
        Scanner(string: s).scanHexInt64(&v)
        self.init(red: Double((v >> 16) & 0xFF) / 255,
                  green: Double((v >> 8) & 0xFF) / 255,
                  blue: Double(v & 0xFF) / 255)
    }
}

// 语义色沿用守护 APP 契约（冰蓝/绿/红/紫/琥珀），在 macOS 深浅色下都可用
enum DSHColor {
    static let ice = Color(hex: "#83C9F4")
    static let green = Color(hex: "#70DEA7")
    static let red = Color(hex: "#F06A75")
    static let purple = Color(hex: "#C5A0F5")
    static let amber = Color(hex: "#E5BD71")
}

/// 链路徽章：本地/局域网/隧道用不同颜色区分
struct LinkBadge: View {
    let kind: LinkKind
    var body: some View {
        Text(kind.rawValue)
            .font(.caption.weight(.medium))
            .padding(.horizontal, 8).padding(.vertical, 3)
            .background(Capsule().fill(Color(hex: kind.color).opacity(0.18)))
            .foregroundStyle(Color(hex: kind.color))
    }
}

/// 诚实状态点：nil 一律显示"未知"，不猜成绿或红
struct HonestDot: View {
    let value: Bool?
    let trueText: String
    let falseText: String
    var showText = true

    init(value: Bool?, trueText: String = "", falseText: String = "失败", showText: Bool = true) {
        self.value = value
        self.trueText = trueText
        self.falseText = falseText
        self.showText = showText
    }

    var body: some View {
        HStack(spacing: 5) {
            Circle().fill(color).frame(width: 8, height: 8)
            if showText { Text(text).font(.caption).foregroundStyle(.secondary) }
        }
    }

    private var color: Color {
        switch value {
        case .some(true): return DSHColor.green
        case .some(false): return DSHColor.red
        case nil: return .secondary
        }
    }
    private var text: String {
        switch value {
        case .some(true): return trueText
        case .some(false): return falseText
        case nil: return "未知"
        }
    }
}

/// 列表加载态：整块占位，数据回来前不显示"失败"也不显示空
struct LoadingCard: View {
    var text = "正在读取…"
    var body: some View {
        HStack(spacing: 8) {
            ProgressView().controlSize(.small)
            Text(text).foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(16)
        .background(RoundedRectangle(cornerRadius: 8).fill(.quaternary.opacity(0.4)))
    }
}

struct ErrorBanner: View {
    let message: String
    var onRetry: (() -> Void)?
    var body: some View {
        HStack {
            Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(DSHColor.red)
            Text(message).font(.callout)
            Spacer()
            if let onRetry { Button("重试", action: onRetry) }
        }
        .padding(12)
        .background(RoundedRectangle(cornerRadius: 8).fill(DSHColor.red.opacity(0.12)))
    }
}

struct SectionTitle: View {
    let title: String
    var body: some View {
        Text(title).font(.headline)
    }
}

func formatBytes(_ b: Double?) -> String {
    guard let b else { return "未知" }
    let units = ["B", "KB", "MB", "GB", "TB"]
    var v = b; var i = 0
    while v >= 1024, i < units.count - 1 { v /= 1024; i += 1 }
    return i == 0 ? "\(Int(v)) B" : String(format: "%.1f %@", v, units[i])
}

private let _df: DateFormatter = {
    let f = DateFormatter()
    f.dateFormat = "MM-dd HH:mm:ss"
    return f
}()

extension Date {
    init(milliseconds: Double) { self = Date(timeIntervalSince1970: milliseconds / 1000) }
}

func fmtTime(_ ms: Double?) -> String {
    guard let ms else { return "—" }
    return _df.string(from: Date(milliseconds: ms))
}
