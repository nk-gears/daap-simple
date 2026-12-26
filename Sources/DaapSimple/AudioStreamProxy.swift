import Foundation
import Network

/// Tiny loopback HTTP proxy that forwards `/item/<id>.<ext>` requests to OwnTone's
/// `/databases/1/items/<id>.<ext>` while rewriting OwnTone's `application/x-dmap-tagged`
/// Content-Type header to the actual audio MIME type so `AVPlayer` plays and seeks reliably.
final class AudioStreamProxy: NSObject, URLSessionDataDelegate, @unchecked Sendable {
    private var listener: NWListener?
    private let queue = DispatchQueue(label: "com.daapsimple.streamproxy", qos: .userInitiated)
    private let lock = NSLock()
    private var serverConfig: ServerConfig
    private(set) var port: UInt16 = 0
    private var session: URLSession!
    private var handlers: [Int: ProxyRequestHandler] = [:]

    init(config: ServerConfig) {
        self.serverConfig = config
        super.init()

        let sessionCfg = URLSessionConfiguration.ephemeral
        sessionCfg.urlCache = nil
        sessionCfg.requestCachePolicy = .reloadIgnoringLocalCacheData
        sessionCfg.httpMaximumConnectionsPerHost = 2
        self.session = URLSession(configuration: sessionCfg, delegate: self, delegateQueue: nil)

        start()
    }

    deinit {
        listener?.cancel()
        session?.invalidateAndCancel()
    }

    func updateConfig(_ config: ServerConfig) {
        lock.lock()
        serverConfig = config
        lock.unlock()
    }

    private func currentConfig() -> ServerConfig {
        lock.lock()
        defer { lock.unlock() }
        return serverConfig
    }

    func start() {
        guard listener == nil else { return }
        do {
            let params = NWParameters.tcp
            params.requiredLocalEndpoint = NWEndpoint.hostPort(host: "127.0.0.1", port: .any)
            let listener = try NWListener(using: params)
            listener.stateUpdateHandler = { [weak self] state in
                if case .ready = state, let port = listener.port?.rawValue {
                    self?.lock.lock()
                    self?.port = port
                    self?.lock.unlock()
                }
            }
            listener.newConnectionHandler = { [weak self] conn in
                self?.handle(conn)
            }
            listener.start(queue: queue)
            self.listener = listener
        } catch {
            print("[AudioStreamProxy] Failed to start listener: \(error)")
        }
    }

    func playableURL(for track: Track) -> URL? {
        if track.isRemoteURLStream, let p = track.path, let direct = URL(string: p) {
            return direct
        }
        lock.lock()
        let activePort = port
        lock.unlock()
        if activePort > 0 {
            return URL(string: "http://127.0.0.1:\(activePort)/item/\(track.id).\(track.fileExtension)")
        }
        return currentConfig().daapStreamURL(for: track)
    }

    private func handle(_ conn: NWConnection) {
        conn.start(queue: queue)
        receiveRequest(on: conn, buffer: Data())
    }

    private func receiveRequest(on conn: NWConnection, buffer: Data) {
        conn.receive(minimumIncompleteLength: 1, maximumLength: 16384) { [weak self] data, _, isComplete, error in
            guard let self else {
                conn.cancel()
                return
            }
            if error != nil {
                conn.cancel()
                return
            }
            var acc = buffer
            if let data { acc.append(data) }
            if let headerEnd = acc.range(of: Data("\r\n\r\n".utf8)) {
                let headerData = acc[..<headerEnd.lowerBound]
                let headerStr = String(data: headerData, encoding: .utf8) ?? ""
                self.dispatchProxyRequest(header: headerStr, clientConn: conn)
            } else if isComplete || acc.count > 65536 {
                conn.cancel()
            } else {
                self.receiveRequest(on: conn, buffer: acc)
            }
        }
    }

