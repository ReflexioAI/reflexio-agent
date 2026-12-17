import CryptoKit
import Foundation
import Network

/// The WebView has its own loopback origin. Only encrypted frames leave the phone.
@MainActor
final class PhoneRelay: ObservableObject {
    @Published private(set) var busy = false
    @Published private(set) var problem: String?
    private var socket: URLSessionWebSocketTask?
    private var listener: NWListener?
    private var streams: [UInt32: NWConnection] = [:]
    private var nextID: UInt32 = 0
    private var sending: SymmetricKey?
    private var sent: UInt64 = 0
    private var timeout: Task<Void, Never>?
    private var flow: Task<Void, Never>?
    private var connected = false
    var disconnected: (() -> Void)?

    static func valid(_ value: String) -> Bool {
        value.range(of: "^[A-Za-z0-9_-]{22}$", options: .regularExpression) != nil
    }

    func stop() {
        flow?.cancel()
        timeout?.cancel()
        listener?.cancel()
        listener = nil
        socket?.cancel(with: .goingAway, reason: nil)
        socket = nil
        for connection in streams.values { connection.cancel() }
        streams.removeAll()
        sent = 0
        nextID = 0
        sending = nil
        busy = false
        connected = false
        problem = nil
        disconnected = nil
    }

    private func fail() {
        let notify = disconnected
        let wasConnected = connected
        stop()
        if wasConnected {
            notify?()
        } else {
            problem = String(localized: "Couldn’t pair. Check the code, your connection and the server.")
        }
    }

    func start(_ code: String, open: @escaping (Server, String) -> Void) {
        guard Self.valid(code), !busy else { return }
        stop()
        busy = true
        let params = NWParameters.tcp
        params.requiredLocalEndpoint = .hostPort(host: .ipv4(.loopback), port: .any)
        guard let listener = try? NWListener(using: params) else { fail(); return }
        self.listener = listener
        timeout = Task { [weak self] in
            try? await Task.sleep(for: .seconds(20))
            if !Task.isCancelled { self?.fail() }
        }
        listener.newConnectionHandler = { [weak self, weak listener] connection in
            MainActor.assumeIsolated {
                guard let self, self.listener === listener, self.connected, self.streams.count < 12 else {
                    connection.cancel()
                    return
                }
                self.nextID += 1
                let id = self.nextID
                self.streams[id] = connection
                connection.start(queue: .main)
                self.receive(connection, id)
            }
        }
        listener.stateUpdateHandler = { [weak self, weak listener] state in
            MainActor.assumeIsolated {
                guard let self, let listener, self.listener === listener else { return }
                if case .failed = state { self.fail() }
                guard case .ready = state, let port = listener.port, self.socket == nil else { return }
                self.flow = Task {
                    do { try await self.run(code, port.rawValue, open) }
                    catch { if !Task.isCancelled { self.fail() } }
                }
            }
        }
        listener.start(queue: .main)
    }

    private func run(_ code: String, _ port: UInt16, _ open: (Server, String) -> Void) async throws {
        try Task.checkCancellation()
        let route = SHA256.hash(data: Data(("rx-phone:" + code).utf8)).map { String(format: "%02x", $0) }.joined()
        var endpoint = "wss://relay.reflexio.ai"
        #if DEBUG && targetEnvironment(simulator)
        if ProcessInfo.processInfo.environment["RX_LOCAL_BROKER"] == "1" { endpoint = "ws://127.0.0.1:8788" }
        #endif
        let ws = URLSession.shared.webSocketTask(with: URL(string: endpoint + "/v2/phone/" + route)!)
        socket = ws
        ws.maximumMessageSize = 65536
        ws.resume()
        let peer = withUnsafeBytes(of: port.bigEndian) { Data($0) } + SymmetricKey(size: .bits256).withUnsafeBytes { Data($0) }
        func mac(_ label: String, _ salt: Data = Data()) -> Data {
            Data(HMAC<SHA256>.authenticationCode(for: Data(label.utf8) + peer + salt,
                                               using: SymmetricKey(data: Data(code.utf8))))
        }
        try await ws.send(.data(peer + mac("phone")))
        guard case .data(let salt) = try await ws.receive(), salt.count == 32 else { throw URLError(.badServerResponse) }
        try Task.checkCancellation()
        sending = SymmetricKey(data: mac("in", salt))
        let incoming = SymmetricKey(data: mac("out", salt))
        var sequence: UInt64 = 0
        while !Task.isCancelled {
            guard case .data(let packet) = try await ws.receive() else { throw URLError(.badServerResponse) }
            try Task.checkCancellation()
            let frame = try AES.GCM.open(AES.GCM.SealedBox(combined: Self.nonce(sequence) + packet), using: incoming)
            sequence += 1
            guard frame.count >= 4 else { throw URLError(.badServerResponse) }
            let id = frame.prefix(4).reduce(UInt32(0)) { ($0 << 8) | UInt32($1) }
            let data = frame.dropFirst(4)
            if id == 0 {
                guard sequence == 1, let access = String(data: data, encoding: .utf8),
                      access.range(of: "^[A-Za-z0-9_-]{43}$", options: .regularExpression) != nil
                else { throw URLError(.badServerResponse) }
                timeout?.cancel()
                connected = true
                busy = false
                open(Server(relayPort: port), access)
            } else if let connection = streams[id] {
                if data.isEmpty {
                    streams.removeValue(forKey: id)
                    connection.send(content: nil, contentContext: .finalMessage, isComplete: true,
                                    completion: .contentProcessed { _ in connection.cancel() })
                } else {
                    await withCheckedContinuation { (resume: CheckedContinuation<Void, Never>) in
                        connection.send(content: Data(data), completion: .contentProcessed { _ in resume.resume() })
                    }
                }
            }
        }
    }

    private static func nonce(_ n: UInt64) -> Data {
        Data(repeating: 0, count: 4) + withUnsafeBytes(of: n.bigEndian) { Data($0) }
    }

    private func receive(_ connection: NWConnection, _ id: UInt32, opened: Bool = false) {
        connection.receive(minimumIncompleteLength: 1, maximumLength: 32768) { [weak self] data, _, done, error in
            MainActor.assumeIsolated {
                guard let self, self.streams[id] === connection, let key = self.sending, let ws = self.socket else { return }
                // A speculative WebKit connection may close before making any request.
                // No stream exists on the host to acknowledge that close.
                if !opened && (data?.isEmpty ?? true) {
                    self.streams.removeValue(forKey: id)
                    connection.cancel()
                    return
                }
                let frame = withUnsafeBytes(of: id.bigEndian) { Data($0) } + (data ?? Data())
                do {
                    let box = try AES.GCM.seal(frame, using: key, nonce: AES.GCM.Nonce(data: Self.nonce(self.sent)))
                    self.sent += 1
                    ws.send(.data(box.ciphertext + box.tag)) { [weak self] failure in
                        Task { @MainActor in
                            guard let self, self.socket === ws else { return }
                            if failure != nil { self.fail(); return }
                            if !done, error == nil, self.streams[id] === connection { self.receive(connection, id, opened: true) }
                        }
                    }
                } catch { self.fail() }
            }
        }
    }
}
