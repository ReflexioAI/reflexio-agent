import AVFoundation
@preconcurrency import Speech
import SwiftUI
import WebKit

// Only the native button can start capture. A LAN page can report where the
// composer is, but can neither read audio nor request a transcript.
extension Connection {
    func installMicrophone() {
        microphone.isHidden = true
        microphone.setImage(UIImage(systemName: "mic", withConfiguration: UIImage.SymbolConfiguration(pointSize: 21)), for: .normal)
        microphone.tintColor = .label
        microphone.accessibilityLabel = "Dictate"
        microphone.addAction(UIAction { [weak self] _ in
            guard let self, ready, !dictating else { return }
            Task {
                guard await Self.updateDraft(in: self.browser), self.ready else { return }
                self.browser.endEditing(true)
                self.dictating = true
            }
        }, for: .touchUpInside)
        browser.addSubview(microphone)
    }

    func positionMicrophone(_ point: [Double]) {
        microphone.isHidden = true
        guard point.count == 3, point.allSatisfy(\.isFinite) else { return }
        let frame = CGRect(x: point[0]-22, y: point[1]-22, width: 44, height: 44)
        guard browser.bounds.insetBy(dx: -1, dy: -1).contains(frame) else { return }
        microphone.overrideUserInterfaceStyle = point[2] == 2 ? .dark : point[2] == 1 ? .light : .unspecified
        microphone.frame = frame
        browser.bringSubviewToFront(microphone)
        microphone.isHidden = false
    }

    // A new document discards the isolated world. Within a document, only
    // insert into the exact draft the user started dictating into.
    static func updateDraft(in browser: WKWebView, text: String = "") async -> Bool {
        let result = try? await browser.callAsyncJavaScript("""
            const draft = document.querySelector('#chat textarea');
            if (!draft?.getClientRects().length || draft.disabled || draft.readOnly ||
                document.querySelector('#stop:not([hidden]), #voiceBar:not([hidden]), dialog[open], :popover-open')) return false;
            const session = location.protocol === 'about:' ? '' : localStorage.session || '';
            if (!text) {
                window.phoneDraft = {draft, session, value: draft.value};
                return true;
            }
            const saved = window.phoneDraft;
            if (saved?.draft !== draft || saved.session !== session || saved.value !== draft.value) return false;
            delete window.phoneDraft;
            draft.value += (draft.value && !/\\s$/.test(draft.value) ? ' ' : '') + text;
            draft.dispatchEvent(new Event('input', {bubbles: true}));
            return true;
            """, arguments: ["text": text], in: nil, contentWorld: .defaultClient)
        return result as? Bool == true
    }
}

@MainActor
private final class PhoneSpeech: ObservableObject {
    enum Phase { case preparing, listening, finishing, review, denied, failed }
    @Published var phase = Phase.preparing
    @Published var text = ""
    @Published var message = ""
    @Published var level: Float = 0
    @Published var receivingAudio = false
    private var heardSound = false
    private var recognizer: SFSpeechRecognizer?
    private var engine: AVAudioEngine?
    private var task: SFSpeechRecognitionTask?
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var timer: Task<Void, Never>?

    func start() async {
        guard !Task.isCancelled else { return }
        guard let recognizer = SFSpeechRecognizer(), recognizer.supportsOnDeviceRecognition else {
            fail("On-device dictation isn’t available for this language. Try the keyboard microphone or connect with HTTPS.")
            return
        }
        let permission = await PhoneDictation.authorization()
        guard !Task.isCancelled, phase == .preparing else { return }
        guard permission == .authorized, await AVCaptureDevice.requestAccess(for: .audio) else {
            phase = .denied
            return
        }
        guard !Task.isCancelled, phase == .preparing else { return }
        // Permission alerts temporarily deactivate the scene. Wait for the
        // microphone route to be usable before starting the recognition task.
        while UIApplication.shared.applicationState == .inactive {
            do { try await Task.sleep(for: .milliseconds(100)) } catch { return }
        }
        guard !Task.isCancelled, phase == .preparing,
              UIApplication.shared.applicationState == .active else { return }
        self.recognizer = recognizer
        do {
            let session = AVAudioSession.sharedInstance()
            try session.setCategory(.record, mode: .measurement)
            try session.setActive(true)
            let audio = AVAudioEngine()
            engine = audio
            let input = audio.inputNode
            let format = input.outputFormat(forBus: 0)
            guard format.sampleRate > 0, format.channelCount > 0 else {
                fail("No microphone available.")
                return
            }
            let buffer = SFSpeechAudioBufferRecognitionRequest()
            buffer.requiresOnDeviceRecognition = true
            buffer.shouldReportPartialResults = true
            buffer.addsPunctuation = true
            request = buffer
            // Append on the audio callback thread. Remove this tap before endAudio().
            input.installTap(onBus: 0, bufferSize: 2048, format: format) { @Sendable [weak self] sample, _ in
                buffer.append(sample)
                guard let samples = sample.floatChannelData?[0], sample.frameLength > 0 else { return }
                var peak: Float = 0
                for i in 0..<Int(sample.frameLength) { peak = max(peak, abs(samples[i])) }
                let amplitude = peak
                Task { @MainActor in
                    guard let self, self.phase == .listening else { return }
                    self.receivingAudio = true
                    self.heardSound = self.heardSound || amplitude > 0.001
                    self.level = min(1, sqrt(amplitude) * 2)
                }
            }
            task = recognizer.recognitionTask(with: buffer) { @Sendable [weak self] result, error in
                let transcript = result?.bestTranscription.formattedString
                let done = result?.isFinal == true || error != nil
                let problem = error?.localizedDescription
                Task { @MainActor in
                    guard let self, self.phase == .listening || self.phase == .finishing else { return }
                    if let transcript, !transcript.isEmpty { self.text = transcript }
                    if done { self.review(problem) }
                }
            }
            audio.prepare()
            try audio.start()
            phase = .listening
            timer = Task { [weak self] in
                try? await Task.sleep(for: .seconds(5))
                guard !Task.isCancelled else { return }
                if self?.receivingAudio == false {
                    self?.fail("The microphone didn’t start. Check your audio input and try again.")
                    return
                }
                try? await Task.sleep(for: .seconds(55))
                if !Task.isCancelled { self?.finish() }
            }
        } catch {
            fail("Couldn’t start the microphone. Check the audio input and try again.")
        }
    }

