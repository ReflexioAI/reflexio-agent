import CryptoKit
import Foundation
import Security

private final class UploadProgress: NSObject, URLSessionTaskDelegate {
    let uploaded: @Sendable () -> Void

    init(_ uploaded: @escaping @Sendable () -> Void) {
        self.uploaded = uploaded
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didSendBodyData bytesSent: Int64,
                    totalBytesSent: Int64, totalBytesExpectedToSend: Int64) {
        if totalBytesSent == totalBytesExpectedToSend { uploaded() }
    }
}

struct VoiceLink {
    enum Delivery {
        case sending, waiting, retrying, receiving
    }
    typealias Progress = @MainActor @Sendable (Delivery) -> Void

    let origin: URL
    private let key: SymmetricKey
    private let route: String

    enum Failure: LocalizedError {
        case pairing, unavailable, offline, invalid, expired, storage, host(String)
        var errorDescription: String? {
            switch self {
            case .pairing: return "Enter the private setup text from your Mac."
            case .unavailable: return "Can’t reach your Mac. Check that Reflexio is running."
            case .offline: return "No reply received. Check your connection."
            case .invalid: return "Couldn’t verify the reply."
            case .expired: return "Check the chat on your Mac before sending again."
            case .storage: return "Unlock this device to access the pairing."
            case .host(let error): return error
            }
        }
    }

    init(_ setup: String) throws {
        let parts = setup.trimmingCharacters(in: .whitespacesAndNewlines).components(separatedBy: "#rx1-")
        guard parts.count == 2, let url = URL(string: parts[0]), url.host != nil,
              url.user == nil, url.password == nil, url.fragment == nil, url.query == nil,
              url.path.isEmpty || url.path == "/", parts[1].utf8.count == 64,
              parts[1].allSatisfy({ $0.isHexDigit && $0.isASCII }) else { throw Failure.pairing }
        #if targetEnvironment(simulator) && DEBUG
        guard url.scheme == "https" || (url.scheme == "http" && url.host == "127.0.0.1") else { throw Failure.pairing }
        #else
        guard url.scheme == "https" else { throw Failure.pairing }
        #endif
        var bytes = Data()
        var hex = parts[1][...]
        while !hex.isEmpty {
            guard let byte = UInt8(hex.prefix(2), radix: 16) else { throw Failure.pairing }
            bytes.append(byte)
            hex = hex.dropFirst(2)
        }
        key = SymmetricKey(data: bytes)
        origin = url
        route = SHA256.hash(data: Data("rx1:route".utf8) + bytes).map { String(format: "%02x", $0) }.joined()
    }

    struct Turn: Codable {
        let packet: Data
        let sent: Date
        var voice: Bool? = nil
        var remaining: TimeInterval { 270 + sent.timeIntervalSinceNow }
    }

    func request(_ text: String) throws -> Turn {
        guard !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              text.unicodeScalars.count <= 1500 else { throw Failure.host("Enter 1–1500 characters.") }
        let now = Date()
        let data = try JSONSerialization.data(withJSONObject: ["text": text, "time": Int(now.timeIntervalSince1970)])
        let box = try AES.GCM.seal(data, using: key, authenticating: Data("rx1:ask".utf8))
        guard let packet = box.combined, packet.count <= 8192 else { throw Failure.host("Shorten your message.") }
        return Turn(packet: packet, sent: now)
    }

    func recording(_ pcm: Data) throws -> Turn {
        guard (8000...960000).contains(pcm.count), pcm.count.isMultiple(of: 2) else {
            throw Failure.host("Speak for up to 30 seconds.")
        }
        let now = Date()
        var seconds = UInt64(now.timeIntervalSince1970).bigEndian
        var body = Data("PCM1".utf8)
        withUnsafeBytes(of: &seconds) { body.append(contentsOf: $0) }
        body.append(pcm)
        let box = try AES.GCM.seal(body, using: key, authenticating: Data("rx1:ask".utf8))
        guard let packet = box.combined else { throw Failure.invalid }
        return Turn(packet: packet, sent: now, voice: true)
    }

