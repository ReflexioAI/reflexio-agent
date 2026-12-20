import SwiftUI

@main
struct ReflexioApp: App {
    @UIApplicationDelegateAdaptor(PhonePush.self) var push
    var body: some Scene {
        WindowGroup {
#if OWNER_ACCESS
            OwnerHome()
#else
            Home()
#endif
        }
    }
}

struct Home: View {
    @State private var connection: Connection?
    @State private var permissions = false
    @State private var scanning = false

    var body: some View {
        NavigationStack {
            if let connection {
                Session(connection: connection) { self.connection = nil }
            } else {
                VStack(spacing: 20) {
                    Spacer()
                    Image(systemName: "qrcode.viewfinder")
                        .font(.system(size: 64, weight: .light)).accessibilityHidden(true)
                    Text("Connect to Reflexio").font(.title.bold())
                    Text("On your Mac, click the QR icon beside Dashboard or open Settings → Devices.")
                        .foregroundStyle(.secondary)
                    Button("Scan QR code") { scanning = true }
                        .buttonStyle(.borderedProminent).controlSize(.large)
                    Text("Use the same trusted Wi-Fi. HTTP connections are unencrypted.")
                        .font(.footnote).foregroundStyle(.secondary)
                    Spacer()
                }
                .multilineTextAlignment(.center)
                .padding(.horizontal, 32)
                .toolbar {
                    ToolbarItem(placement: .topBarTrailing) {
                        Menu {
                            NavigationLink { PhoneAlerts(draft: PhoneAlert()) } label: {
                                Label("Alarms & reminders", systemImage: "alarm")
                            }
                            Button { permissions = true } label: {
                                Label("Permissions", systemImage: "hand.raised")
                            }
                            Text(verbatim: Connection.buildDescription)
                        } label: { Label("More", systemImage: "ellipsis.circle") }
                    }
                }
                .sheet(isPresented: $permissions) { PhonePermissions(secure: nil) }
                .sheet(isPresented: $scanning) {
                    PairingScanner { link in
                        scanning = false
                        let session = Connection(link.server)
                        session.connect(invitation: link.invitation)
                        connection = session
                    }
                }
            }
        }
    }
}

struct Session: View {
    @Environment(\.scenePhase) private var phase

    private var hideSheet: Bool { connection.server == .owner && phase != .active }

    @ObservedObject var connection: Connection
    @State private var showRemoteDesktop = false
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
                        if connection.server == .owner {
                            Text("Check your internet connection and make sure Reflexio is running on your computer.")
                        } else {
                            Text(failure)
                            Text("Use the same Wi-Fi on both devices. Check that Reflexio is running on your computer and Local Network is on in iPhone Settings.")
                        }
                        serverLabel
                    }
                } actions: {
                    VStack(spacing: 4) {
                        if connection.server == .owner {
                            Button("Try again") { connection.resumeOwner() }.buttonStyle(.borderedProminent)
                        } else {
                            Button("Back to QR setup", action: disconnect).buttonStyle(.borderedProminent)
                        }
                        if connection.server != .owner {
                            Button {
                                if let settings = URL(string: UIApplication.openSettingsURLString) {
                                    UIApplication.shared.open(settings)
                                }
                            } label: {
                                Text("Open iPhone Settings").frame(minHeight: 44)
                            }
                        }
                    }
                    .controlSize(.large)
                }
            } else {
                ChatBrowser(connection: connection)
                    .accessibilityHidden(connection.loading || connection.dictating)
                    .overlay {
                        if connection.dictating { PhoneDictation(connection: connection) }
                    }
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
                                    if connection.server == .owner {
                                        Text("Checking your connection…")
                                    } else {
                                        Text("Make sure your iPhone and computer are on the same Wi-Fi network.")
                                    }
                                    serverLabel
                                }
                            } actions: {
                                Button("Cancel", action: connection.server == .owner ? connection.cancelOwnerConnection : disconnect)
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
                Button(action: disconnect) { Label("Disconnect", systemImage: "xmark") }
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
        .onReceive(connection.remoteDesktopRequested) { showRemoteDesktop = true }
        .alert("Open remote desktop?", isPresented: $showRemoteDesktop) {
            Button("Cancel", role: .cancel) {}
            Button("Run shortcut") {
                guard connection.ready else { return }
                UIApplication.shared.open(Connection.remoteDesktop) { opened in
                    if !opened { connection.notice = "Couldn’t open Shortcuts on this iPhone." }
                }
            }
        } message: {
            Text("First set up “Open Reflexio Host” in Shortcuts to open your trusted remote desktop app. Check the prompt on your computer, then return here. Never enter your computer password in chat.")
        }
        .sheet(isPresented: $connection.permissions) {
            PhonePermissions(secure: connection.server.secure, connection: connection)
                .opacity(hideSheet ? 0 : 1)
                .accessibilityHidden(hideSheet)
        }
        .sheet(item: $connection.phoneAlert) { draft in
            NavigationStack {
                PhoneAlerts(draft: draft)
                    .toolbar {
                        ToolbarItem(placement: .confirmationAction) {
                            Button("Done") { connection.phoneAlert = nil }
                        }
                    }
            }
            .opacity(hideSheet ? 0 : 1)
            .accessibilityHidden(hideSheet)
        }
        .sheet(isPresented: $connection.importing) {
            ImportSheet(connection: connection)
                .opacity(hideSheet ? 0 : 1)
                .accessibilityHidden(hideSheet)
        }
        .confirmationDialog("Disconnect and discard unsent drafts?", isPresented: $connection.confirmDisconnect,
                            titleVisibility: .visible) {
            Button("Disconnect", role: .destructive, action: disconnect)
        }
    }
}
