import SwiftUI
import VisionKit

/// Resolve only the service type advertised by Reflexio's LAN listener.
final class NearbyServers: NSObject, ObservableObject, NetServiceBrowserDelegate, NetServiceDelegate {
    struct Entry: Identifiable {
        let name: String
        let server: Server
        var id: URL { server.url }
    }

    @Published private(set) var entries: [Entry] = []
    @Published private(set) var failed = false
    private var browser: NetServiceBrowser?
    private var services: [String: NetService] = [:]

    func start() {
        stop()
        failed = false
        let browser = NetServiceBrowser()
        self.browser = browser
        browser.delegate = self
        browser.searchForServices(ofType: "_reflexio._tcp.", inDomain: "local.")
    }

    func stop() {
        browser?.delegate = nil
        browser?.stop()
        browser = nil
        for service in services.values {
            service.delegate = nil
            service.stop()
        }
        services.removeAll()
        entries = []
    }

    func netServiceBrowser(_ browser: NetServiceBrowser, didNotSearch errorDict: [String: NSNumber]) {
        guard browser === self.browser else { return }
        stop()
        failed = true
    }

    func netServiceBrowser(_ browser: NetServiceBrowser, didFind service: NetService, moreComing: Bool) {
        guard browser === self.browser, services[service.name] == nil, services.count < 32 else { return }
        services[service.name] = service
        service.delegate = self
        service.resolve(withTimeout: 5)
    }

    func netServiceBrowser(_ browser: NetServiceBrowser, didRemove service: NetService, moreComing: Bool) {
        guard browser === self.browser else { return }
        services.removeValue(forKey: service.name)?.stop()
        refresh()
    }

    func netServiceDidResolveAddress(_ sender: NetService) {
        refresh()
    }

    static func resolve(_ data: Data, port: Int) -> Server? {
        guard data.count >= MemoryLayout<sockaddr_in>.size else { return nil }
        var address = data.withUnsafeBytes { $0.loadUnaligned(as: sockaddr_in.self) }
        guard address.sin_family == AF_INET else { return nil }
        var buffer = [CChar](repeating: 0, count: Int(INET_ADDRSTRLEN))
        guard inet_ntop(AF_INET, &address.sin_addr, &buffer, socklen_t(buffer.count)) != nil else { return nil }
        return Server("\(String(cString: buffer)):\(port)")
    }

    private func refresh() {
        var seen = Set<URL>()
        entries = services.values.sorted { $0.name.localizedStandardCompare($1.name) == .orderedAscending }
            .flatMap { service in
                (service.addresses ?? []).compactMap { address -> Entry? in
                    guard let server = Self.resolve(address, port: service.port),
                          seen.insert(server.url).inserted else { return nil }
                    return Entry(name: service.name, server: server)
                }
            }
    }
}

struct LocalServers: View {
    @Binding var address: String
    @Binding var scanning: Bool
    let open: (Server, String?) -> Void
    @StateObject private var nearby = NearbyServers()
    @State private var searching = true
    @State private var attempt = 0

    var body: some View {
        Section {
            ForEach(nearby.entries) { entry in
                Button { open(entry.server, nil) } label: {
                    Label {
                        VStack(alignment: .leading) {
                            Text(entry.name)
                            Text(entry.id.absoluteString).font(.caption).foregroundStyle(.secondary)
                        }
                    } icon: { Image(systemName: "desktopcomputer") }
                }
            }
            if nearby.entries.isEmpty {
                if searching && !nearby.failed {
                    HStack { ProgressView(); Text("Looking for servers…") }
                } else {
                    Text("No servers found. Check Local Network access in iPhone Settings and enable sharing on your computer.")
                        .foregroundStyle(.secondary)
                    Button("Search again") { attempt += 1 }
                }
            }
        } header: {
            Text("Nearby servers")
        } footer: {
            Text("Choose your computer, then enter the six-digit code from Settings → Devices or the terminal. HTTP is unencrypted. Use only trusted Wi-Fi.")
        }
        .task(id: attempt) {
            searching = true
            nearby.start()
            try? await Task.sleep(for: .seconds(6))
            if !Task.isCancelled { searching = false }
        }
        .onDisappear { nearby.stop() }

        Section {
            if DataScannerViewController.isSupported {
                Button { scanning = true } label: {
                    Label("Scan QR code", systemImage: "qrcode.viewfinder")
                }
            }
            TextField("192.168.1.2:8765", text: $address)
                .keyboardType(.URL)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .accessibilityLabel("Server address")
            let link = URL(string: address).flatMap(PairingLink.init)
            if let server = link?.server ?? Server(address) {
                Button("Connect") { open(server, link?.invitation) }
            } else if !address.isEmpty {
                Text("Enter a private IPv4 address and port.").foregroundStyle(.secondary)
            }
        } header: {
            Text("Connect manually")
        } footer: {
            Text("Include https:// for secure servers. HTTPS is required for iPhone imports and microphone recording.")
        }
    }
}
