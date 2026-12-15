import CryptoKit
import Foundation
import Security

struct VoiceLink {
    let origin: URL
    private let key: SymmetricKey
    private let route: String

    enum Failure: LocalizedError {
        case pairing, offline, invalid, expired, storage, host(String)
        var errorDescription: String? {
            switch self {
            case .pairing: return "Enter the private setup text from your Mac."
            case .offline: return "No reply yet. Check the Mac and your connection."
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

    func draft(for turn: Turn) -> String? {
        struct Draft: Decodable { let text: String }
        guard let box = try? AES.GCM.SealedBox(combined: turn.packet),
              let body = try? AES.GCM.open(box, using: key, authenticating: Data("rx1:ask".utf8)),
              let draft = try? JSONDecoder().decode(Draft.self, from: body) else { return nil }
        return draft.text
    }

    func reply(to turn: Turn) async throws -> String {
        var request = URLRequest(url: origin.appendingPathComponent("v1/send"))
        request.httpMethod = "POST"
        request.httpBody = turn.packet
        request.timeoutInterval = 26
        request.setValue("Bearer " + route, forHTTPHeaderField: "Authorization")
        request.setValue("application/octet-stream", forHTTPHeaderField: "Content-Type")
        for attempt in 0..<12 {
            try Task.checkCancellation()
            let remaining = turn.remaining
            guard remaining > 0 else { throw Failure.expired }
            let config = URLSessionConfiguration.ephemeral
            config.timeoutIntervalForResource = remaining
            let session = URLSession(configuration: config)
            defer { session.invalidateAndCancel() }
            let (stream, response) = try await session.bytes(for: request)
            switch (response as? HTTPURLResponse)?.statusCode {
            case 202: continue
            case 409, 503:
                if attempt >= 2 { throw Failure.offline }
                try await Task.sleep(for: .seconds(1))
                continue
            case 200: break
            default: throw Failure.offline
            }
            var data = Data()
            for try await byte in stream {
                guard data.count < 65536 else { throw Failure.invalid }
                data.append(byte)
            }
            let aad = Data("rx1:reply".utf8) + SHA256.hash(data: turn.packet)
            guard let body = try? AES.GCM.open(AES.GCM.SealedBox(combined: data), using: key, authenticating: aad),
                  let result = try? JSONDecoder().decode([String: String].self, from: body)
            else { throw Failure.invalid }
            if let error = result["error"] { throw Failure.host(error) }
            guard let text = result["reply"] else { throw Failure.invalid }
            return text
        }
        throw Failure.offline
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
