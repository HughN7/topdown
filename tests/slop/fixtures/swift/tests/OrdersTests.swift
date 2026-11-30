import XCTest

final class OrdersTests: XCTestCase {
    func testTiers() {
        let vip = true
        if vip {
            XCTAssertEqual(tier(score: 9, vip: vip), "gold")
        } else {
            XCTAssertEqual(tier(score: 9, vip: vip), "none")
        }
    }

    func testGrades() {
        for score in [95, 85] {
            if score > 90 {
                XCTAssertEqual(grade(score: score), "a")
            }
        }
    }
}
