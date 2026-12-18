import SwiftUI
import VisionKit

@main
struct ReflexioApp: App {
    @UIApplicationDelegateAdaptor(PhonePush.self) var push
    var body: some Scene {
        WindowGroup {
            #if DEBUG && targetEnvironment(simulator)
            if ProcessInfo.processInfo.environment["RX_SIM_PROMPT"] != nil {
                NavigationStack { VoiceChat() }
            } else { Home() }
            #else
            Home()
            #endif
        }
    }
}

struct Home: View {
    @AppStorage("lastServer") private var lastServer = ""
    @State private var address = ""
    @State private var connection: Connection?
    @State private var permissions = false
    @State private var scanning = false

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
                Session(connection: connection) { self.connection = nil }
            } else {
                Form {
                    Section {
                        NavigationLink {
                            VoiceChat()
                        } label: {
                            Label("Remote voice chat", systemImage: "waveform")
                        }
                    }
                    if DataScannerViewController.isSupported {
                        Section {
                            Button { scanning = true } label: {
                                Label("Scan QR code", systemImage: "qrcode.viewfinder")
                            }
                        } footer: {
                            Text("On your Mac, open Settings → Devices. Scan only on trusted Wi-Fi. HTTP is unencrypted.")
                        }
                    }
                    Section {
                        TextField("192.168.1.2:8765", text: $address)
                            .keyboardType(.URL)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .accessibilityLabel("Server address")
                    } header: {
                        Label("Server address", systemImage: "wifi")
                    } footer: {
                        Text("Join the same Wi-Fi as your computer. Enter the address from Settings → Devices, then the six-digit code. Include https:// for secure servers.")
                    }
                    let link = URL(string: address).flatMap(PairingLink.init)
                    if let server = link?.server ?? Server(address) {
                        Section {
                            Button("Connect") { open(server, invitation: link?.invitation) }
                        } footer: {
                            if !server.secure {
                                Text("HTTP exposes your code and chat to the network. Use only trusted Wi-Fi. For iPhone imports and microphone recording, use HTTPS.")
                            }
                        }
                    } else if !address.isEmpty {
                        Text("Use the private IPv4 address and port printed by Reflexio.").foregroundStyle(.secondary)
                    }
                    NavigationLink { PhoneAlerts(draft: PhoneAlert()) } label: { Label("Alarms & reminders", systemImage: "alarm") }
                    Button { permissions = true } label: {
                        Label("Permissions", systemImage: "hand.raised")
                    }
                    Section("About Reflexio for iPhone") {
                        Text(verbatim: Connection.buildDescription).font(.footnote).textSelection(.enabled)
                    }
                }
                .sheet(isPresented: $permissions) { PhonePermissions(secure: nil) }
                .sheet(isPresented: $scanning) {
                    PairingScanner { link in
                        scanning = false
                        open(link.server, invitation: link.invitation)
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
        Label(connection.server.url.absoluteString,
              systemImage: connection.server.secure ? "lock" : "lock.open")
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
                        Text("Use the same Wi-Fi on both devices. Check that Reflexio is running on your computer and Local Network is on in iPhone Settings.")
                        serverLabel
                    }
                } actions: {
                    VStack(spacing: 4) {
                        Button("Retry") { connection.connect() }.buttonStyle(.borderedProminent)
                        Button {
                            if let settings = URL(string: UIApplication.openSettingsURLString) {
                                UIApplication.shared.open(settings)
                            }
                        } label: {
                            Text("Open iPhone Settings").frame(minHeight: 44)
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
                                    Image(systemName: "wifi")
                                        .foregroundStyle(.tint)
                                        .symbolEffect(.variableColor.iterative, options: .repeating)
                                }
                            } description: {
                                VStack(spacing: 12) {
                                    Text("Make sure your iPhone and computer are on the same Wi-Fi network.")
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
                Button { connection.notice = connection.server.url.absoluteString } label: {
                    Label(connection.server.url.absoluteString,
                          systemImage: connection.server.secure ? "lock" : "lock.open")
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
