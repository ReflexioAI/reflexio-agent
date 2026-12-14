import SwiftUI

@main
struct ReflexioApp: App {
    var body: some Scene {
        WindowGroup { Home() }
    }
}

struct Home: View {
    @AppStorage("lastServer") private var lastServer = ""
    @State private var address = ""
    @State private var connection: Connection?
    @State private var permissions = false

    var body: some View {
        NavigationStack {
            if let connection {
                Session(connection: connection) { self.connection = nil }
            } else {
                Form {
                    Section {
                        TextField("https://192.168.1.2:8766", text: $address)
                            .keyboardType(.URL)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .accessibilityLabel("Server address")
                    } header: {
                        Label("Server address", systemImage: "wifi")
                    } footer: {
                        Text("Join the same Wi-Fi as your computer. Paste the HTTPS or Same network address from the service terminal. Enter its six-digit code on the next screen.")
                    }
                    if let server = Server(address) {
                        Section {
                            Button("Connect") {
                                lastServer = server.url.absoluteString
                                let session = Connection(server)
                                session.connect()
                                connection = session
                            }
                        } footer: {
                            if !server.secure {
                                Text("HTTP exposes your code and chat to the network. Use only trusted Wi-Fi. For iPhone imports and microphone recording, use HTTPS.")
                            }
                        }
                    } else if !address.isEmpty {
                        Text("Use the private IPv4 address and port printed by Reflexio.").foregroundStyle(.secondary)
                    }
                    Button { permissions = true } label: {
                        Label("Permissions", systemImage: "hand.raised")
                    }
                }
                .sheet(isPresented: $permissions) { PhonePermissions(secure: nil) }
                .navigationTitle("Reflexio")
                .onAppear { address = lastServer }
            }
        }
    }
}

struct Session: View {
    @ObservedObject var connection: Connection
    let disconnect: () -> Void

    var body: some View {
        Group {
            if let failure = connection.failure {
                ContentUnavailableView {
                    Label("Couldn’t connect", systemImage: "wifi.exclamationmark")
                } description: {
                    Text(failure)
                    Text("Check that Reflexio is running on your computer, both devices are on the same Wi-Fi, and Local Network is enabled for Reflexio.")
                } actions: {
                    Button("Retry") { connection.connect() }.buttonStyle(.borderedProminent)
                    Button("Open iPhone Settings") {
                        if let settings = URL(string: UIApplication.openSettingsURLString) {
                            UIApplication.shared.open(settings)
                        }
                    }
                    Button("Change server", action: disconnect)
                }
            } else {
                ChatBrowser(connection: connection)
                    .overlay {
                        if connection.loading {
                            ZStack {
                                Color(.systemBackground)
                                ProgressView("Connecting to Reflexio…")
                            }
                        }
                    }
            }
        }
        .navigationBarTitleDisplayMode(.inline)
        .toolbar(connection.ready && connection.failure == nil ? .hidden : .visible, for: .navigationBar)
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
        .sheet(isPresented: $connection.permissions) { PhonePermissions(secure: connection.server.secure) }
        .sheet(isPresented: $connection.importing) { ImportSheet(connection: connection) }
        .confirmationDialog("Disconnect and discard unsent drafts?", isPresented: $connection.confirmDisconnect,
                            titleVisibility: .visible) {
            Button("Disconnect", role: .destructive, action: disconnect)
        }
    }
}
