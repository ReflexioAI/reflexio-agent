// 100 ms meter ticks. Require sustained input, then a full two-second pause.
// Hysteresis avoids counting quiet speech as the end of an utterance.
struct SpeechEndpoint {
    private var speech = 0
    private var quiet = 0

    mutating func update(_ power: Float) -> Bool {
        if speech < 5 {
            speech = power > -40 ? speech + 1 : 0
        } else {
            quiet = power < -48 ? quiet + 1 : 0
        }
        return quiet == 20
    }
}
