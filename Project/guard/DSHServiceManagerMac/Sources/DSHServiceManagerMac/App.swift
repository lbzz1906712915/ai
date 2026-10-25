import SwiftUI

@main
struct DSHServiceManagerMacApp: App {
    @Local private var store = DaemonStore.shared

    var body: some Scene {
        WindowGroup("守护") {
            RootView()
                .environment(store)
                .task {
                    await store.loadHelpIfNeeded()
                    await store.refreshStatus()
                }
        }
        .defaultSize(width: 1080, height: 720)
        .commands {
            CommandGroup(replacing: .appInfo) {
                Button("关于守护 Mac") {
                    store.lastError = "守护 \(store.status?.version ?? "版本未知") · \(store.baseURL)"
                }
            }
        }

        Settings {
            SettingsView().environment(store)
        }
    }
}

struct SettingsView: View {
    @Environment(DaemonStore.self) private var store
    @Local private var url: String = DaemonStore.shared.baseURL
    @Local private var saved: String?

    var body: some View {
        Form {
            TextField("守护地址", text: $url, prompt: Text("http://127.0.0.1:8888"))
                .textFieldStyle(.roundedBorder)
            HStack {
                Button("保存") {
                    store.setBaseURL(url)
                    saved = "已保存，正在按新地址连接"
                }
                if let saved { Text(saved).foregroundStyle(.secondary).font(.callout) }
            }
            Text("本机回环免校验；局域网与隧道地址需在守护允许清单内。")
                .font(.caption).foregroundStyle(.secondary)
        }
        .padding(20)
        .frame(width: 420)
    }
}