    func owns(_ turn: Turn) -> Bool {
        guard let box = try? AES.GCM.SealedBox(combined: turn.packet),
              let body = try? AES.GCM.open(box, using: key, authenticating: Data("rx1:ask".utf8))
        else { return false }
        return turn.voice == true ? body.starts(with: Data("PCM1".utf8)) : draft(for: turn) != nil
    }

    func draft(for turn: Turn) -> String? {
        struct Draft: Decodable { let text: String }
        guard let box = try? AES.GCM.SealedBox(combined: turn.packet),
              let body = try? AES.GCM.open(box, using: key, authenticating: Data("rx1:ask".utf8)),
              let draft = try? JSONDecoder().decode(Draft.self, from: body) else { return nil }
        return draft.text
    }

    struct Answer {
        let text: String
        let speech: Speech?
    }

    struct Speech {
        let link: VoiceLink
        let digest: Data

        func load() async throws -> Data {
            let start = Date()
            var clip = Data()
            var checksum: Data?
            var count = 1
            var index = 0
            while index < count {
                try Task.checkCancellation()
                var body = Data("AUD1".utf8)
                var seconds = UInt64(start.timeIntervalSince1970).bigEndian
                withUnsafeBytes(of: &seconds) { body.append(contentsOf: $0) }
                body.append(digest)
                body.append(UInt8(index))
                let box = try AES.GCM.seal(body, using: link.key, authenticating: Data("rx1:ask".utf8))
                guard let packet = box.combined else { throw Failure.invalid }
                let chunk = try await link.exchange(Turn(packet: packet, sent: start), timeout: 35)
                if index == 0 && chunk == Data("WAIT".utf8) {
                    // Each poll uses three relay admissions. Together with the
                    // host's 1.5 s wait, this preserves capacity for the clip.
                    try await Task.sleep(for: .milliseconds(1500))
                    continue
                }
                guard (38...64037).contains(chunk.count), chunk.starts(with: "AUD1".utf8),
                      (1...6).contains(chunk[36]) else { throw Failure.invalid }
                if index == 0 {
                    checksum = chunk.subdata(in: 4..<36)
                    count = Int(chunk[36])
                }
                guard count == Int(chunk[36]), checksum == chunk.subdata(in: 4..<36) else {
                    throw Failure.invalid
                }
                clip.append(chunk.dropFirst(37))
                index += 1
            }
            guard checksum == Data(SHA256.hash(data: clip)) else { throw Failure.invalid }
            return clip
        }
    }

    func reply(to turn: Turn) async throws -> String {
        try await answer(to: turn).text
    }

    func answer(to turn: Turn, progress: Progress? = nil) async throws -> Answer {
        let body = try await exchange(turn, progress: progress)
        guard let result = try? JSONDecoder().decode([String: String].self, from: body) else {
            throw Failure.invalid
        }
        if let error = result["error"] { throw Failure.host(error) }
        guard let text = result["reply"] else { throw Failure.invalid }
        let available = turn.voice == true && ["local", "elevenlabs"].contains(result["speech"] ?? "")
        return Answer(text: text, speech: available ? Speech(link: self, digest: Data(SHA256.hash(data: turn.packet))) : nil)
    }

