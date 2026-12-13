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
                                connection = Connection(server)
                            }
                        } footer: {
                            if !server.secure {
                                Text("HTTP exposes your code and chat to the network. Use only trusted Wi-Fi. For iPhone imports and microphone recording, use HTTPS.")
                            }
                        }
                    } else if !address.isEmpty {
                        Text("Use the private IPv4 address and port printed by Reflexio.").foregroundStyle(.secondary)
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
    @State private var importing = false

    var body: some View {
        Group {
            if let failure = connection.failure {
                ContentUnavailableView {
                    Label("Couldn’t connect", systemImage: "wifi.exclamationmark")
                } description: {
                    Text(failure)
                    Text("Check Wi-Fi, Local Network access and the server address.")
                } actions: {
                    Button("Retry") { connection.connect() }
                }
            } else {
                ChatBrowser(connection: connection)
                    .overlay(alignment: .top) {
                        if connection.loading { ProgressView().padding() }
                    }
            }
        }
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarLeading) {
                Button { connection.confirmDisconnect = true } label: { Label("Disconnect", systemImage: "xmark") }
            }
            ToolbarItem(placement: .principal) {
                Label(connection.server.url.host ?? "Reflexio",
                      systemImage: connection.server.secure ? "lock" : "lock.open")
                    .font(.subheadline).lineLimit(1)
            }
            if connection.ready && connection.server.secure && connection.failure == nil {
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        Task {
                            do {
                                try await connection.prepareAttachment()
                                importing = true
                            } catch {
                                connection.notice = error.localizedDescription
                            }
                        }
                    } label: {
                        Label("From iPhone", systemImage: "plus.circle")
                    }
                }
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
        .sheet(isPresented: $importing) { ImportSheet(connection: connection) }
        .confirmationDialog("Disconnect and discard unsent drafts?", isPresented: $connection.confirmDisconnect,
                            titleVisibility: .visible) {
            Button("Disconnect", role: .destructive, action: disconnect)
        }
    }
}
