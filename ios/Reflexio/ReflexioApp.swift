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

/// The privacy cover and connection states share one fixed wordmark.
struct LaunchSurface<Content: View>: View {
    @ViewBuilder var content: () -> Content

    var body: some View {
        GeometryReader { area in
            ScrollView {
                VStack(spacing: 14) {
                    Text("Reflexio").font(.largeTitle.bold()).accessibilityAddTraits(.isHeader)
                    content()
                }
                .multilineTextAlignment(.center)
                .frame(maxWidth: .infinity)
                .padding(.horizontal, 28)
                .padding(.top, max(16, area.size.height / 2 - 21))
                .padding(.bottom, 20)
            }
            .scrollBounceBehavior(.basedOnSize)
        }
        .background(Color(.systemBackground).ignoresSafeArea())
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
                LaunchSurface {
                    Text("On the computer running Reflexio, open Settings → Devices to find the QR code.")
                        .foregroundStyle(.secondary)
                    Button("Scan QR code") { scanning = true }
                        .buttonStyle(.borderedProminent).controlSize(.large)
                    Text("Use the same trusted Wi-Fi. HTTP connections are unencrypted.")
                        .font(.footnote).foregroundStyle(.secondary)
                }
                .toolbar(.hidden, for: .navigationBar)
                .overlay(alignment: .topTrailing) {
                    Menu {
                        NavigationLink { PhoneAlerts(draft: PhoneAlert()) } label: {
                            Label("Alarms & reminders", systemImage: "alarm")
                        }
                        Button { permissions = true } label: {
                            Label("Permissions", systemImage: "hand.raised")
                        }
                        Text(verbatim: Connection.buildDescription)
                    } label: { Label("More", systemImage: "ellipsis.circle") }
                    .labelStyle(.iconOnly)
                    .frame(width: 44, height: 44)
                    .padding(.trailing, 12)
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
    let disconnect: () -> Void

    @EnvironmentObject private var push: PhonePush
    @State private var showCancel = false

    var body: some View {
        Group {
            if let failure = connection.failure {
                LaunchSurface {
                    if connection.recovering {
                        if connection.offline {
                            Label("Waiting for internet…", systemImage: "wifi.slash")
                        } else {
                            ProgressView("Reconnecting…")
                            Button("Try again") { connection.resumeOwner() }
                        }
                        Button("Cancel", action: connection.cancelOwnerConnection)
                    } else if connection.server == .owner {
                        Text(failure).foregroundStyle(.secondary)
                        Button("Try again") { connection.resumeOwner() }.buttonStyle(.borderedProminent)
                    } else {
                        Text(failure).foregroundStyle(.secondary)
                        Text("Use the same Wi-Fi on both devices. Check that Reflexio is running on your computer and Local Network is on in iPhone Settings.")
                            .font(.footnote).foregroundStyle(.secondary)
                        Button("Back to QR setup", action: disconnect).buttonStyle(.borderedProminent)
                        Button("Open iPhone Settings") {
                            if let settings = URL(string: UIApplication.openSettingsURLString) {
                                UIApplication.shared.open(settings)
                            }
                        }
                    }
                }
                .controlSize(.large)
            } else {
                ChatBrowser(connection: connection)
                    .allowsHitTesting(!connection.loading)
                    .accessibilityHidden(connection.loading || connection.dictating)
                    .overlay {
                        if connection.dictating { PhoneDictation(connection: connection) }
                    }
                    .overlay {
                        if connection.loading {
                            LaunchSurface {
                                if connection.recovering {
                                    ProgressView("Reconnecting…")
                                } else {
                                    Text("Connecting…").foregroundStyle(.secondary)
                                }
                                if showCancel {
                                    Button("Cancel", action: connection.server == .owner ? connection.cancelOwnerConnection : disconnect)
                                        .controlSize(.large)
                                }
                            }
                            .task {
                                showCancel = false
                                try? await Task.sleep(for: .seconds(3))
                                if !Task.isCancelled { showCancel = true }
                            }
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
        .task(id: connection.ownerChatReady && phase == .active) {
            guard connection.ownerChatReady, phase == .active else { return }
            await connection.refreshAssistanceToken { try await push.register(prompt: false) }
        }
        .task(id: push.reviewRequested && connection.ownerChatReady && phase == .active) {
            guard push.reviewRequested, phase == .active, connection.ownerChatReady else { return }
            if await connection.openAssistance() { push.reviewRequested = false }
        }
        .sheet(isPresented: $connection.permissions) {
            PhonePermissions(secure: connection.server.secure, connection: connection)
                .opacity(hideSheet ? 0 : 1)
                .accessibilityHidden(hideSheet)
        }
        .onChange(of: phase) { _, state in
            if state == .active && connection.ready { Task { await connection.flushAlerts() } }
        }
        .sheet(item: $connection.phoneAlert) { draft in
            NavigationStack {
                PhoneAlerts(draft: draft, connection: connection)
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
