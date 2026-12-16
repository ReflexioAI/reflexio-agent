import XCTest
@testable import Reflexio

final class SpeechEndpointTests: XCTestCase {
    func testRequiresSpeechAndTwoQuietSeconds() {
        var detector = SpeechEndpoint()
        for power in Array(repeating: Float(-70), count: 30) + [-20, -18, -19, -16, -65] {
            XCTAssertFalse(detector.update(power))
        }
        for _ in 0..<5 { XCTAssertFalse(detector.update(-26)) }
        for _ in 0..<19 { XCTAssertFalse(detector.update(-62)) }
        XCTAssertFalse(detector.update(-45))
        for _ in 0..<19 { XCTAssertFalse(detector.update(-62)) }
        XCTAssertTrue(detector.update(-62))
        XCTAssertFalse(detector.update(-62))
    }
}
