import AVFoundation
@preconcurrency import Speech
import SwiftUI
import WebKit

// Only the native button can start capture. A LAN page can report where the
// composer is, but can neither read audio nor request a transcript.
extension Connection {
    func installMicrophone() {
        microphone.isHidden = true
        let symbol = UIImage(systemName: "mic", withConfiguration: UIImage.SymbolConfiguration(pointSize: 15, weight: .medium))
        microphone.setImage(symbol, for: .normal)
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
        guard point.count == 7, point.allSatisfy(\.isFinite) else { return }
        let frame = CGRect(x: point[0]-22, y: point[1]-22, width: 44, height: 44)
        let form = CGRect(x: point[3], y: point[4], width: point[5], height: point[6])
        guard browser.bounds.insetBy(dx: -1, dy: -1).contains(frame),
              point[5] >= 144, point[6] >= 44, form.contains(CGPoint(x: frame.midX, y: frame.midY)),
              browser.bounds.insetBy(dx: -1, dy: -1).contains(form) else { return }
        composerFrame = form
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

// Count captured audio, not wall time. Never end on silence before words arrive.
struct DictationPause {
    private var quiet: TimeInterval?
    private var floor: Float = 0.002

    mutating func wordsChanged() { quiet = 0 }

    mutating func consume(rms: Float, duration: TimeInterval) -> Bool {
        // Adapt to steady room noise, following decreases faster than increases.
        floor += (rms - floor) * (rms < floor ? 0.3 : 0.03)
        guard let elapsed = quiet else { return false }
        quiet = rms > max(0.002, floor * 2.5) ? 0 : elapsed + duration
        return (quiet ?? 0) >= 1.5
    }
}

@MainActor
private final class PhoneSpeech: ObservableObject {
    enum Phase { case preparing, listening, finishing, inserting, denied, failed }
    @Published var phase = Phase.preparing
    @Published var text = ""
    @Published var message = ""
    @Published var levels: [Float] = []
    @Published var receivingAudio = false
    private var pause = DictationPause()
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
                var energy: Float = 0
                for i in 0..<Int(sample.frameLength) { energy += samples[i] * samples[i] }
                let amplitude = sqrt(energy / Float(sample.frameLength))
                let duration = Double(sample.frameLength) / sample.format.sampleRate
                Task { @MainActor in
                    guard let self, self.phase == .listening else { return }
                    self.receivingAudio = true
                    self.heardSound = self.heardSound || amplitude > 0.001
                    self.levels.append(min(1, sqrt(amplitude) * 5))
                    if self.levels.count > 160 { self.levels.removeFirst() }
                    if self.pause.consume(rms: amplitude, duration: duration) { self.finish() }
                }
            }
            task = recognizer.recognitionTask(with: buffer) { @Sendable [weak self] result, error in
                let transcript = result?.bestTranscription.formattedString
                let done = result?.isFinal == true || error != nil
                let problem = error?.localizedDescription
                Task { @MainActor in
                    guard let self, self.phase == .listening || self.phase == .finishing else { return }
                    if let transcript, !transcript.isEmpty, transcript != self.text {
                        self.text = transcript
                        self.pause.wordsChanged()
                    }
                    if done { self.complete(problem) }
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
            if !Task.isCancelled { self?.complete("Transcription timed out. Try again.") }
        }
    }

    private func complete(_ problem: String?) {
        cancel()
        if !text.isEmpty {
            phase = .inserting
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
    private func close() {
        speech.cancel()
        connection.dictating = false
    }

    private var waveform: some View {
        Canvas { context, size in
            let count = Int(size.width / 4)
            for index in 0..<count {
                let sample = speech.levels.count - count + index
                let height = sample < 0 ? 2 : max(2, CGFloat(speech.levels[sample]) * size.height)
                let bar = CGRect(x: CGFloat(index) * 4, y: (size.height - height) / 2,
                                 width: 2.5, height: height)
                context.fill(Path(roundedRect: bar, cornerRadius: 1.25), with: .foreground)
            }
        }
        .frame(height: 32)
        .accessibilityLabel("Listening")
    }

    private func control(_ name: LocalizedStringKey, _ symbol: String, primary: Bool = false) -> some View {
        Label(name, systemImage: symbol)
            .labelStyle(.iconOnly)
            .font(.system(size: 18, weight: .medium))
            .foregroundStyle(primary ? Color.white : Color.primary)
            .frame(width: 36, height: 36)
            .background(primary ? Color.blue : Color.primary.opacity(0.09), in: Circle())
            .frame(width: 44, height: 44)
            .contentShape(Rectangle())
    }

    var body: some View {
        let box = connection.composerFrame
        let dark = connection.microphone.traitCollection.userInterfaceStyle == .dark
        let error = speech.phase == .failed || speech.phase == .denied
        ZStack(alignment: .topLeading) {
            // Block edits behind the recorder until the draft has been restored.
            Color.clear.contentShape(Rectangle()).onTapGesture { }.accessibilityHidden(true)
            VStack(spacing: 6) {
                if error && !speech.text.isEmpty {
                    ScrollView { Text(verbatim: speech.text).textSelection(.enabled) }
                        .frame(height: 80).padding(.horizontal)
                }
                HStack(spacing: 8) {
                    if speech.phase != .inserting {
                        Button(action: close) {
                            control("Cancel dictation", "xmark")
                        }.tint(.primary)
                    }
                    switch speech.phase {
                    case .preparing:
                        ProgressView().frame(maxWidth: .infinity).accessibilityLabel("Starting microphone")
                    case .listening:
                        if speech.receivingAudio { waveform }
                        else { ProgressView().frame(maxWidth: .infinity).accessibilityLabel("Starting microphone") }
                        Button(action: speech.finish) {
                            control("Finish dictation", "checkmark", primary: true)
                        }.disabled(!speech.receivingAudio)
                    case .finishing, .inserting:
                        ProgressView().frame(maxWidth: .infinity).accessibilityLabel("Transcribing")
                    case .denied:
                        Text("Allow Microphone and Speech Recognition.")
                        Button("Settings") {
                            if let url = URL(string: UIApplication.openSettingsURLString) { UIApplication.shared.open(url) }
                        }
                    case .failed:
                        Text(speech.message).frame(maxWidth: .infinity, alignment: .leading)
                    }
                }
            }
            .padding(.horizontal, 7)
            .frame(width: box.width, height: error ? nil : box.height)
            .padding(.vertical, error ? 12 : 0)
            .background(dark ? Color(red: 0.125, green: 0.125, blue: 0.133) : Color(white: 0.955),
                        in: RoundedRectangle(cornerRadius: 26))
            .overlay(RoundedRectangle(cornerRadius: 26).strokeBorder(.primary.opacity(0.12)))
            .frame(height: box.maxY, alignment: .bottom)
            .offset(x: box.minX)
        }
        .environment(\.colorScheme, dark ? .dark : .light)
        .accessibilityAddTraits(.isModal)
        .task { await speech.start() }
        .onChange(of: speech.phase) { _, phase in
            guard phase == .inserting else { return }
            Task { @MainActor in
                guard connection.dictating, speech.phase == .inserting else { return }
                if connection.ready, await Connection.updateDraft(in: connection.browser, text: speech.text) {
                    close()
                } else {
                    speech.message = "The draft changed. Copy your text to keep it."
                    speech.phase = .failed
                }
            }
        }
        .onDisappear { speech.cancel() }
        .onChange(of: scene) { _, value in
            if value == .background { close() }
        }
        .onReceive(NotificationCenter.default.publisher(for: AVAudioSession.interruptionNotification)) { note in
            if note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt == AVAudioSession.InterruptionType.began.rawValue {
                speech.finish()
            }
        }
    }
}
