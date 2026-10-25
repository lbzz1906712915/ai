import SwiftUI
import Combine

/// 命令行工具链缺少 SwiftUIMacros 插件（@State 宏不可用），
/// 用 @StateObject + ObservableObject 盒子实现等价的视图本地状态。
final class Box<T>: ObservableObject {
    @Published var value: T
    init(_ v: T) { value = v }
}

@propertyWrapper
struct Local<T>: DynamicProperty {
    @StateObject private var box: Box<T>

    init(wrappedValue: T) {
        _box = StateObject(wrappedValue: Box(wrappedValue))
    }

    var wrappedValue: T {
        get { box.value }
        nonmutating set { box.value = newValue }
    }

    var projectedValue: Binding<T> {
        Binding(get: { box.value }, set: { box.value = $0 })
    }
}
