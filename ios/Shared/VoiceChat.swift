import SwiftUI
import AVFoundation
import AppIntents
#if os(watchOS)
import WatchKit
import NaturalLanguage
#endif

// Never let a manual play change where future replies may be spoken.
enum ReplyOutput {
    case once(String?)
    case automatic(String)

    func accepts(_ uid: String, saved: String) -> Bool {
        switch self {
        case .once(let initial):
            // An idle Watch can report Speaker until Bluetooth starts rendering.
            // Only permit that handoff to the user's explicitly saved output.
            return uid == initial || (initial == "local:watch" && !saved.isEmpty && uid == saved)
        case .automatic(let target): return !target.isEmpty && uid == target && target == saved
        }
    }
}

@MainActor final class VoiceReader: NSObject, ObservableObject, AVSpeechSynthesizerDelegate {
    private let synth: AVSpeechSynthesizer
    @Published private var current: AVSpeechUtterance?
    @Published private var player: AVAudioPlayer?
    var reading: Bool { current != nil || player != nil }

    init(synth: AVSpeechSynthesizer = AVSpeechSynthesizer()) {
        self.synth = synth
        super.init()
        synth.delegate = self
    }

    #if os(watchOS)
    private let session = AVAudioSession.sharedInstance()
    @Published private(set) var preparing = false
    @Published var problem = ""
    private var playbackUID: String?
    private var active = false
    private var probe: AVAudioPlayer?
    private var loading: Task<Void, Never>?
    private var clip: Data?
    private var speech: VoiceLink.Speech?

    func useSpeech(_ source: VoiceLink.Speech?) {
        speech = source
        clip = nil
    }
    private var generation = UUID()
    @AppStorage("watchSpokenOutput") var allowed = ""
    @AppStorage("watchSpokenName") var savedName = ""

    @Published private(set) var destination: VoiceCapture.Output?

    func refreshOutput() {
        destination = VoiceCapture.output
    }

    // watchOS can report Speaker until the first audio frames reach Bluetooth.
    // Start with silence so no reply content leaves before the output check.
    private func activateOutput() throws {
        try session.setCategory(.playback, mode: .default, options: [.mixWithOthers])
        try session.setActive(true)
        active = true
        // 100 ms of unsigned 8-bit mono PCM at 8 kHz.
        var wave = Data("RIFF".utf8)
        func append(_ n: UInt32) {
            withUnsafeBytes(of: n.littleEndian) { wave.append(contentsOf: $0) }
        }
        append(836)
        wave.append(contentsOf: "WAVEfmt ".utf8)
        append(16)
        append(0x00010001)
        append(8000)
        append(8000)
        append(0x00080001)
        wave.append(contentsOf: "data".utf8)
        append(800)
        wave.append(Data(repeating: 128, count: 800))
        let player = try AVAudioPlayer(data: wave)
        player.numberOfLoops = -1
        guard player.play() else { throw VoiceLink.Failure.invalid }
        probe = player
    }

    func inspectOutput() async {
        guard !reading, !preparing else { return }
        let id = generation
        preparing = true
        do {
            try activateOutput()
            for _ in 0..<24 {
                try await Task.sleep(for: .milliseconds(125))
                guard id == generation else { return }
                if let route = VoiceCapture.output, route.uid != "local:watch" { break }
            }
        } catch {
            guard id == generation else { return }
            stop()
            destination = nil
            return
        }
        refreshOutput()
        // Keep rendering while settings is visible. Otherwise watchOS can
        // revert to Speaker before the user touches the switch.
        preparing = false
    }

