import Foundation
import XCTest

final class SnapshotTests: XCTestCase {
    func testReplaceExpiryAndClear() throws {
        let suite = "SnapshotTests-" + UUID().uuidString
        let store = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { store.removePersistentDomain(forName: suite) }
        let date = Date(timeIntervalSince1970: 1700000000)
        XCTAssertNil(SavedSnapshot.read(store, now: date))
        SavedSnapshot(text: "First", date: date).write(to: store)
        XCTAssertEqual(SavedSnapshot.read(store, now: date)?.text, "First")
        SavedSnapshot(text: "Rain", date: date).write(to: store)
        XCTAssertNil(SavedSnapshot.read(store, now: date.addingTimeInterval(-1)))
        XCTAssertEqual(SavedSnapshot.read(store, now: date.addingTimeInterval(21599))?.text, "Rain")
        XCTAssertNil(SavedSnapshot.read(store, now: date.addingTimeInterval(21600)))
        SavedSnapshot.clear(store)
        XCTAssertNil(SavedSnapshot.read(store, now: date))
    }
}