    func finish() {
        guard phase == .listening else { return }
        phase = .finishing
        stopAudio()
        timer?.cancel()
        timer = Task { [weak self] in
            try? await Task.sleep(for: .seconds(10))
            if !Task.isCancelled { self?.review("Transcription timed out. Try again.") }
        }
    }

    private func review(_ problem: String?) {
        cancel()
        if !text.isEmpty {
            phase = .review
        } else if !receivingAudio {
            message = "The microphone stopped before audio arrived. Try again."
        } else if !heardSound {
            message = "The microphone was silent. Check your audio input."
        } else {
            message = problem ?? "No words recognized. Speak after Listening appears."
        }
    }

    private func fail(_ reason: String) {
        cancel()
        message = reason
        phase = .failed
    }

    private func stopAudio() {
        guard let engine else { return }
        engine.stop()
        if request != nil { engine.inputNode.removeTap(onBus: 0) }
        request?.endAudio()
        self.engine = nil
    }

    func cancel() {
        timer?.cancel()
        stopAudio()
        task?.cancel()
        task = nil
        request = nil
        if recognizer != nil {
            try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
            recognizer = nil
        }
        phase = .failed
    }
}

struct PhoneDictation: View {
    static func authorization() async -> SFSpeechRecognizerAuthorizationStatus {
        await withCheckedContinuation { continuation in
            SFSpeechRecognizer.requestAuthorization { continuation.resume(returning: $0) }
        }
    }

    @ObservedObject var connection: Connection
    @StateObject private var speech = PhoneSpeech()
    @Environment(\.scenePhase) private var scene
    @Environment(\.dismiss) private var dismiss
    @State private var inserting = false

    var body: some View {
        VStack(spacing: 14) {
            HStack {
                Button("Cancel") { speech.cancel(); dismiss() }
                Spacer()
                switch speech.phase {
                case .preparing, .finishing: ProgressView()
                case .listening:
                    Button { speech.finish() } label: {
                        Label("Stop and transcribe", systemImage: "stop.circle.fill")
                            .labelStyle(.iconOnly).font(.largeTitle)
                    }
                case .review:
                    Button("Insert") {
                        inserting = true
                        Task {
                            if connection.ready, await Connection.updateDraft(in: connection.browser, text: speech.text) {
                                dismiss()
                            } else {
                                speech.message = "The draft changed. Copy your text to keep it."
                                speech.phase = .failed
                            }
                        }
                    }.buttonStyle(.borderedProminent)
                case .denied:
                    Button("Open Settings") {
                        if let url = URL(string: UIApplication.openSettingsURLString) { UIApplication.shared.open(url) }
                    }
                case .failed: EmptyView()
                }
            }.disabled(inserting && speech.phase == .review)
            if speech.phase == .preparing || (speech.phase == .listening && !speech.receivingAudio) {
                Text("Starting microphone…")
            }
            if speech.phase == .finishing { Text("Transcribing…") }
            if speech.phase == .listening && speech.receivingAudio {
                HStack {
                    Label("Listening…", systemImage: "waveform")
                    ProgressView(value: speech.level).frame(maxWidth: 110).accessibilityLabel("Microphone level")
                }
            }
            if speech.phase == .denied { Text("Allow Microphone and Speech Recognition in iPhone Settings.") }
            if !speech.message.isEmpty { Text(speech.message) }
            ScrollView { Text(verbatim: speech.text).textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading) }
            Text("Audio stays on this iPhone. Insert adds the text to your draft.").font(.footnote).foregroundStyle(.secondary)
        }
        .padding().presentationDetents([.height(220), .medium, .large])
        .task { await speech.start() }
        .onDisappear { speech.cancel() }
        .onChange(of: scene) { _, value in
            if value == .background { speech.cancel(); dismiss() }
            else if value == .inactive { speech.finish() }
        }
        .onReceive(NotificationCenter.default.publisher(for: AVAudioSession.interruptionNotification)) { note in
            if note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt == AVAudioSession.InterruptionType.began.rawValue {
                speech.finish()
            }
        }
    }
}