    func prepare(_ text: String, automatic: Bool = false) {
        guard !preparing, !reading else { return }
        problem = ""
        if automatic && allowed.isEmpty { return }
        let initial = VoiceCapture.output?.uid
        guard automatic || initial != nil else {
            problem = "Choose an output in Control Center → AirPlay."
            return
        }
        let target: ReplyOutput = automatic ? .automatic(allowed) : .once(initial)
        preparing = true
        let id = generation
        loading = Task {
            guard id == generation else { return }
            defer {
                if automatic && !reading && !problem.isEmpty {
                    WKInterfaceDevice.current().play(.success)
                }
            }
            do {
                try activateOutput()
                for step in 0..<32 {
                    try await Task.sleep(for: .milliseconds(125))
                    guard id == generation else { return }
                    if let route = VoiceCapture.output,
                       route.uid != "local:watch" || step >= 23,
                       target.accepts(route.uid, saved: allowed) { break }
                }
                refreshOutput()
                guard let route = VoiceCapture.output, target.accepts(route.uid, saved: allowed) else {
                    stop()
                    if automatic {
                        problem = savedName.isEmpty ? "Saved output unavailable." : savedName + " unavailable. Reply muted."
                    } else {
                        problem = "Check your output in Control Center → AirPlay."
                    }
                    return
                }
                if let speech, clip == nil {
                    let data = try? await speech.load()
                    guard id == generation else { return }
                    clip = data
                    self.speech = nil
                }
                guard VoiceCapture.output?.uid == route.uid else {
                    stop()
                    problem = "Audio output changed. Tap Play reply to retry."
                    return
                }
                if route.uid != "local:watch" {
                    // Only request long-form playback after confirming the selected
                    // external device. Revalidate it after asynchronous activation.
                    try session.setCategory(.playback, mode: .default, policy: .longFormAudio, options: [])
                    guard try await session.activate() else { throw VoiceLink.Failure.invalid }
                    guard id == generation else { return }
                }
                preparing = false
                playbackUID = route.uid
                if let clip, let audio = try? AVAudioPlayer(data: clip),
                   audio.prepareToPlay(), VoiceCapture.output?.uid == route.uid {
                    audio.delegate = self
                    if audio.play() {
                        player = audio
                        probe?.stop()
                        probe = nil
                        return
                    }
                }
                read(String(text.prefix(420)))
            } catch {
                guard id == generation else { return }
                stop()
                problem = "Audio couldn’t start. Tap Play reply to retry."
            }
        }
    }

    func useCurrentOutput(_ displayedUID: String) {
        guard let route = VoiceCapture.output, route.uid == displayedUID else {
            refreshOutput()
            return
        }
        allowed = route.uid
        savedName = route.portName
        objectWillChange.send()
    }

    func disable() {
        objectWillChange.send()
        allowed = ""
        savedName = ""
        stop()
    }

    func routeChanged() {
        // A queued removal can describe the earlier microphone route.
        // Only the live output determines whether speech can continue.
        refreshOutput()
        if reading && destination?.uid != playbackUID {
            stop()
            problem = "Playback stopped. Audio output changed."
        }
    }

    private static func replyVoice(for text: String) -> AVSpeechSynthesisVoice? {
        let system = AVSpeechSynthesisVoice.currentLanguageCode()
        let recognizer = NLLanguageRecognizer()
        recognizer.processString(text)
        let language = recognizer.languageHypotheses(withMaximum: 1).first.flatMap {
            $0.value >= 0.75 ? $0.key.rawValue : nil
        }
        let locale = language.flatMap { code in
            Locale.preferredLanguages.first { $0 == code || $0.hasPrefix(code + "-") } ?? code
        } ?? system
        guard let preferred = AVSpeechSynthesisVoice(language: locale) else { return nil }
        return AVSpeechSynthesisVoice.speechVoices().filter {
            $0.language == preferred.language && $0.quality.rawValue > preferred.quality.rawValue &&
                !$0.voiceTraits.contains(.isNoveltyVoice) && !$0.voiceTraits.contains(.isPersonalVoice)
        }.max { $0.quality.rawValue < $1.quality.rawValue } ?? preferred
    }
    #endif

    func read(_ answer: String) {
        #if os(watchOS)
        synth.usesApplicationAudioSession = true
        #endif
        guard !reading else { return }
        let utterance = AVSpeechUtterance(string: answer)
        #if os(watchOS)
        utterance.voice = Self.replyVoice(for: answer)
        guard let playbackUID, VoiceCapture.output?.uid == playbackUID else {
            stop()
            problem = "Audio output changed. Tap Play reply to retry."
            return
        }
        #endif
        current = utterance
        synth.speak(utterance)
        #if os(watchOS)
        probe?.stop()
        probe = nil
        #endif
    }

    func stop() {
        if current != nil { synth.stopSpeaking(at: .immediate) }
        player?.stop()
        resetPlayback()
    }

