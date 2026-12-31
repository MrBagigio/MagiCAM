// Formato e margini nel mirino: il rettangolo sta dentro l'immagine, ha il formato chiesto ed e' centrato.

import CoreGraphics
import XCTest
@testable import MagiCAMCore

final class FrameGuideTests: XCTestCase {
    func testAWiderFormatLeavesBandsAboveAndBelow() {
        // 2,39 dentro un 16:9 di 480 x 270
        let r = FrameGuide.rect(width: 480, height: 270, aspect: FrameFormat.r239.aspect)
        XCTAssertEqual(r.width, 480, accuracy: 1e-9)
        XCTAssertEqual(r.height, 480 / 2.39, accuracy: 1e-9)
        XCTAssertEqual(r.minX, 0, accuracy: 1e-9)
        XCTAssertEqual(r.midY, 135, accuracy: 1e-9)
        XCTAssertEqual(r.width / r.height, 2.39, accuracy: 1e-9)
    }

    func testANarrowerFormatLeavesBandsAtTheSides() {
        // 16:9 dentro un'immagine 2,39 di 478 x 200
        let r = FrameGuide.rect(width: 478, height: 200, aspect: FrameFormat.r169.aspect)
        XCTAssertEqual(r.height, 200, accuracy: 1e-9)
        XCTAssertEqual(r.width, 200 * 16.0 / 9.0, accuracy: 1e-9)
        XCTAssertEqual(r.midX, 239, accuracy: 1e-9)
        XCTAssertEqual(r.minY, 0, accuracy: 1e-9)
    }

    func testEveryFormatStaysInsideTheImage() {
        let image = CGRect(x: 0, y: 0, width: 400, height: 300)
        for f in FrameFormat.allCases {
            let r = FrameGuide.rect(width: 400, height: 300, aspect: f.aspect)
            XCTAssertTrue(image.insetBy(dx: -1e-9, dy: -1e-9).contains(r), f.rawValue)
            if let a = f.aspect { XCTAssertEqual(r.width / r.height, a, accuracy: 1e-9, f.rawValue) }
        }
        // contrasto: «Full» e' tutta l'immagine, e i formati sono davvero diversi fra loro
        XCTAssertEqual(FrameGuide.rect(width: 400, height: 300, aspect: FrameFormat.full.aspect), image)
        let heights = FrameFormat.allCases.map { FrameGuide.rect(width: 400, height: 300, aspect: $0.aspect).height }
        XCTAssertEqual(Set(heights.map { Int($0.rounded()) }).count, 4)
    }

    func testTheSafeMarginIsTheSameShapeAroundTheSameCentre() {
        let r = FrameGuide.rect(width: 480, height: 270, aspect: 1.85)
        let s = FrameGuide.inset(r, fraction: FrameGuide.safeFraction)
        XCTAssertEqual(s.width, r.width * 0.9, accuracy: 1e-9)
        XCTAssertEqual(s.height, r.height * 0.9, accuracy: 1e-9)
        XCTAssertEqual(s.midX, r.midX, accuracy: 1e-9)
        XCTAssertEqual(s.midY, r.midY, accuracy: 1e-9)
    }

    func testAnImageWithNoSizeDoesNotBreak() {
        XCTAssertEqual(FrameGuide.rect(width: 0, height: 0, aspect: 2.39), .zero)
        XCTAssertEqual(FrameGuide.rect(width: 100, height: 50, aspect: 0), CGRect(x: 0, y: 0, width: 100, height: 50))
    }
}