    private func exchange(_ turn: Turn, timeout: TimeInterval = 270, progress: Progress? = nil) async throws -> Data {
        var request = URLRequest(url: origin.appendingPathComponent("v1/send"))
        request.httpMethod = "POST"
        request.httpBody = turn.packet
        if turn.voice == true { request.setValue("1", forHTTPHeaderField: "X-Reflexio-Voice") }
        request.timeoutInterval = 26
        request.setValue("Bearer " + route, forHTTPHeaderField: "Authorization")
        request.setValue("application/octet-stream", forHTTPHeaderField: "Content-Type")
        var failures = 0
        while true {
            try Task.checkCancellation()
            let remaining = timeout + turn.sent.timeIntervalSinceNow
            guard remaining > 0 else { throw Failure.expired }
            do {
                let first = failures == 0
                let config = URLSessionConfiguration.ephemeral
                config.timeoutIntervalForResource = remaining
                let session = URLSession(configuration: config)
                defer { session.invalidateAndCancel() }
                let upload = UploadProgress {
                    if first { Task { @MainActor in progress?(.waiting) } }
                }
                let (stream, response) = try await session.bytes(for: request, delegate: upload)
                switch (response as? HTTPURLResponse)?.statusCode {
                case 202:
                    await progress?(.waiting)
                    failures = 0
                    try await Task.sleep(for: .milliseconds(250))
                    continue
                case 403, 409, 429, 502, 503, 504:
                    throw Failure.unavailable
                case 200: await progress?(.receiving)
                default: throw Failure.offline
                }
                var data = Data()
                for try await byte in stream {
                    guard data.count < 65536 else { throw Failure.invalid }
                    data.append(byte)
                }
                let aad = Data("rx1:reply".utf8) + SHA256.hash(data: turn.packet)
                guard let body = try? AES.GCM.open(AES.GCM.SealedBox(combined: data), using: key, authenticating: aad)
                else { throw Failure.invalid }
                // Only authenticated, explicitly temporary host failures are replayable.
                if turn.voice == true,
                   let result = try? JSONDecoder().decode([String: String].self, from: body),
                   result["retry"] == "busy" || result["error"] == "The conversation is busy. Try again shortly." {
                    throw Failure.unavailable
                }
                return body
            } catch let error as URLError where [.timedOut, .networkConnectionLost,
                    .notConnectedToInternet, .cannotFindHost, .cannotConnectToHost,
                    .dnsLookupFailed].contains(error.code) {
                try Task.checkCancellation()
            } catch Failure.unavailable {
                // The listener can briefly have no slot between relay polls.
            }
            await progress?(.retrying)
            let delay = min(Double(1 << min(failures, 4)), timeout + turn.sent.timeIntervalSinceNow)
            guard delay > 0 else { throw Failure.expired }
            failures += 1
            try await Task.sleep(for: .seconds(delay))
        }
    }
}

enum VoicePairing {
    private static var query: [String: Any] {
        [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: "ai.reflexio.voice.v1",
         kSecAttrAccount as String: "device"]
    }

    static func read() throws -> VoiceLink? {
        var options = query
        options[kSecReturnData as String] = true
        var result: CFTypeRef?
        let status = SecItemCopyMatching(options as CFDictionary, &result)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess, let data = result as? Data else { throw VoiceLink.Failure.storage }
        return try VoiceLink(String(decoding: data, as: UTF8.self))
    }

    static func save(_ value: String?) throws {
        if let value {
            var item = query
            item[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
            item[kSecValueData as String] = Data(value.utf8)
            guard SecItemAdd(item as CFDictionary, nil) == errSecSuccess else { throw VoiceLink.Failure.storage }
        } else {
            let status = SecItemDelete(query as CFDictionary)
            guard status == errSecSuccess || status == errSecItemNotFound else { throw VoiceLink.Failure.storage }
        }
    }
}

#if os(watchOS) || os(macOS)
import CryptoKit

// Register only this device's public signing key through the trusted
// installer. Each invitation still uses a fresh X25519 agreement key.
enum WatchIdentity {
    static func load() throws -> Curve25519.Signing.PrivateKey {
        let item: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: "ai.reflexio.watch.signing.v1",
            kSecAttrAccount as String: "watch"
        ]
        var query = item
        query[kSecReturnData as String] = true
        var result: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &result)
        let identity: Curve25519.Signing.PrivateKey
        if status == errSecItemNotFound {
            identity = Curve25519.Signing.PrivateKey()
            var entry = item
            entry[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
            entry[kSecValueData as String] = identity.rawRepresentation
            guard SecItemAdd(entry as CFDictionary, nil) == errSecSuccess else { throw VoiceLink.Failure.storage }
        } else {
            guard status == errSecSuccess, let data = result as? Data else { throw VoiceLink.Failure.storage }
            identity = try Curve25519.Signing.PrivateKey(rawRepresentation: data)
        }
        let file = FileManager.default.temporaryDirectory.appendingPathComponent("watch.pub")
        try identity.publicKey.rawRepresentation.write(to: file, options: .atomic)
        return identity
    }
}