    private func resetPlayback() {
        current = nil
        player = nil
        #if os(watchOS)
        loading?.cancel()
        loading = nil
        generation = UUID()
        preparing = false
        playbackUID = nil
        probe?.stop()
        probe = nil
        if active { try? session.setActive(false); active = false }
        #endif
    }

    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didFinish utterance: AVSpeechUtterance) {
        completed(utterance)
    }

    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didCancel utterance: AVSpeechUtterance) {
        completed(utterance, cancelled: true)
    }

    // Retain the reference until the main queue compares identity. No speech
    // properties cross threads, and the address cannot be reused meanwhile.
    private struct Completion: @unchecked Sendable {
        let utterance: AVSpeechUtterance
    }

    private nonisolated func completed(_ utterance: AVSpeechUtterance, cancelled: Bool = false) {
        // isSpeaking can lag the delegate. Ignore callbacks from an earlier play.
        let completion = Completion(utterance: utterance)
        DispatchQueue.main.async {
            guard self.current === completion.utterance else { return }
            self.resetPlayback()
            #if os(watchOS)
            if cancelled {
                self.problem = "Speech interrupted. Tap Play reply to retry."
            }
            #endif
        }
    }
}

#if os(watchOS)
extension VoiceReader: AVAudioPlayerDelegate {
    private struct FinishedPlayer: @unchecked Sendable {
        let player: AVAudioPlayer
    }

    nonisolated func audioPlayerDidFinishPlaying(_ player: AVAudioPlayer, successfully flag: Bool) {
        let finished = FinishedPlayer(player: player)
        DispatchQueue.main.async {
            guard self.player === finished.player else { return }
            self.resetPlayback()
            if !flag { self.problem = "Audio interrupted. Tap Play reply to retry." }
        }
    }

    nonisolated func audioPlayerDecodeErrorDidOccur(_ player: AVAudioPlayer, error: Error?) {
        audioPlayerDidFinishPlaying(player, successfully: false)
    }
}

private struct WatchAudioSettings: View {
    @AppStorage("sendAfterPause") private var sendAfterPause = false
    @Environment(\.scenePhase) private var phase
    @ObservedObject var speaker: VoiceReader
    let forget: () -> Void
    @State private var confirmForget = false

    var body: some View {
        List {
            let route = speaker.destination
            Toggle(isOn: Binding(
                get: { route?.uid == speaker.allowed },
                set: { enabled in
                    guard let route else { return }
                    if enabled { speaker.useCurrentOutput(route.uid) }
                    else if route.uid == speaker.allowed { speaker.disable() }
                }
            )) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Speak replies")
                    Text(speaker.preparing ? "Connecting…" : route?.portName ?? "No active output")
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                }
            }
            .disabled(route == nil || speaker.preparing)
            if !speaker.preparing && !speaker.allowed.isEmpty && route?.uid != speaker.allowed {
                Button(speaker.savedName.isEmpty ? "Clear saved output" : "Turn off for " + speaker.savedName) {
                    speaker.disable()
                }
            }
            Toggle("Send after pause", isOn: $sendAfterPause)
            Text("After you tap to talk, two quiet seconds send your message.").font(.footnote)
            Section("About Reflexio") {
                if let info = Bundle.main.infoDictionary,
                   let version = info["CFBundleShortVersionString"] as? String,
                   let build = info["CFBundleVersion"] as? String,
                   let revision = info["ReflexioRevision"] as? String {
                    VStack(alignment: .leading) {
                        Text(verbatim: "\(version) (\(build))")
                        Text(verbatim: String(revision.prefix(12))).foregroundStyle(.secondary)
                    }.font(.footnote)
                }
            }
            Button("Forget this Mac", role: .destructive) { confirmForget = true }
                .confirmationDialog("Forget this Mac?", isPresented: $confirmForget) {
                    Button("Forget", role: .destructive) { forget() }
                }
        }
        .navigationTitle("Settings")
        .task(id: phase) {
            if phase == .active {
                await speaker.inspectOutput()
            } else {
                speaker.stop()
            }
        }
        .onDisappear { speaker.stop() }
    }
}

private struct WatchAudioButton: View {
    @ObservedObject var speaker: VoiceReader
    let text: String

