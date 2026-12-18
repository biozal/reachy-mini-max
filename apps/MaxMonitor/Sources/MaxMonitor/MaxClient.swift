import AppKit
import Foundation
import Observation

/// Talks to Max's diagnostics server on this Mac (127.0.0.1) with the token Max writes to
/// ~/.max_diag_token, and keeps the latest of everything for the views.
@MainActor
@Observable
final class MaxStore {
    var connected = false
    var lastError: String?
    var status: MaxStatus?
    var frame: NSImage?
    var cameraNote = "Waiting for Max…"
    var log: [LogLine] = []
    var facts: [Fact] = []
    var exchanges: [Exchange] = []
    var liveVisible = true
    var enhanced = true

    private let base = URL(string: "http://127.0.0.1:8765")!
    private var lastSeq = 0
    private var tasks: [Task<Void, Never>] = []
    private let decoder: JSONDecoder = {
        let d = JSONDecoder()
        d.keyDecodingStrategy = .convertFromSnakeCase
        return d
    }()
    private let session: URLSession = {
        let c = URLSessionConfiguration.ephemeral
        c.timeoutIntervalForRequest = 4
        return URLSession(configuration: c)
    }()

    private var token: String? {
        let url = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".max_diag_token")
        return (try? String(contentsOf: url, encoding: .utf8))?.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    func start() {
        guard tasks.isEmpty else { return }
        tasks.append(Task { await loop(every: 1.0) { await self.refreshStatus() } })
        tasks.append(Task { await loop(every: 0.15) { await self.refreshFrame() } })
        tasks.append(Task { await loop(every: 0.5) { await self.refreshLog() } })
    }

    private func loop(every seconds: Double, _ body: @escaping () async -> Void) async {
        while !Task.isCancelled {
            await body()
            try? await Task.sleep(for: .seconds(seconds))
        }
    }

    // MARK: requests

    private func request(_ path: String, method: String = "GET") async throws -> (Data, Int) {
        guard let token else { throw MonitorError.noToken }
        var req = URLRequest(url: URL(string: path, relativeTo: base)!)
        req.httpMethod = method
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        let (data, resp) = try await session.data(for: req)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        if code == 401 { throw MonitorError.badToken }
        return (data, code)
    }

    private func get<T: Decodable>(_ path: String, as type: T.Type) async throws -> T {
        let (data, _) = try await request(path)
        return try decoder.decode(T.self, from: data)
    }

    func refreshStatus() async {
        do {
            let s = try await get("/status", as: MaxStatus.self)
            if let seq = s.logSeq, seq < lastSeq {      // Max restarted: his log starts over
                lastSeq = 0
                log.removeAll()
            }
            status = s
            connected = true
            lastError = nil
        } catch {
            connected = false
            lastError = (error as? MonitorError)?.message ?? "Max isn't running (or his diagnostics are off)."
        }
    }

    func refreshFrame() async {
        guard liveVisible, connected else { return }
        do {
            let (data, code) = try await request(enhanced ? "/frame.jpg?enhanced=1" : "/frame.jpg")
            if code == 200, let img = NSImage(data: data) {
                frame = img
                cameraNote = ""
            } else {
                frame = nil
                switch status?.camera {
                case "off": cameraNote = "Camera off: Max is napping"
                case "resting": cameraNote = "Camera resting (nobody around)"
                case "none": cameraNote = "Max has no camera"
                default: cameraNote = "No picture yet"
                }
            }
        } catch {
            frame = nil
            cameraNote = "No connection"
        }
    }

    func refreshLog() async {
        guard connected else { return }
        if let new = try? await get("/log?since=\(lastSeq)", as: [LogLine].self), !new.isEmpty {
            if let first = new.first, first.seq <= lastSeq { log.removeAll() }   // Max restarted
            log.append(contentsOf: new)
            if log.count > 5000 { log.removeFirst(log.count - 5000) }
            lastSeq = new.last!.seq
        }
    }

    func loadFacts(query: String) async {
        let q = query.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? ""
        facts = (try? await get("/memory/facts?limit=500&q=\(q)", as: [Fact].self)) ?? []
    }

    func loadExchanges(days: Int) async {
        exchanges = (try? await get("/memory/conversations?days=\(days)", as: [Exchange].self)) ?? []
    }

    func nap(minutes: Double) async {
        _ = try? await request("/nap?minutes=\(minutes)", method: "POST")
        await refreshStatus()
    }

    func wake() async {
        _ = try? await request("/wake", method: "POST")
        await refreshStatus()
    }
}

enum MonitorError: Error {
    case noToken, badToken
    var message: String {
        switch self {
        case .noToken: return "No ~/.max_diag_token yet: start Max once (it creates it)."
        case .badToken: return "Max rejected the token in ~/.max_diag_token."
        }
    }
}
