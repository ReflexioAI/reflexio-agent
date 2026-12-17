import SwiftUI
import VisionKit

@main
struct ReflexioApp: App {
    @UIApplicationDelegateAdaptor(PhonePush.self) var push
    var body: some Scene {
        WindowGroup { Home() }
    }
}

struct Home: View {
    @AppStorage("lastServer") private var lastServer = ""
    @State private var address = ""
    @State private var connection: Connection?
    @State private var permissions = false
    @State private var scanning = false
    enum Route { case wifi, relay }
    @State private var route: Route?
    @State private var code = ""
    @StateObject private var relay = PhoneRelay()

    private func choice(_ option: Route, _ title: LocalizedStringKey, _ icon: String, _ hint: LocalizedStringKey) -> some View {
        Button {
            if option != route { relay.stop(); code = ""; route = option }
        } label: {
            HStack {
                Image(systemName: icon).frame(width: 28)
                VStack(alignment: .leading, spacing: 3) {
                    Text(title).font(.headline).foregroundStyle(.primary)
                    Text(hint).font(.footnote).foregroundStyle(.secondary)
                }
                Spacer()
                if route == option { Image(systemName: "checkmark") }
            }.padding(.vertical, 5)
        }.accessibilityAddTraits(route == option ? .isSelected : [])
    }

    private func connectRelay(_ key: String) {
        route = .relay
        relay.start(key) { server, access in
            code = ""
            let session = Connection(server)
            relay.disconnected = { [weak session] in
                session?.failure = String(localized: "The relay disconnected.")
            }
            session.openRelay(access)
            connection = session
        }
    }

    private func open(_ server: Server, invitation: String? = nil) {
        lastServer = server.url.absoluteString
        address = lastServer
        let session = Connection(server)
        session.connect(invitation: invitation)
        connection = session
    }

    var body: some View {
        NavigationStack {
            if let connection {
                Session(connection: connection) {
                    relay.stop()
                    self.connection = nil
                }
            } else {
                Form {
                    Section("Connect to a server") {
                        if DataScannerViewController.isSupported {
                            Button { scanning = true } label: {
                                Label("Scan QR code", systemImage: "qrcode.viewfinder")
                            }.disabled(relay.busy)
                        }
                        choice(.wifi, "Local Wi-Fi", "wifi", "On the same network as your computer")
                        choice(.relay, "Relay", "globe", "Over the internet via relay.reflexio.ai")
                    }
                    if route == .wifi {
                        LocalServers(address: $address, open: open)
                    } else if route == .relay {
                        Section {
                            SecureField("Relay pairing code", text: $code)
                                .textInputAutocapitalization(.never)
                                .autocorrectionDisabled()
                                .disabled(relay.busy)
                            if relay.busy {
                                HStack {
                                    ProgressView("Connecting…")
                                    Spacer()
                                    Button("Cancel") { relay.stop() }
                                }
                            } else {
                                Button("Connect") {
                                    connectRelay(code.trimmingCharacters(in: .whitespacesAndNewlines))
                                }.disabled(!PhoneRelay.valid(code.trimmingCharacters(in: .whitespacesAndNewlines)))
                            }
                            if let issue = relay.problem { Text(issue).foregroundStyle(.red) }
                        } header: {
                            Text("Pair over the internet")
                        } footer: {
                            Text("On your computer, open Settings → Devices → Relay and choose Show QR code. Paste the private code here within five minutes.")
                        }
                    }
                    Section {
                        NavigationLink { PhoneAlerts(draft: PhoneAlert()) } label: { Label("Alarms & reminders", systemImage: "alarm") }
                        Button { permissions = true } label: {
                            Label("Permissions", systemImage: "hand.raised")
                        }
                    }
                }
                .sheet(isPresented: $permissions) { PhonePermissions(secure: nil) }
                .sheet(isPresented: $scanning) {
                    PairingScanner { link in
                        scanning = false
                        switch link {
                        case .wifi(let invitation): open(invitation.server, invitation: invitation.invitation)
                        case .relay(let key): connectRelay(key)
                        }
                    }
                }
                .navigationTitle("Reflexio")
                .onAppear { address = lastServer }
            }
        }
    }
}

