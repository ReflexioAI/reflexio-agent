import AVFoundation
import SwiftUI
import WatchKit

@MainActor
final class VoiceCapture: ObservableObject {
    private var recorder: AVAudioRecorder?
    private var meter: Task<Void, Never>?
    private var started: Date?
    private var generation = UUID()
    @Published var preparing = false
    @Published var recording = false
    @Published var endpoint = false
    @Published var finished = false
    @Published var elapsed = 0
    @Published var levels = Array(repeating: CGFloat(3), count: 19)
    @Published var problem = ""

    private let file = FileManager.default.temporaryDirectory.appendingPathComponent("question.caf")
    private let session = AVAudioSession.sharedInstance()
    var busy: Bool { preparing || recording }

    // The port type alone cannot distinguish headphones from a speaker.
    struct Output {
        let uid: String
        let portName: String
    }

    static var output: Output? {
        let outputs = AVAudioSession.sharedInstance().currentRoute.outputs
        guard outputs.count == 1, let port = outputs.first else { return nil }
        if port.portType == .builtInSpeaker {
            return Output(uid: "local:watch", portName: port.portName)
        }
        guard !port.uid.isEmpty,
              [.bluetoothA2DP, .bluetoothHFP, .bluetoothLE, .headphones].contains(port.portType)
        else { return nil }
        return Output(uid: port.uid, portName: port.portName)
    }

    func begin() {
        guard !busy else { return }
        preparing = true
        problem = ""
        let id = generation
        Task { [self] in
            let granted = await AVAudioApplication.requestRecordPermission()
            guard id == generation else { return }
            preparing = false
            guard granted else {
                problem = "Allow microphone access for Reflexio in Watch Settings."
                return
            }
            do {
                try session.setCategory(.playAndRecord, mode: .default, options: [.allowBluetoothHFP, .allowBluetoothA2DP])
                try session.setActive(true)
                try? FileManager.default.removeItem(at: file)
                let input = try AVAudioRecorder(url: file, settings: [
                    AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: 16000,
                    AVNumberOfChannelsKey: 1, AVLinearPCMBitDepthKey: 16,
                    AVLinearPCMIsFloatKey: false, AVLinearPCMIsBigEndianKey: false
                ])
                input.isMeteringEnabled = true
                recorder = input
                guard input.record(forDuration: 30) else { throw VoiceLink.Failure.invalid }
                started = Date()
                recording = true
                WKInterfaceDevice.current().play(.start)
                meter = Task { [weak self] in
                    var detector = SpeechEndpoint()
                    while !Task.isCancelled {
                        try? await Task.sleep(for: .milliseconds(100))
                        guard !Task.isCancelled, let self, self.generation == id else { return }
                        self.elapsed = min(30, Int(Date().timeIntervalSince(self.started ?? Date())))
                        if !input.isRecording {
                            if let clip = try? AVAudioFile(forReading: self.file), clip.length >= 480000 {
                                self.finished = true
                                self.elapsed = 30
                                WKInterfaceDevice.current().play(.stop)
                            } else {
                                self.cancel()
                                self.problem = "Recording interrupted. Tap to start again."
                            }
                            return
                        }
                        input.updateMeters()
                        self.endpoint = detector.update(input.averagePower(forChannel: 0))
                        self.levels.removeFirst()
                        self.levels.append(max(3, min(38, CGFloat(input.averagePower(forChannel: 0) + 55))))
                    }
                }
            } catch {
                endRecordingSession()
                cancel()
                problem = "Microphone unavailable. Try again."
            }
        }
    }

    private func endRecordingSession() {
        try? session.setActive(false)
        // Give headphones time to leave the microphone profile while the Mac answers.
        try? session.setCategory(.playback, mode: .default, options: [.mixWithOthers])
    }

    func cancel() {
        generation = UUID()
        meter?.cancel()
        meter = nil
        recorder?.stop()
        recorder = nil
        if recording || preparing { endRecordingSession() }
        recording = false
        preparing = false
        endpoint = false
        finished = false
        started = nil
        elapsed = 0
        levels = Array(repeating: 3, count: 19)
        try? FileManager.default.removeItem(at: file)
    }