struct WatchInvite {
    private let key = Curve25519.KeyAgreement.PrivateKey()
    private let token = SHA256.hash(data: UUID().uuidString.data(using: .utf8)!).hex
    let origin: URL
    var code = ""
    var peer = ""
    var deadline = Date().addingTimeInterval(300)

    init(origin: URL = URL(string: "https://relay.reflexio.ai")!) {
        self.origin = origin
    }

    enum Failure: Error { case expired, invalid, unavailable }

    private func call(_ action: String, _ value: String) async throws -> String {
        guard Date() < deadline else { throw Failure.expired }
        var request = URLRequest(url: origin.appendingPathComponent("v1/pair/" + action))
        request.httpMethod = "POST"
        request.httpBody = Data(value.utf8)
        request.timeoutInterval = 10
        request.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
        let (body, response) = try await URLSession.shared.data(for: request)
        try Task.checkCancellation()
        guard Date() < deadline, let http = response as? HTTPURLResponse,
              http.statusCode != 404 else { throw Failure.expired }
        guard (200..<300).contains(http.statusCode), body.count <= 64 else { throw Failure.unavailable }
        return String(decoding: body, as: UTF8.self)
    }

    mutating func open(identity: Curve25519.Signing.PrivateKey) async throws {
        let publicKey = key.publicKey.rawRepresentation
        let tag = SHA256.hash(data: identity.publicKey.rawRepresentation).hex
        let signature = try identity.signature(for: Data("rx3:invite".utf8) + publicKey)
        let payload = tag + publicKey.hex + signature.hex
        code = try await call("open", SHA256.hash(data: publicKey).hex + ":" + payload)
        guard code.count == 6, code.allSatisfy({ $0.isASCII && $0.isNumber }) else { throw Failure.invalid }
    }

    func cancel() async {
        _ = try? await call("cancel", code)
    }

    mutating func poll() async throws {
        let value = try await call("poll", code)
        if !value.isEmpty {
            guard value.count == 64, peer.isEmpty || peer == value else { throw Failure.invalid }
            peer = value
        }
    }

    struct Approval {
        let match: String
        let answer: String
        let expected: String
        let setup: String
    }

    func approval() throws -> Approval {
        guard peer.count == 64, peer.utf8.count == 64 else { throw Failure.invalid }
        var bytes = Data()
        var hex = peer[...]
        while !hex.isEmpty {
            guard let byte = UInt8(hex.prefix(2), radix: 16) else { throw Failure.invalid }
            bytes.append(byte)
            hex = hex.dropFirst(2)
        }
        let remote = try Curve25519.KeyAgreement.PublicKey(rawRepresentation: bytes)
        let shared = try key.sharedSecretFromKeyAgreement(with: remote)
        let local = key.publicKey.rawRepresentation
        let secret = shared.hkdfDerivedSymmetricKey(using: SHA256.self, salt: local + bytes,
            sharedInfo: Data(("rx2:" + code).utf8), outputByteCount: 32)
        func proof(_ label: String) -> String {
            HMAC<SHA256>.authenticationCode(for: Data(label.utf8), using: secret).hex
        }
        let digits = UInt32(proof("match").prefix(8), radix: 16)! % 1000000
        return Approval(match: String(format: "%06u", digits), answer: local.hex + proof("watch"),
                        expected: proof("mac"), setup: origin.absoluteString + "#rx1-" + proof("chat"))
    }

    func accepted(_ approval: Approval) async throws -> Bool {
        let result = try await call("allow", code + ":" + approval.answer)
        if result == peer { return false }
        guard result == approval.expected else { throw Failure.invalid }
        return true
    }
}

private extension Sequence where Element == UInt8 {
    var hex: String { map { String(format: "%02x", $0) }.joined() }
}
#endif