    private func dispatchProxyRequest(header: String, clientConn: NWConnection) {
        let lines = header.components(separatedBy: "\r\n")
        guard let requestLine = lines.first else {
            sendSimple(status: "400 Bad Request", body: "Invalid request", on: clientConn)
            return
        }
        let parts = requestLine.split(separator: " ")
        guard parts.count >= 2 else {
            sendSimple(status: "400 Bad Request", body: "Malformed request line", on: clientConn)
            return
        }
        let method = String(parts[0]).uppercased()
        let path = String(parts[1])

        guard path.hasPrefix("/item/"),
              let filename = path.split(separator: "/").last else {
            sendSimple(status: "404 Not Found", body: "Not found", on: clientConn)
            return
        }
        let fileStr = String(filename)
        let ext = URL(fileURLWithPath: fileStr).pathExtension.lowercased()
        let mime = Self.mimeType(for: ext)

        let cfg = currentConfig()
        guard let base = cfg.baseURL else {
            sendSimple(status: "502 Bad Gateway", body: "Invalid server config", on: clientConn)
            return
        }
        let upstreamURL = base.appendingPathComponent("databases/1/items/\(fileStr)")

        var rangeHeader: String?
        for line in lines.dropFirst() {
            if let colon = line.firstIndex(of: ":") {
                let key = line[..<colon].trimmingCharacters(in: .whitespaces).lowercased()
                let value = line[line.index(after: colon)...].trimmingCharacters(in: .whitespaces)
                if key == "range" {
                    rangeHeader = value
                }
            }
        }

        // OwnTone rejects HEAD on some endpoints, so handle HEAD via GET bytes=0-0.
        var req = URLRequest(url: upstreamURL)
        req.httpMethod = "GET"
        if !cfg.password.isEmpty {
            let token = Data("admin:\(cfg.password)".utf8).base64EncodedString()
            req.setValue("Basic \(token)", forHTTPHeaderField: "Authorization")
        }
        if method == "HEAD" {
            req.setValue("bytes=0-0", forHTTPHeaderField: "Range")
        } else if let rangeHeader {
            req.setValue(rangeHeader, forHTTPHeaderField: "Range")
        }

        let task = session.dataTask(with: req)
        let handler = ProxyRequestHandler(
            clientConn: clientConn,
            isHead: method == "HEAD",
            mimeType: mime
        )
        lock.lock()
        handlers[task.taskIdentifier] = handler
        lock.unlock()

        clientConn.stateUpdateHandler = { [weak self, weak task] state in
            switch state {
            case .cancelled, .failed:
                handler.markCancelled()
                if let task {
                    task.cancel()
                    self?.removeHandler(for: task.taskIdentifier)
                }
            default:
                break
            }
        }
        task.resume()
    }

    private func handler(for taskId: Int) -> ProxyRequestHandler? {
        lock.lock()
        defer { lock.unlock() }
        return handlers[taskId]
    }

    private func removeHandler(for taskId: Int) {
        lock.lock()
        handlers.removeValue(forKey: taskId)
        lock.unlock()
    }

    // MARK: - URLSessionDataDelegate

    func urlSession(
        _ session: URLSession,
        dataTask: URLSessionDataTask,
        didReceive response: URLResponse,
        completionHandler: @escaping (URLSession.ResponseDisposition) -> Void
    ) {
        guard let h = handler(for: dataTask.taskIdentifier) else {
            completionHandler(.cancel)
            return
        }
        let disposition = h.handleResponse(response)
        if disposition == .cancel {
            removeHandler(for: dataTask.taskIdentifier)
        }
        completionHandler(disposition)
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        guard let h = handler(for: dataTask.taskIdentifier) else {
            dataTask.cancel()
            return
        }
        if !h.sendData(data) {
            dataTask.cancel()
            removeHandler(for: dataTask.taskIdentifier)
        }
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        _ = error
        if let h = handler(for: task.taskIdentifier) {
            h.finish()
        }
        removeHandler(for: task.taskIdentifier)
    }

