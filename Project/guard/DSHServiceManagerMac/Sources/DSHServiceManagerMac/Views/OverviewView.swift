import SwiftUI

struct OverviewView: View {
    @Environment(DaemonStore.self) private var store
    @Local private var operating: String?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                if case .failed(let msg) = store.connection, store.status == nil {
                    ErrorBanner(message: "守护连接失败：\(msg)") { Task { await store.refreshStatus() } }
                }
                if let err = store.lastError {
                    ErrorBanner(message: err)
                }

                headerCard
                servicesSection
                devicesSection
                debugTargetSection
            }
            .padding(16)
        }
        .background(Color(nsColor: .windowBackgroundColor))
        // 与安卓端一致：总览页 2 秒一轮真实刷新，切走即停
        .task(id: "overview-poll") {
            while !Task.isCancelled {
                await store.refreshStatus()
                try? await Task.sleep(nanoseconds: 2_000_000_000)
            }
        }
    }

    private var headerCard: some View {
        HStack(spacing: 20) {
            VStack(alignment: .leading, spacing: 4) {
                Text("DSH Gateway").font(.title3.weight(.semibold))
                Text(store.status.map { "版本 \($0.version ?? "未知") · 端口 \($0.control?.port.map(String.init) ?? "未知") · PID \($0.control?.pid.map(String.init) ?? "未知")" } ?? "正在读取守护状态…")
                    .font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
            VStack(alignment: .trailing, spacing: 4) {
                Toggle(isOn: Binding(
                    get: { store.status?.autoRelaunch ?? false },
                    set: { v in Task { await store.setAutoRelaunch(v) } }
                )) {
                    Text("自动拉起").font(.callout)
                }
                .toggleStyle(.switch)
                .disabled(store.status?.autoRelaunch == nil)
                .help(store.routePurpose(method: "POST", path: "/api/v1/services/auto-relaunch") ?? "保活总开关")
                if let at = store.statusUpdatedAt {
                    Text("更新于 \(at, style: .time)").font(.caption2).foregroundStyle(.tertiary)
                }
            }
        }
        .padding(16)
        .background(RoundedRectangle(cornerRadius: 10).fill(.background).shadow(radius: 1))
    }

    @ViewBuilder private var servicesSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            SectionTitle(title: "服务")
            if store.status == nil {
                LoadingCard()
            } else if let services = store.status?.services, !services.isEmpty {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 320), spacing: 10)], spacing: 10) {
                    ForEach(services) { svc in serviceCard(svc) }
                }
            } else {
                Text("守护未返回服务").foregroundStyle(.secondary)
            }
        }
    }

    private func serviceCard(_ svc: ServiceInfo) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text(svc.name ?? svc.id).font(.body.weight(.medium))
                Spacer()
                HonestDot(value: svc.healthy, trueText: "健康", falseText: "异常")
            }
            HStack(spacing: 12) {
                Text("端口 \(svc.port.map(String.init) ?? "—")")
                Text(svc.pid.map { "PID \($0)" } ?? "PID —")
                Text(svc.lifecycle ?? "")
            }
            .font(.caption).foregroundStyle(.secondary)

            HStack(spacing: 8) {
                controlButton("启动", op: "start", svc: svc, tint: DSHColor.green, disabled: svc.running == true)
                controlButton("停止", op: "stop", svc: svc, tint: DSHColor.red, disabled: svc.running == false)
                controlButton("重启", op: "restart", svc: svc, tint: DSHColor.ice, disabled: svc.running == false)
            }
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 10).fill(.background).shadow(radius: 1))
    }

    private func controlButton(_ title: String, op: String, svc: ServiceInfo, tint: Color, disabled: Bool) -> some View {
        Button {
            operating = svc.id + op
            Task {
                _ = await store.serviceOperation(id: svc.id, operation: op)
                operating = nil
            }
        } label: {
            if operating == svc.id + op {
                ProgressView().controlSize(.small).frame(width: 40)
            } else {
                Text(title)
            }
        }
        .buttonStyle(.bordered)
        .tint(tint)
        .controlSize(.small)
        .disabled(disabled || operating != nil)
    }

    @ViewBuilder private var devicesSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            SectionTitle(title: "设备")
            if store.status == nil {
                LoadingCard()
            } else if let devices = store.status?.devices, !devices.isEmpty {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 280), spacing: 10)], spacing: 10) {
                    ForEach(devices) { deviceCard($0) }
                }
            } else {
                Text("守护未返回设备").foregroundStyle(.secondary)
            }
        }
    }

    private func deviceCard(_ dev: DeviceInfo) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Image(systemName: dev.key == "mac" ? "desktopcomputer" : "ipad")
                    .foregroundStyle(DSHColor.ice)
                Text(dev.name ?? dev.key).font(.body.weight(.medium))
                Spacer()
                if dev.key == "tablet" || dev.key == "phone" {
                    Toggle("繁忙", isOn: Binding(
                        get: { dev.busy ?? false },
                        set: { v in Task { await store.setDeviceBusy(key: dev.key, busy: v) } }
                    ))
                    .toggleStyle(.switch)
                    .controlSize(.small)
                    .help(store.routePurpose(method: "POST", path: "/api/v1/devices/{key}/busy") ?? "繁忙开关")
                }
            }
            Text(dev.statusText ?? "正在读取设备状态…")
                .font(.callout)
                .foregroundStyle(dev.discovered == true ? DSHColor.green : (dev.discovered == false ? Color.secondary : Color.secondary))
            if let hint = dev.hint, !hint.isEmpty {
                Text(hint).font(.caption).foregroundStyle(DSHColor.amber)
            }
            if let m = dev.metrics {
                HStack(spacing: 12) {
                    metric("CPU", m.cpuPercent.map { String(format: "%.0f%%", $0) })
                    metric("内存", m.memoryPercent.map { String(format: "%.0f%%", $0) })
                    metric("电量", m.batteryPercent.map { String(format: "%.0f%%", $0) })
                }
                .font(.caption)
            }
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 10).fill(.background).shadow(radius: 1))
    }

    private func metric(_ label: String, _ value: String?) -> some View {
        HStack(spacing: 3) {
            Text(label).foregroundStyle(.secondary)
            Text(value ?? "未知")
        }
    }

    @ViewBuilder private var debugTargetSection: some View {
        if let t = store.status?.debugTarget {
            HStack(spacing: 8) {
                Image(systemName: t.usable == true ? "checkmark.circle.fill" : "questionmark.circle")
                    .foregroundStyle(t.usable == true ? DSHColor.green : DSHColor.amber)
                Text(t.usable == true ? "调试目标：\(t.name ?? t.key ?? "")（\(t.transport ?? "")）" : "设备侧调试暂不可用")
                    .font(.callout)
                Spacer()
                Text(t.reason ?? "").font(.caption).foregroundStyle(.secondary)
            }
            .padding(12)
            .background(RoundedRectangle(cornerRadius: 10).fill(.quaternary.opacity(0.4)))
        }
    }
}
