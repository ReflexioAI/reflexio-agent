import SwiftUI
import WebKit

/// Keep WebKit and drafts alive across app switches. Never expose them in the app switcher.
struct OwnerHome: View {
    @Environment(\.scenePhase) private var phase
    @State private var session: Connection?
    @State private var clearing = false
    @State private var removalFailed = false
    @State private var disconnectFailed = false

    var body: some View {
        ZStack {
            if let session, !clearing, phase != .background {
                NavigationStack { Session(connection: session, disconnect: disconnect) }
                    .opacity(phase == .active ? 1 : 0)
                    .allowsHitTesting(phase == .active)
                    .accessibilityHidden(phase != .active)
            }
            if clearing && phase == .active {
                LaunchSurface { Text("Disconnecting…").foregroundStyle(.secondary) }
            } else if phase != .active || session == nil {
                LaunchSurface { EmptyView() }
            }
        }
        .alert("Couldn’t confirm disconnection", isPresented: $disconnectFailed) {
            Button("Clear on this iPhone", role: .destructive) {
                if phase == .active { clearLocalData() }
            }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("Clearing removes local sign-in data and drafts. To revoke access, disconnect this iPhone in Settings → Devices on the computer running Reflexio.")
        }
        .alert("Couldn’t remove the saved Mac password", isPresented: $removalFailed) {
            Button("Retry") {
                Task { @MainActor in removalFailed = !MacPassword().forget() }
            }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("This iPhone disconnected. The password may still be in its Keychain.")
        }
        .onChange(of: phase, initial: true) { _, current in
            session?.setForeground(current == .active)
            if current != .active { disconnectFailed = false }
            if current == .background {
                session?.dictating = false
                session?.importing = false
                session?.phoneAlert = nil
                session?.permissions = false
                session?.confirmDisconnect = false
                session?.notice = nil
            } else if current == .active {
                showSession()
            }
        }
    }

    private func showSession() {
        // Only a cold start or completed disconnect needs a new WebKit session.
        guard !clearing, session == nil else { return }
        let connection = Connection(.owner)
        session = connection
        connection.setForeground(true)
        connection.observeNetwork()
        connection.resumeOwner()
    }

    private func disconnect() {
        guard let session, !clearing else { return }
        clearing = true
        Task { @MainActor in
            do {
                _ = try await session.browser.callAsyncJavaScript(
                    "await post('/owner/disconnect', {}); return true;",
                    arguments: [:], in: nil, contentWorld: .page)
                clearLocalData()
            } catch {
                clearing = false
                disconnectFailed = phase == .active
            }
        }
    }

    private func clearLocalData() {
        clearing = true
        session?.setForeground(false)
        session?.macLogin.close()
        let removed = MacPassword().forget()
        session?.browser.stopLoading()
        session = nil
        let store = WKWebsiteDataStore.default()
        store.removeData(ofTypes: WKWebsiteDataStore.allWebsiteDataTypes(), modifiedSince: .distantPast) {
            clearing = false
            removalFailed = !removed
            if phase == .active { showSession() }
        }
    }
}