    var body: some View {
        if speaker.preparing {
            Button("Cancel audio", systemImage: "xmark") { speaker.stop() }
        } else if speaker.reading {
            Button("Stop audio", systemImage: "stop.fill") { speaker.stop() }
        } else {
            Button("Play reply", systemImage: "speaker.wave.2") {
                speaker.prepare(text)
            }
        }
        if !speaker.problem.isEmpty { Text(speaker.problem).font(.footnote) }
    }
}
#endif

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
    @State private var delivery = VoiceLink.Delivery.sending

    @ViewBuilder private var deliveryStatus: some View {
        switch delivery {
        case .sending: Label("Sending…", systemImage: "arrow.up.circle")
        case .waiting: Label("Waiting for reply…", systemImage: "clock")
        case .retrying: Label("Reconnecting…", systemImage: "arrow.triangle.2.circlepath")
        case .receiving: Label("Receiving…", systemImage: "arrow.down.circle")
        }
    }
    @State private var expired = false
    #if !os(watchOS)
    @State private var confirmForget = false
    #endif
    #if os(watchOS)
    @StateObject private var capture = VoiceCapture()
    @State private var faceTalk = WatchTalk()
    @State private var showingSettings = false
    @State private var chatVisible = false

    private func startTalking() {
        issue = ""
        speaker.stop()
        capture.begin()
    }

    private func handleFaceTap() {
        guard faceTalk.consume(
            active: phase == .active && chatVisible && !showingSettings,
            restored: restored,
            ready: link != nil && !pairingUnavailable && pending == nil &&
                submission == nil && !waiting && !capture.busy
        ) else { return }
        startTalking()
    }

    @Environment(\.scenePhase) private var phase
    private var packetFile: URL {
        URL.applicationSupportDirectory.appending(path: "pending-voice")
    }

    private func sendRecording() {
        guard let link, capture.recording, pending == nil else { return }
        do {
            pending = try link.recording(capture.finish())
            submission = UUID()
        } catch {
            issue = "No recording. Tap and speak again."
        }
    }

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
            // A missing item must never open a relay invitation by itself.
            if link == nil && (!restored || pairingUnavailable) { pairingPaused = true }
            pairingUnavailable = false
            issue = ""
            #if os(watchOS)
            let stored = (try? Data(contentsOf: packetFile)) ?? savedTurn
            #else
            let stored = savedTurn
            #endif
            pending = try? JSONDecoder().decode(VoiceLink.Turn.self, from: stored)
            if let pending, let link {
                guard link.owns(pending) else {
                    return
                }
                message = link.draft(for: pending) ?? ""
                resumeDelivery()
            }
        } catch {
            pairingUnavailable = true
            issue = error.localizedDescription
        }
    }

    private func resumeDelivery() {
        guard phase == .active, let pending, pending.remaining > 0,
              submission == nil, !waiting, link?.owns(pending) == true else { return }
        submission = UUID()
    }

    private func forget() {
        do {
            try VoicePairing.save(nil)
            #if os(watchOS)
            pairingPaused = true
            showingSettings = false
            faceTalk = WatchTalk()
            speaker.disable()
            speaker.useSpeech(nil)
            #endif
            speaker.stop()
            link = nil
            answer = ""
            message = ""
            issue = ""
            clearTurn()
        } catch { issue = error.localizedDescription }
    }

    private func clearTurn() {
        pending = nil
        savedTurn = Data()
        #if os(watchOS)
        try? FileManager.default.removeItem(at: packetFile)
        #endif
    }

    private func pair() {
        do {
            let candidate = try VoiceLink(setup)
            try VoicePairing.save(setup)
            link = candidate
            resumeDelivery()
            setup = ""
            issue = ""
        } catch { issue = error.localizedDescription }
    }

    @MainActor private func submit() async {
        guard let link, !waiting else { return }
        speaker.stop()
        delivery = .sending
        waiting = true
        defer { waiting = false }
        issue = ""
        do {
            let turn = try pending ?? link.request(message)
            guard link.owns(turn), turn.remaining > 0 else { throw VoiceLink.Failure.expired }
            #if os(watchOS)
            try FileManager.default.createDirectory(at: .applicationSupportDirectory, withIntermediateDirectories: true)
            try JSONEncoder().encode(turn).write(to: packetFile, options: [.atomic, .completeFileProtection])
            #else
            savedTurn = try JSONEncoder().encode(turn)
            #endif
            pending = turn
            let requestID = submission
            let response = try await link.answer(to: turn) { state in
                guard submission == requestID, waiting, pending != nil else { return }
                delivery = state
            }
            try Task.checkCancellation()
            guard submission == requestID else { return }
            answer = response.text
            clearTurn()
            message = ""
            #if os(watchOS)
            speaker.useSpeech(response.speech)
            if speaker.allowed.isEmpty {
                WKInterfaceDevice.current().play(.success)
            } else {
                speaker.prepare(answer, automatic: true)
            }
            #else
            if aloud { speaker.read(answer) }
            #endif
        } catch VoiceLink.Failure.host(let error) {
            guard !Task.isCancelled else { return }
            clearTurn()
            issue = error
        } catch {
            guard !Task.isCancelled else { return }
            issue = error.localizedDescription
        }
    }

    var body: some View {
        List {
            if !issue.isEmpty {
                Label(issue, systemImage: "exclamationmark.triangle").foregroundStyle(.orange)
            }
            if let link {
                #if os(watchOS)
                if waiting {
                    deliveryStatus
                    Button("Dismiss") {
                        submission = nil
                        clearTurn()
                        issue = ""
                    }
                    Text("Dismissing won’t stop work on your Mac.").font(.footnote)
                } else if pending != nil {
                    if let pending, !link.owns(pending) {
                        Text("This recording belongs to another pairing.")
                    } else if expired {
                        Text(VoiceLink.Failure.expired.localizedDescription)
                    } else {
                        Button("Retry delivery", systemImage: "arrow.clockwise") { submission = UUID() }
                    }
                    Button("Dismiss") { clearTurn(); issue = "" }
                    Text("Dismissing won’t stop work on your Mac.").font(.footnote)
                } else {
                    if !capture.problem.isEmpty { Text(capture.problem).font(.footnote) }
                    TalkControl(capture: capture, followUp: !answer.isEmpty,
                                start: startTalking, send: sendRecording)
                    if !capture.busy {
                        if !answer.isEmpty {
                            WatchAudioButton(speaker: speaker, text: answer)
                            Text(answer)
                        }
                    }
                }
                #else
                if waiting {
                    deliveryStatus
                } else if pending != nil {
                    if expired {
                        Text(VoiceLink.Failure.expired.localizedDescription)
                    } else if message.isEmpty {
                        Text("Couldn’t restore this message. Check the chat on your Mac.")
                    } else {
                        Text(message)
                        Button("Retry delivery", systemImage: "arrow.clockwise") { submission = UUID() }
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
                #endif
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
        #if os(watchOS)
        .toolbar {
            if link != nil && !capture.busy && !waiting {
                ToolbarItem(placement: .topBarLeading) {
                    Button {
                        showingSettings = true
                    } label: {
                        Label("Settings", systemImage: "gearshape")
                    }
                }
            }
        }
        .navigationDestination(isPresented: $showingSettings) {
            WatchAudioSettings(speaker: speaker, forget: forget)
        }
        .onOpenURL { url in
            guard url == WatchTalk.url else { return }
            faceTalk.request(url)
            showingSettings = false
            handleFaceTap()
        }
        .onAppear {
            chatVisible = true
            handleFaceTap()
        }
        .onChange(of: restored) { _, _ in handleFaceTap() }
        #endif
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
        #if os(watchOS)
        .onReceive(NotificationCenter.default.publisher(for: AVAudioSession.interruptionNotification)
            .receive(on: DispatchQueue.main)) { event in
            guard let type = event.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt,
                  type == AVAudioSession.InterruptionType.began.rawValue,
                  speaker.reading || speaker.preparing else { return }
            speaker.stop()
            speaker.problem = "Audio interrupted. Tap Play reply to retry."
        }
        .onReceive(NotificationCenter.default.publisher(for: AVAudioSession.routeChangeNotification)
            .receive(on: DispatchQueue.main)) { _ in
            speaker.routeChanged()
        }
        .onChange(of: phase) { _, state in
            if state == .background {
                faceTalk = WatchTalk()
                if capture.busy { capture.cancel() }
            }
            if state == .active {
                if restored && link == nil {
                    restore()
                } else {
                    resumeDelivery()
                }
                speaker.refreshOutput()
                handleFaceTap()
            }
        }
        .onDisappear {
            chatVisible = false
            capture.cancel()
        }
        #endif
        .onDisappear { speaker.stop() }
        #if !os(watchOS)
        .confirmationDialog("Forget this Mac?", isPresented: $confirmForget) {
            Button("Forget", role: .destructive) { forget() }
        }
        #endif
        .task {
            #if os(watchOS)
            guard !restored else { resumeDelivery(); return }
            #endif
            restore()
            #if DEBUG && targetEnvironment(simulator)
            #if os(watchOS)
            if ProcessInfo.processInfo.environment["RX_SIM_VOICE"] == "ready" {
                link = try? VoiceLink("https://example.invalid#rx1-" + String(repeating: "0", count: 64))
                pending = nil
                return
            }
            #endif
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
                if ProcessInfo.processInfo.environment["RX_SIM_AUDIO"] == "1", let link {
                    pending = try? link.recording(Data(repeating: 1, count: 16000))
                } else if pending == nil { message = input }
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
                    Text("Confirm the pairing request on your Mac.").font(.footnote)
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
