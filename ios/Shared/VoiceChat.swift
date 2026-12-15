import SwiftUI
import AVFoundation
import AppIntents

@MainActor private final class VoiceReader: NSObject, ObservableObject, AVSpeechSynthesizerDelegate {
    private let synth = AVSpeechSynthesizer()
    @Published private(set) var reading = false

    func read(_ answer: String) {
        synth.delegate = self
        reading = true
        synth.speak(AVSpeechUtterance(string: answer))
    }

    func stop() {
        synth.stopSpeaking(at: .immediate)
        reading = false
    }

    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didFinish utterance: AVSpeechUtterance) {
        DispatchQueue.main.async { self.reading = false }
    }
}

struct VoiceChat: View {
    @State private var restored = false
    @State private var pairingUnavailable = false
    @State private var setup = ""
    @State private var link: VoiceLink?
    @State private var message = ""
    @State private var answer = ""
    @State private var issue = ""
    @State private var pending: VoiceLink.Turn?
    @State private var waiting = false
    @State private var submission: UUID?
    @State private var expired = false
    @State private var confirmForget = false
    #if os(watchOS)
    @AppStorage("watchPairingPaused") private var pairingPaused = false
    #endif
    @StateObject private var speaker = VoiceReader()
    @AppStorage("voiceReadAloud") private var aloud = false
    @AppStorage("voicePending") private var savedTurn: Data = Data()

    private func restore() {
        #if os(watchOS)
        // Make the public identity available to the installer on upgrades too.
        _ = try? WatchIdentity.load()
        #endif
        defer { restored = true }
        do {
            link = try VoicePairing.read()
            pairingUnavailable = false
            issue = ""
            pending = try? JSONDecoder().decode(VoiceLink.Turn.self, from: savedTurn)
            if let pending { message = link?.draft(for: pending) ?? "" }
        } catch {
            pairingUnavailable = true
            issue = error.localizedDescription
        }
    }

    private func pair() {
        do {
            let candidate = try VoiceLink(setup)
            try VoicePairing.save(setup)
            link = candidate
            if let pending { message = candidate.draft(for: pending) ?? "" }
            setup = ""
            issue = ""
        } catch { issue = error.localizedDescription }
    }

    @MainActor private func submit() async {
        guard let link, !waiting else { return }
        speaker.stop()
        waiting = true
        defer { waiting = false }
        issue = ""
        do {
            let turn = try pending ?? link.request(message)
            savedTurn = try JSONEncoder().encode(turn)
            pending = turn
            let response = try await link.reply(to: turn)
            try Task.checkCancellation()
            answer = response
            pending = nil
            savedTurn = Data()
            message = ""
            if aloud { speaker.read(answer) }
        } catch VoiceLink.Failure.host(let error) {
            guard !Task.isCancelled else { return }
            pending = nil
            savedTurn = Data()
            issue = error
        } catch {
            guard !Task.isCancelled else { return }
            issue = error.localizedDescription
        }
    }

    var body: some View {
        List {
            if !issue.isEmpty { Text(issue).foregroundStyle(.orange) }
            if let link {
                if waiting {
                    ProgressView("Waiting for Mac…")
                } else if pending != nil {
                    if expired {
                        Text(VoiceLink.Failure.expired.localizedDescription)
                    } else if message.isEmpty {
                        Text("Couldn’t restore this message. Check the chat on your Mac.")
                    } else {
                        Text(message)
                        Button("Retry delivery") { submission = UUID() }
                    }
                    Button("Dismiss request") {
                        pending = nil
                        savedTurn = Data()
                        message = ""
                        issue = ""
                    }
                    Text("Dismissing won’t stop work on your Mac.").font(.footnote)
                } else {
                    if !answer.isEmpty {
                        Text(answer)
                        if speaker.reading {
                            Button("Stop reading", systemImage: "stop.fill") { speaker.stop() }
                        } else {
                            Button("Read aloud", systemImage: "speaker.wave.2") { speaker.read(answer) }
                        }
                    }
                    TextField("Dictate or type", text: $message)
                    Button("Send", systemImage: "arrow.up.circle.fill") { submission = UUID() }
                        .disabled(message.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
                Section {
                    Toggle("Speak replies", isOn: $aloud)
                    Text("Uses the current audio output, including the speaker.").font(.footnote)
                    Text(link.origin.host ?? "").font(.footnote)
                    Button("Forget this Mac", role: .destructive) { confirmForget = true }.disabled(waiting)
                }
            } else if !restored {
                ProgressView("Checking pairing…")
            } else if pairingUnavailable {
                Button("Retry loading pairing") { restore() }
            } else {
                #if os(watchOS)
                PairWatch(paused: $pairingPaused) { value in
                    setup = value
                    pair()
                    return link != nil
                }
                #else
                Section {
                    SecureField("Setup text", text: $setup)
                    Button("Pair Mac") { pair() }.disabled(setup.isEmpty)
                } footer: {
                    Text("Enter the private setup text from Reflexio’s remote command. Use a separate pairing for each device.")
                }
                #endif
            }
        }
        .navigationTitle("Reflexio")
        .task(id: submission) {
            guard submission != nil else { return }
            defer { submission = nil }
            await submit()
        }
        .task(id: pending?.sent) {
            expired = false
            guard let turn = pending else { return }
            if turn.remaining > 0 {
                try? await Task.sleep(for: .seconds(turn.remaining))
            }
            guard !Task.isCancelled else { return }
            expired = true
            submission = nil
            waiting = false
            issue = ""
        }
        .onDisappear { speaker.stop() }
        .confirmationDialog("Forget this Mac?", isPresented: $confirmForget) {
            Button("Forget", role: .destructive) {
                do {
                    try VoicePairing.save(nil)
                    #if os(watchOS)
                    pairingPaused = true
                    #endif
                    speaker.stop()
                    link = nil
                    answer = ""
                    message = ""
                    issue = ""
                    savedTurn = Data()
                    pending = nil
                } catch { issue = error.localizedDescription }
            }
        }
        .task {
            restore()
            #if DEBUG && targetEnvironment(simulator)
            if let input = ProcessInfo.processInfo.environment["RX_SIM_PROMPT"] {
                if link == nil, let value = ProcessInfo.processInfo.environment["RX_SIM_SETUP"] {
                    setup = value
                    pair()
                }
                if ProcessInfo.processInfo.environment["RX_SIM_INTENT"] == "1" {
                    let intent = AskReflexio()
                    intent.message = input
                    do {
                        _ = try await intent.perform()
                        answer = "Shortcut completed"
                    } catch { issue = error.localizedDescription }
                    return
                }
                aloud = ProcessInfo.processInfo.environment["RX_SIM_SPEAK"] == "1"
                if pending == nil { message = input }
                submission = UUID()
            }
            #endif
        }
    }
}

struct AskReflexio: AppIntent {
    static var title: LocalizedStringResource = "Ask Reflexio"
    static var authenticationPolicy: IntentAuthenticationPolicy = .requiresAuthentication
    @Parameter(title: "Message", requestValueDialog: "What would you like to ask?")
    var message: String

    func perform() async throws -> some IntentResult & ProvidesDialog {
        guard let link = try VoicePairing.read() else {
            return .result(dialog: "Pair your Mac in Reflexio first.")
        }
        let answer = try await link.reply(to: link.request(message))
        return .result(dialog: "\(answer)")
    }
}

struct VoiceShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(intent: AskReflexio(), phrases: ["Ask \(.applicationName)"], shortTitle: "Ask Reflexio", systemImageName: "waveform")
    }
}