struct Session: View {
    @ObservedObject var connection: Connection
    let disconnect: () -> Void

    private var serverLabel: some View {
        Label(connection.server.display,
              systemImage: connection.server.secure || connection.server.isRelay ? "lock" : "lock.open")
            .font(.footnote.monospacedDigit())
            .foregroundStyle(.secondary)
    }

    var body: some View {
        Group {
            if let failure = connection.failure {
                ContentUnavailableView {
                    Label("Couldn’t connect", systemImage: "wifi.exclamationmark")
                } description: {
                    VStack(spacing: 12) {
                        Text(failure)
                        if connection.server.isRelay { Text("Request a new relay code on your computer.") }
                        else { Text("Use the same Wi-Fi on both devices. Check that Reflexio is running on your computer and Local Network is on in iPhone Settings.") }
                        serverLabel
                    }
                } actions: {
                    VStack(spacing: 4) {
                        if !connection.server.isRelay {
                            Button("Retry") { connection.connect() }.buttonStyle(.borderedProminent)
                            Button {
                                if let settings = URL(string: UIApplication.openSettingsURLString) {
                                    UIApplication.shared.open(settings)
                                }
                            } label: {
                                Text("Open iPhone Settings").frame(minHeight: 44)
                            }
                        }
                        Button(action: disconnect) {
                            Text("Change server").frame(minHeight: 44)
                        }
                    }
                    .controlSize(.large)
                }
            } else {
                ChatBrowser(connection: connection)
                    .accessibilityHidden(connection.loading)
                    .overlay {
                        if connection.loading {
                            ContentUnavailableView {
                                Label {
                                    Text("Connecting to Reflexio…")
                                } icon: {
                                    Image(systemName: connection.server.isRelay ? "globe" : "wifi")
                                        .foregroundStyle(.tint)
                                        .symbolEffect(.variableColor.iterative, options: .repeating)
                                }
                            } description: {
                                VStack(spacing: 12) {
                                    if !connection.server.isRelay { Text("Make sure your iPhone and computer are on the same Wi-Fi network.") }
                                    serverLabel
                                }
                            } actions: {
                                Button("Cancel", action: disconnect)
                                    .buttonStyle(.bordered)
                                    .controlSize(.large)
                            }
                            .background(Color(.systemBackground))
                        }
                    }
            }
        }
        .navigationBarTitleDisplayMode(.inline)
        .toolbar(connection.ready || connection.loading || connection.failure != nil ? .hidden : .visible, for: .navigationBar)
        .toolbar {
            ToolbarItem(placement: .topBarLeading) {
                Button { connection.confirmDisconnect = true } label: { Label("Disconnect", systemImage: "xmark") }
            }
            ToolbarItem(placement: .principal) {
                Button { connection.notice = connection.server.display } label: {
                    Label(connection.server.display,
                          systemImage: connection.server.secure || connection.server.isRelay ? "lock" : "lock.open")
                        .labelStyle(.titleAndIcon).font(.subheadline).lineLimit(1).minimumScaleFactor(0.75)
                }
                .accessibilityHint("Show full server address")
            }
        }
        .alert("Reflexio", isPresented: Binding(
            get: { connection.notice != nil },
            set: { if !$0 { connection.notice = nil } }
        )) {
            Button("OK", role: .cancel) {}
        } message: {
            Text(connection.notice ?? "")
        }
        .sheet(isPresented: $connection.permissions) { PhonePermissions(secure: connection.server.secure, connection: connection) }
        .sheet(item: $connection.phoneAlert) { draft in
            NavigationStack {
                PhoneAlerts(draft: draft)
                    .toolbar {
                        ToolbarItem(placement: .confirmationAction) {
                            Button("Done") { connection.phoneAlert = nil }
                        }
                    }
            }
        }
        .sheet(isPresented: $connection.importing) { ImportSheet(connection: connection) }
        .confirmationDialog("Disconnect and discard unsent drafts?", isPresented: $connection.confirmDisconnect,
                            titleVisibility: .visible) {
            Button("Disconnect", role: .destructive, action: disconnect)
        }
    }
}
