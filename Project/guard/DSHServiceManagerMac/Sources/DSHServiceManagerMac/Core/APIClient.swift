import Foundation

final class APIClient {
    var baseURL: String

    init(baseURL: String) {
        self.baseURL = baseURL
    }

    private func makeRequest(_ path: String, method: String, body: [String: Any]?, timeout: TimeInterval = 20) -> URLRequest {
        let url = URL(string: baseURL + path)!
        var req = URLRequest(url: url)
        req.httpMethod = method
        req.timeoutInterval = timeout
        if let body = body {
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = try? JSONSerialization.data(withJSONObject: body)
        }
        return req
    }

    func fetch(_ path: String, method: String = "GET", body: [String: Any]? = nil, timeout: TimeInterval = 20) async throws -> Data {
        let (data, resp) = try await URLSession.shared.data(for: makeRequest(path, method: method, body: body, timeout: timeout))
        if let http = resp as? HTTPURLResponse, http.statusCode >= 400 {
            // 尽量把包体里的错误原因带出来
            if let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
                var msg = "HTTP \(http.statusCode)"
                if let e = obj["error"] as? String { msg = e }
                if let e = obj["error"] as? [String: Any], let m = e["message"] as? String { msg = m }
                if let m = obj["message"] as? String { msg = m }
                throw EnvelopeError(message: msg)
            }
            throw EnvelopeError(message: "HTTP \(http.statusCode)")
        }
        return data
    }

    func get<T: Decodable>(_ type: T.Type, _ path: String) async throws -> T {
        try decode(type, from: try await fetch(path))
    }

    @discardableResult
    func post<T: Decodable>(_ type: T.Type, _ path: String, body: [String: Any]? = nil, timeout: TimeInterval = 20) async throws -> T {
        try decode(type, from: try await fetch(path, method: "POST", body: body, timeout: timeout))
    }

    func postVoid(_ path: String, body: [String: Any]? = nil, timeout: TimeInterval = 20) async throws {
        _ = try await fetch(path, method: "POST", body: body, timeout: timeout)
    }

    func deleteVoid(_ path: String) async throws {
        _ = try await fetch(path, method: "DELETE")
    }

    /// SSE 日志流：逐行产出原始行文本（含 "data: {...}" 与 ": ping" 心跳）
    func streamLines(_ path: String) -> AsyncThrowingStream<String, Error> {
        let req = makeRequest(path, method: "GET", body: nil, timeout: 0)
        return AsyncThrowingStream { continuation in
            let task = Task {
                do {
                    let (bytes, _) = try await URLSession.shared.bytes(for: req)
                    for try await line in bytes.lines {
                        continuation.yield(line)
                    }
                    continuation.finish()
                } catch {
                    continuation.finish(throwing: error)
                }
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }
}
