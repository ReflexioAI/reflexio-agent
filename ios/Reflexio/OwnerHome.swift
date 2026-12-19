import LocalAuthentication
import SwiftUI
import WebKit

/// Keep WebKit and drafts alive across a lock. Never expose them in the app switcher.
struct OwnerHome: View {
    @Environment(\.scenePhase) private var phase
    @State private var session: Connection?
    @State private var verification: LAContext?
    @State private var unlocked = false
    @State private var message = ""
    @State private var clearing = false
    @State private var disconnectFailed = false
    @AppStorage("ownerOpened") private var opened = false

    var body: some View {
        ZStack {
            if let session, unlocked, phase != .background {
                NavigationStack { Session(connection: session, disconnect: disconnect) }
                    .opacity(unlocked && phase == .active ? 1 : 0)
                    .allowsHitTesting(unlocked && phase == .active)
                    .accessibilityHidden(!unlocked || phase != .active)
            }
            if phase != .active || !unlocked {
                VStack(spacing: 20) {
                    Text("Reflexio").font(.largeTitle.bold())
                    if phase == .active && verification == nil && !clearing {
                        Button("Unlock Reflexio", action: unlock).buttonStyle(.borderedProminent)
                        if !message.isEmpty { Text(message).foregroundStyle(.secondary) }
                    }
                }
            }
        }
        .alert("Couldn’t confirm disconnection", isPresented: $disconnectFailed) {
            Button("Clear on this iPhone", role: .destructive) {
                if unlocked && phase == .active { clearLocalData() }
            }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("Clearing removes local sign-in data and drafts. If this iPhone is still listed on your Mac, disconnect it in Settings → Devices.")
        }
        .onChange(of: phase, initial: true) { _, current in
            if current != .active { disconnectFailed = false }
            if current == .background {
                session?.importing = false
                session?.phoneAlert = nil
                session?.permissions = false
                session?.confirmDisconnect = false
                session?.notice = nil
                verification?.invalidate()
                verification = nil
                unlocked = false
            } else if current == .active && !unlocked && message.isEmpty {
                unlock()
            }
        }
    }

    private func unlock() {
        guard verification == nil, !clearing else { return }
        // The first connection requires a user-verified WebAuthn assertion.
        guard opened else { showSession(); return }
        let context = LAContext()
        verification = context
        Task { @MainActor in
            let success = (try? await context.evaluatePolicy(.deviceOwnerAuthentication,
                localizedReason: "Unlock your Reflexio agent.")) == true
            guard verification === context else { return }
            verification = nil
            if success { showSession() }
            else { message = String(localized: "Authentication required.") }
        }
    }

    private func showSession() {
        message = ""
        if session == nil {
            let connection = Connection(.owner)
            session = connection
            connection.resumeOwner()
        }
        unlocked = true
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
                disconnectFailed = unlocked && phase == .active
            }
        }
    }

    private func clearLocalData() {
        clearing = true
        session?.browser.stopLoading()
        session = nil
        unlocked = false
        let store = WKWebsiteDataStore.default()
        store.removeData(ofTypes: WKWebsiteDataStore.allWebsiteDataTypes(), modifiedSince: .distantPast) {
            opened = false
            clearing = false
            if phase == .active { showSession() }
        }
    }
}