    private func sendSimple(status: String, body: String, on conn: NWConnection) {
        let data = Data(body.utf8)
        let resp = "HTTP/1.1 \(status)\r\nContent-Type: text/plain\r\nContent-Length: \(data.count)\r\nConnection: close\r\n\r\n"
        var full = Data(resp.utf8)
        full.append(data)
        conn.send(content: full, completion: .contentProcessed { _ in
            conn.cancel()
        })
    }

    static func mimeType(for ext: String) -> String {
        switch ext.lowercased() {
        case "mp3": return "audio/mpeg"
        case "m4a", "mp4", "alac": return "audio/mp4"
        case "aac": return "audio/aac"
        case "flac": return "audio/flac"
        case "wav": return "audio/wav"
        case "ogg", "opus": return "audio/ogg"
        case "aiff", "aif": return "audio/aiff"
        default: return "audio/mpeg"
        }
    }
}

private final class ProxyRequestHandler: @unchecked Sendable {
    private let clientConn: NWConnection
    private let isHead: Bool
    private let mimeType: String
    private let sendSemaphore = DispatchSemaphore(value: 0)
    private let lock = NSLock()
    private var cancelled = false
    private var finished = false

    init(clientConn: NWConnection, isHead: Bool, mimeType: String) {
        self.clientConn = clientConn
        self.isHead = isHead
        self.mimeType = mimeType
    }

    func markCancelled() {
        lock.lock()
        cancelled = true
        lock.unlock()
    }

    private var isCancelled: Bool {
        lock.lock()
        defer { lock.unlock() }
        return cancelled
    }

    func handleResponse(_ response: URLResponse) -> URLSession.ResponseDisposition {
        guard let http = response as? HTTPURLResponse else {
            finish()
            return .cancel
        }

        let contentRange = http.value(forHTTPHeaderField: "Content-Range")
        let upstreamLength = http.value(forHTTPHeaderField: "Content-Length")

        var statusCode = http.statusCode
        var headers: [String] = []

        if isHead {
            statusCode = 200
            if let cr = contentRange, let slash = cr.lastIndex(of: "/") {
                let total = String(cr[cr.index(after: slash)...]).trimmingCharacters(in: .whitespaces)
                if total != "*" {
                    headers.append("Content-Length: \(total)")
                }
            } else if let len = upstreamLength {
                headers.append("Content-Length: \(len)")
            }
        } else {
            if let len = upstreamLength {
                headers.append("Content-Length: \(len)")
            }
            if let cr = contentRange {
                headers.append("Content-Range: \(cr)")
            }
        }

        let reason: String
        switch statusCode {
        case 200: reason = "OK"
        case 206: reason = "Partial Content"
        case 404: reason = "Not Found"
        case 416: reason = "Range Not Satisfiable"
        default: reason = HTTPURLResponse.localizedString(forStatusCode: statusCode)
        }

        var respLines = [
            "HTTP/1.1 \(statusCode) \(reason)",
            "Content-Type: \(mimeType)",
            "Accept-Ranges: bytes",
            "Connection: close"
        ]
        respLines.append(contentsOf: headers)
        let headerData = Data((respLines.joined(separator: "\r\n") + "\r\n\r\n").utf8)

        _ = sendSync(headerData)
        if isHead {
            finish()
            return .cancel
        }
        return .allow
    }

    func sendData(_ data: Data) -> Bool {
        if isCancelled { return false }
        return sendSync(data)
    }

    func finish() {
        lock.lock()
        if finished {
            lock.unlock()
            return
        }
        finished = true
        lock.unlock()

        clientConn.send(content: nil, isComplete: true, completion: .contentProcessed { [clientConn] _ in
            clientConn.cancel()
        })
    }

    private func sendSync(_ data: Data) -> Bool {
        if isCancelled { return false }
        clientConn.send(content: data, completion: .contentProcessed { [weak self] err in
            if err != nil {
                self?.markCancelled()
            }
            self?.sendSemaphore.signal()
        })
        sendSemaphore.wait()
        return !isCancelled
    }
}
