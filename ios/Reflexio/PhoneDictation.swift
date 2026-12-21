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
                guard await Self.updateDraft(in: self.browser), self.ready,
                      UIApplication.shared.applicationState == .active else { return }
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

// Measure captured audio time. The server receives one clip, so it cannot
// supply partial words to arm the pause detector like local recognition can.
struct DictationPause {
    private var quiet: TimeInterval?
    private var floor: Float = 0.002
    private var voiced: TimeInterval = 0
    private var peak: Float = 0
    private var room: Float?

    mutating func consumeSpeech(rms: Float, duration: TimeInterval) -> Bool {
        // During a pause hold the speech peak steady and learn the quieter
        // room level. A rise above that level can be a softer follow-up word.
        let threshold = max(0.003, min(peak * 0.35, room.map { $0 * 2 } ?? 0.015))
        if rms > threshold {
            room = nil
            peak = max(rms, peak * Float(pow(0.8, duration)))
            voiced += duration
            if voiced >= 0.15 { quiet = 0 }
        } else if let elapsed = quiet {
            room = room.map { $0 + (rms - $0) * 0.2 } ?? rms
            quiet = elapsed + duration
        } else {
            voiced = 0
            peak = 0
        }
        return (quiet ?? 0) >= 1.5
    }

    mutating func wordsChanged() { quiet = 0 }

    mutating func consume(rms: Float, duration: TimeInterval) -> Bool {
        // Adapt to steady room noise, following decreases faster than increases.
        floor += (rms - floor) * (rms < floor ? 0.3 : 0.03)
        guard let elapsed = quiet else { return false }
        quiet = rms > max(0.002, floor * 2.5) ? 0 : elapsed + duration
        return (quiet ?? 0) >= 1.5
    }
}

// Same signed mono PCM as the web recorder. Keep audio in memory only.
struct PhoneClip {
    var samples: [Float] = []
    var rate: Double = 0

    func pcm16() throws -> Data {
        guard rate > 0, !samples.isEmpty,
              let source = AVAudioFormat(standardFormatWithSampleRate: rate, channels: 1),
              let target = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16000,
                                         channels: 1, interleaved: false),
              let converter = AVAudioConverter(from: source, to: target),
              let input = AVAudioPCMBuffer(pcmFormat: source, frameCapacity: AVAudioFrameCount(samples.count)),
              let output = AVAudioPCMBuffer(pcmFormat: target, frameCapacity: 120 * 16000)
        else { throw CocoaError(.fileReadCorruptFile) }
        input.frameLength = input.frameCapacity
        samples.withUnsafeBufferPointer { input.floatChannelData![0].update(from: $0.baseAddress!, count: $0.count) }
        var supplied = false
        var error: NSError?
        let status = converter.convert(to: output, error: &error) { _, state in
            if supplied { state.pointee = .endOfStream; return nil }
            supplied = true
            state.pointee = .haveData
            return input
        }
        if let error { throw error }
        guard status != .error, output.frameLength > 0 else { throw CocoaError(.fileReadCorruptFile) }
        return Data(bytes: output.int16ChannelData![0], count: Int(output.frameLength) * 2)
    }
}

extension Connection {
    func transcribe(_ clip: PhoneClip) async throws -> String {
        guard ready, dictating, UIApplication.shared.applicationState == .active, server.secure, let url = browser.url, server.permits(url),
              url.path == "/" || url.path.isEmpty else { throw CancellationError() }
        let encoded = try await Task.detached(priority: .userInitiated) {
            try clip.pcm16().base64EncodedString()
        }.value
        try Task.checkCancellation()
        guard ready, dictating, browser.url == url, UIApplication.shared.applicationState == .active else {
            throw CancellationError()
        }
        let request = UUID().uuidString
        return try await withTaskCancellationHandler {
            try Task.checkCancellation()
            let result = try await browser.callAsyncJavaScript(Self.transcribeClip,
                arguments: ["encoded": encoded, "origin": server.url.absoluteString, "request": request],
                in: nil, contentWorld: .page)
            try Task.checkCancellation()
            return result as? String ?? ""
        } onCancel: {
            Task { @MainActor [weak self] in
                _ = try? await self?.browser.callAsyncJavaScript("window[request]?.abort()",
                    arguments: ["request": request], in: nil, contentWorld: .page)
            }
        }
    }

    // Use the chat's authenticated final transcription (including vocabulary
    // and correction). The page receives no mic permission or recording API.
    static let transcribeClip = """
        if (location.origin !== new URL(origin).origin || location.pathname !== '/') throw Error();
        const pcm = Uint8Array.from(atob(encoded), c => c.charCodeAt(0));
        const controller = window[request] = new AbortController();
        try {
            return await voiceService.transcribe(pcm, controller.signal, "");
        } finally {
            delete window[request];
        }
        """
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