    func finish() throws -> Data {
        defer { cancel() }
        guard let recorder else { throw VoiceLink.Failure.invalid }
        // The recorder can finish between meter ticks. Accept the full clip
        // even before the next tick, but never send a partial interruption.
        let stopped = !recorder.isRecording
        recorder.stop()
        let source = try AVAudioFile(forReading: file, commonFormat: .pcmFormatInt16, interleaved: false)
        guard !stopped || source.length >= 480000,
              source.processingFormat.sampleRate == 16000, source.length >= 4000,
              let buffer = AVAudioPCMBuffer(pcmFormat: source.processingFormat,
                                            frameCapacity: AVAudioFrameCount(min(source.length, 480000)))
        else { throw VoiceLink.Failure.invalid }
        try source.read(into: buffer, frameCount: buffer.frameCapacity)
        guard let samples = buffer.int16ChannelData?[0] else { throw VoiceLink.Failure.invalid }
        return Data(bytes: samples, count: Int(buffer.frameLength) * 2)
    }
}

struct TalkControl: View {
    @ObservedObject var capture: VoiceCapture
    let followUp: Bool
    let start: () -> Void
    let send: () -> Void
    @State private var pressed: Date?
    @AppStorage("sendAfterPause") private var sendAfterPause = false
    @Environment(\.scenePhase) private var phase
    @State private var holding = false
    @GestureState private var touching = false

    var body: some View {
        VStack(spacing: 6) {
            if capture.recording {
                Text(capture.finished ? "Time’s up" : "Listening · \(capture.elapsed)s")
                    .font(.headline.monospacedDigit())
                HStack(spacing: 3) {
                    ForEach(capture.levels.indices, id: \.self) { i in
                        Capsule().frame(width: 4, height: capture.levels[i])
                    }
                }.frame(height: 40).foregroundStyle(.orange).accessibilityHidden(true)
                if holding {
                    Text("Release to send").font(.footnote)
                } else {
                    Button(sendAfterPause ? "Send now" : "Send", systemImage: "arrow.up") { send() }
                        .buttonStyle(.borderedProminent)
                    Button("Cancel") { capture.cancel() }.buttonStyle(.plain).frame(minHeight: 34)
                }
            } else if capture.preparing {
                ProgressView("Starting…")
            } else if followUp {
                Label("Ask more", systemImage: "mic.fill")
                    .font(.headline)
                    .frame(maxWidth: .infinity, minHeight: 44)
                    .foregroundStyle(.black)
                    .background(Color(red: 0.9, green: 0.8, blue: 0.64), in: Capsule())
            } else {
                Image(systemName: "mic.fill")
                    .font(.system(size: 34, weight: .medium))
                    .frame(width: 84, height: 84)
                    .foregroundStyle(.black)
                    .background(Color(red: 0.9, green: 0.8, blue: 0.64), in: Circle())
                Text("Tap to talk").font(.headline)
            }
        }
        .frame(maxWidth: .infinity, minHeight: followUp && !capture.busy ? 44 : 154)
        .contentShape(Rectangle())
        .simultaneousGesture(DragGesture(minimumDistance: 0)
            .updating($touching) { _, value, _ in value = true }
            .onChanged { value in
                if pressed == nil && !capture.busy {
                    pressed = value.time
                    start()
                }
            }
            .onEnded { value in
                defer { pressed = nil; holding = false }
                guard let pressed else { return }
                if abs(value.translation.height) > 45 || abs(value.translation.width) > 65 {
                    capture.cancel()
                } else if capture.recording && holding && value.time.timeIntervalSince(pressed) >= 0.5 {
                    send()
                }
            })
        .onChange(of: capture.endpoint) { _, reached in
            if reached && sendAfterPause && phase == .active && !holding && !touching &&
                pressed == nil && capture.recording && !capture.finished {
                send()
            }
        }
        .task(id: pressed) {
            guard pressed != nil else { return }
            try? await Task.sleep(for: .milliseconds(500))
            if !Task.isCancelled && capture.recording { holding = true }
        }
        .onChange(of: touching) { _, down in
            if !down && pressed != nil { pressed = nil; holding = false }
        }
        .accessibilityAction { if !capture.busy { start() } }
        .listRowBackground(Color.clear)
    }
}