#if os(watchOS)
private struct PairWatch: View {
    @Binding var paused: Bool
    let connected: (String) -> Bool
    private static func newInvite() -> WatchInvite {
        if let origin = Bundle.main.object(forInfoDictionaryKey: "ReflexioRelay") as? String,
           let url = URL(string: origin), url.scheme == "https", url.host != nil {
            return WatchInvite(origin: url)
        }
        return WatchInvite()
    }

    @State private var invite = Self.newInvite()
    @State private var approval: WatchInvite.Approval?
    @State private var approved = false
    @State private var error = ""
    @State private var attempt = UUID()

    private func number(_ digits: String) -> some View {
        Text("\(digits.prefix(3)) \(digits.suffix(3))")
            .font(.title2.monospacedDigit().bold())
            .minimumScaleFactor(0.7)
            .lineLimit(1)
    }

    var body: some View {
        VStack(spacing: 5) {
            if paused {
                Button("Pair Mac") { reset() }
                    .buttonStyle(.borderedProminent)
                    .tint(.blue)
            } else if !error.isEmpty {
                Text(error).font(.footnote)
                Button("Try again") { reset() }
                    .buttonStyle(.bordered)
            } else if approved {
                ProgressView("Pairing…")
            } else {
                if let approval {
                    Text("Same number on Mac?").font(.footnote)
                    number(approval.match)
                    Button("Pair") { approved = true }
                        .buttonStyle(.borderedProminent)
                        .tint(.blue)
                } else {
                    ProgressView("Looking for Mac…")
                    Text("Click the Watch icon in Reflexio on your Mac.").font(.footnote)
                }
                if !invite.code.isEmpty {
                    Button("Cancel", role: .cancel) {
                        let old = invite
                        pause()
                        Task { await old.cancel() }
                    }
                    .buttonStyle(.plain)
                    .frame(minHeight: 32)
                }
            }
        }
        .frame(maxWidth: .infinity)
        .multilineTextAlignment(.center)
        .listRowBackground(Color.clear)
        .task(id: attempt) {
            guard !paused, error.isEmpty else { return }
            do {
                var current = invite
                if current.code.isEmpty {
                    try await current.open(identity: WatchIdentity.load())
                    invite = current
                }
                while Date() < current.deadline {
                    try await Task.sleep(for: .seconds(2))
                    if !approved {
                        try await current.poll()
                        invite = current
                        if !current.peer.isEmpty && approval == nil {
                            approval = try current.approval()
                        }
                    } else if let approval, try await current.accepted(approval) {
                        if !connected(approval.setup) { error = "Couldn’t save pairing. Unpair on Mac and retry." }
                        return
                    }
                }
                throw WatchInvite.Failure.expired
            } catch {
                guard !Task.isCancelled else { return }
                if error as? WatchInvite.Failure == .expired {
                    pause()
                } else {
                    self.error = "Can’t pair. Check your connection."
                }
            }
        }
    }

    private func pause() {
        paused = true
        approval = nil
        approved = false
        attempt = UUID()
    }

    private func reset() {
        paused = false
        invite = Self.newInvite()
        approval = nil
        approved = false
        error = ""
        attempt = UUID()
    }
}
#endif
