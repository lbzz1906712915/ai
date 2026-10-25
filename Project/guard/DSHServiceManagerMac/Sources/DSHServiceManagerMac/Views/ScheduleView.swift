import SwiftUI

struct ScheduleView: View {
    @Environment(DaemonStore.self) private var store
    @Local private var tasks: [ScheduleTask]?
    @Local private var error: String?
    @Local private var runningTaskId: String?
    @Local private var timeEdits: [String: String] = [:]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                if let error { ErrorBanner(message: error) { Task { await load() } } }
                if tasks == nil && error == nil {
                    LoadingCard(text: "正在读取定时任务…")
                } else if let tasks {
                    ForEach(tasks) { taskRow($0) }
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
        do {
            let list = try await store.client.get(ScheduleList.self, "/api/v1/schedule/tasks")
            tasks = list.tasks ?? []
        } catch {
            self.error = error.localizedDescription
        }
    }

    private func taskRow(_ task: ScheduleTask) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                if let tag = task.tag {
                    Text(tag).font(.caption2).padding(.horizontal, 6).padding(.vertical, 2)
                        .background(Capsule().fill(DSHColor.purple.opacity(0.18)))
                        .foregroundStyle(DSHColor.purple)
                }
                Text(task.name ?? task.id).font(.body.weight(.medium))
                Spacer()
                Toggle("启用", isOn: Binding(
                    get: { task.enabled ?? false },
                    set: { v in Task { await setEnabled(task, v) } }
                ))
                .toggleStyle(.switch).controlSize(.small)
            }
            if let purpose = task.purpose {
                Text(purpose).font(.caption).foregroundStyle(.secondary).lineLimit(2)
            }
            HStack(spacing: 14) {
                Label(task.scheduleLabel ?? "排班未知", systemImage: "calendar")
                Text("下次：\(fmtTime(task.nextRunAt))")
                HStack(spacing: 4) {
                    HonestDot(value: task.lastOk, trueText: "上次成功", falseText: "上次失败", showText: false)
                    Text("上次：\(fmtTime(task.lastRunAt))")
                }
            }
            .font(.caption).foregroundStyle(.secondary)
            if let result = task.lastResult, !result.isEmpty {
                Text(result).font(.caption).foregroundStyle(.tertiary).lineLimit(1)
            }

            HStack(spacing: 8) {
                if task.timeEditable == true {
                    TextField("HH:MM", text: Binding(
                        get: { timeEdits[task.id] ?? task.time ?? "" },
                        set: { timeEdits[task.id] = $0 }
                    ))
                    .textFieldStyle(.roundedBorder)
                    .frame(width: 70)
                    Button("改时刻") { Task { await setTime(task) } }
                        .buttonStyle(.bordered).controlSize(.small)
                }
                Button {
                    Task { await runNow(task) }
                } label: {
                    if runningTaskId == task.id {
                        HStack(spacing: 4) { ProgressView().controlSize(.small); Text("执行中…") }
                    } else {
                        Label("立即运行", systemImage: "play.fill")
                    }
                }
                .buttonStyle(.bordered).controlSize(.small)
                .tint(DSHColor.green)
                .disabled(runningTaskId != nil)
                .help(store.routePurpose(method: "POST", path: "/api/v1/schedule/tasks/{id}/run") ?? "手动跑一次")
            }
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 10).fill(.background).shadow(radius: 1))
    }

    private func setEnabled(_ task: ScheduleTask, _ enabled: Bool) async {
        do {
            try await store.client.postVoid("/api/v1/schedule/tasks/\(task.id)/enabled", body: ["enabled": enabled])
            await load()
        } catch { self.error = error.localizedDescription }
    }

    private func setTime(_ task: ScheduleTask) async {
        let t = (timeEdits[task.id] ?? task.time ?? "").trimmingCharacters(in: .whitespaces)
        guard t.range(of: "^([01]?[0-9]|2[0-3]):[0-5][0-9]$", options: .regularExpression) != nil else {
            error = "时刻格式需要 24 小时制 HH:MM"; return
        }
        do {
            try await store.client.postVoid("/api/v1/schedule/tasks/\(task.id)/time", body: ["time": t])
            await load()
        } catch { self.error = error.localizedDescription }
    }

    private func runNow(_ task: ScheduleTask) async {
        runningTaskId = task.id
        error = nil
        do {
            // 手动运行同步等跑完，情绪面抓取可能 30-60 秒，读超时给足
            _ = try await store.client.postVoid("/api/v1/schedule/tasks/\(task.id)/run", timeout: 120)
        } catch {
            self.error = "「\(task.name ?? task.id)」执行失败：\(error.localizedDescription)"
        }
        runningTaskId = nil
        await load()
    }
}