    private weak var host: Connection?
    private var clip = PhoneClip()
    private var tapped = false
    private var audioActive = false

    func start(connection: Connection) async {
        guard !Task.isCancelled else { return }
        if connection.server.secure {
            host = connection
        } else {
            guard let recognizer = SFSpeechRecognizer(), recognizer.supportsOnDeviceRecognition else {
                fail("On-device dictation isn’t available for this language. Try the keyboard microphone or connect with HTTPS.")
                return
            }
            guard await PhoneDictation.authorization() == .authorized else { phase = .denied; return }
            self.recognizer = recognizer
        }
        guard !Task.isCancelled, phase == .preparing else { return }
        guard await AVCaptureDevice.requestAccess(for: .audio) else {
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
        do {
            let session = AVAudioSession.sharedInstance()
            try session.setCategory(.record, mode: .measurement)
            try session.setActive(true)
            audioActive = true
            let audio = AVAudioEngine()
            engine = audio
            let input = audio.inputNode
            let format = input.outputFormat(forBus: 0)
            guard format.sampleRate > 0, format.channelCount > 0 else {
                fail("No microphone available.")
                return
            }
            let buffer = recognizer.map { _ in SFSpeechAudioBufferRecognitionRequest() }
            clip.rate = format.sampleRate
            buffer?.requiresOnDeviceRecognition = true
            buffer?.shouldReportPartialResults = true
            buffer?.addsPunctuation = true
            request = buffer
            // Append on the audio callback thread. Remove this tap before endAudio().
            input.installTap(onBus: 0, bufferSize: 2048, format: format) { @Sendable [weak self] sample, _ in
                buffer?.append(sample)
                guard let samples = sample.floatChannelData?[0], sample.frameLength > 0 else { return }
                let block = buffer == nil ? Array(UnsafeBufferPointer(start: samples, count: Int(sample.frameLength))) : []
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
                    if buffer == nil {
                        self.clip.samples.append(contentsOf: block)
                        if self.pause.consumeSpeech(rms: amplitude, duration: duration) { self.finish() }
                    } else if self.pause.consume(rms: amplitude, duration: duration) { self.finish() }
                }
            }
            tapped = true
            if let recognizer, let buffer {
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
                try? await Task.sleep(for: .seconds(self?.host == nil ? 55 : 115))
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
        if let host {
            deactivateAudio()
            let recording = clip
            clip = PhoneClip()
            timer = Task { [weak self] in
                do {
                    try Task.checkCancellation()
                    let text = try await host.transcribe(recording)
                    guard !Task.isCancelled, let self, self.phase == .finishing else { return }
                    self.text = text
                    self.complete("No speech detected. Try again.")
                } catch {
                    if !Task.isCancelled { self?.fail("Couldn’t transcribe. Check your connection and try again.") }
                }
            }
            return
        }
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
        if tapped { engine.inputNode.removeTap(onBus: 0); tapped = false }
        request?.endAudio()
        self.engine = nil
    }

    private func deactivateAudio() {
        guard audioActive else { return }
        try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
        audioActive = false
    }

    func cancel() {
        timer?.cancel()
        stopAudio()
        task?.cancel()
        task = nil
        request = nil
        clip = PhoneClip()
        deactivateAudio()
        host = nil
        recognizer = nil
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
                        Text(connection.server.secure ? "Allow Microphone." : "Allow Microphone and Speech Recognition.")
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
        .task { await speech.start(connection: connection) }
        .onChange(of: speech.phase) { _, phase in
            guard phase == .inserting else { return }
            Task { @MainActor in
                guard connection.dictating, speech.phase == .inserting, scene == .active,
                      UIApplication.shared.applicationState == .active else { close(); return }
                if connection.ready, await Connection.updateDraft(in: connection.browser, text: speech.text) {
                    close()
                } else {
                    speech.message = "The draft changed. Copy your text to keep it."
                    speech.phase = .failed
                }
            }
        }
        .onDisappear { close() }
        .onChange(of: scene) { _, value in
            if value == .background || (value == .inactive && speech.phase != .preparing) { close() }
        }
        // SwiftUI can remove the owner session before delivering a phase
        // change. Cancel at resignation, except during the iOS permission sheet.
        .onReceive(NotificationCenter.default.publisher(for: UIApplication.willResignActiveNotification)) { _ in
            if speech.phase != .preparing { close() }
        }
        .onReceive(NotificationCenter.default.publisher(for: AVAudioSession.interruptionNotification)) { note in
            if note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt == AVAudioSession.InterruptionType.began.rawValue {
                close()
            }
        }
    }
}
