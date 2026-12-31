import XCTest
@testable import MagiCAMCore

final class DirectorTests: XCTestCase {
    // MARK: - avvisi di ARKit

    /// Il contrasto: nel caso sano nessuna soglia scatta.
    func testHealthySceneGivesNoAdvice() {
        var a = ShootingAdvisor()
        XCTAssertEqual(a.evaluate(ambientIntensity: 1000, reason: .none), [])
        XCTAssertEqual(a.evaluate(ambientIntensity: ShootingAdvisor.lowLightOn, reason: .none), [])
    }

    func testLowLightTurnsOnBelowTheThreshold() {
        var a = ShootingAdvisor()
        XCTAssertEqual(a.evaluate(ambientIntensity: ShootingAdvisor.lowLightOn - 1, reason: .none), [.lowLight])
    }

    /// Fra le due soglie resta com'era: acceso se era acceso, spento se era spento.
    func testLowLightDoesNotFlickerBetweenTheThresholds() {
        let between = (ShootingAdvisor.lowLightOn + ShootingAdvisor.lowLightOff) / 2
        var wasDark = ShootingAdvisor()
        _ = wasDark.evaluate(ambientIntensity: 50, reason: .none)
        XCTAssertEqual(wasDark.evaluate(ambientIntensity: between, reason: .none), [.lowLight])
        XCTAssertEqual(wasDark.evaluate(ambientIntensity: ShootingAdvisor.lowLightOff + 1, reason: .none), [])
        var wasBright = ShootingAdvisor()
        _ = wasBright.evaluate(ambientIntensity: 1000, reason: .none)
        XCTAssertEqual(wasBright.evaluate(ambientIntensity: between, reason: .none), [])
    }

    func testWithoutALightEstimateThereIsNoLightAdvice() {
        var a = ShootingAdvisor()
        _ = a.evaluate(ambientIntensity: 10, reason: .none)
        XCTAssertEqual(a.evaluate(ambientIntensity: nil, reason: .none), [])
    }

    func testTrackingReasonsBecomeAdvice() {
        var a = ShootingAdvisor()
        XCTAssertEqual(a.evaluate(ambientIntensity: 1000, reason: .insufficientFeatures), [.fewDetails])
        XCTAssertEqual(a.evaluate(ambientIntensity: 1000, reason: .excessiveMotion), [.tooFast])
        XCTAssertEqual(a.evaluate(ambientIntensity: 1000, reason: .initializing), [])
        XCTAssertEqual(a.evaluate(ambientIntensity: 1000, reason: .relocalizing), [])
        XCTAssertEqual(a.evaluate(ambientIntensity: 20, reason: .excessiveMotion), [.lowLight, .tooFast])
    }

    func testEveryAdviceHasItsOwnText() {
        XCTAssertEqual(Set(ShootingAdvice.allCases.map(\.text)).count, ShootingAdvice.allCases.count)
    }

    // MARK: - REC e Freeze

    func testMayaDecidesWhenItReplies() {
        XCTAssertEqual(ConfirmedSwitch.evaluate(confirmed: true, asked: nil), .on)
        XCTAssertEqual(ConfirmedSwitch.evaluate(confirmed: false, asked: true), .off)
        XCTAssertEqual(ConfirmedSwitch.evaluate(confirmed: true, asked: false), .on)
    }

    /// Senza risposta non si dice ne' acceso ne' spento: si dice cosa e' stato chiesto, in tutti e due i versi.
    func testWithoutAReplyItSaysWhatWasAsked() {
        XCTAssertEqual(ConfirmedSwitch.evaluate(confirmed: nil, asked: true), .askedOn)
        XCTAssertEqual(ConfirmedSwitch.evaluate(confirmed: nil, asked: false), .askedOff)
        XCTAssertEqual(ConfirmedSwitch.evaluate(confirmed: nil, asked: nil), .off)
    }

    func testTheNextTapAsksTheOpposite() {
        XCTAssertTrue(ConfirmedSwitch.off.nextAsk)
        XCTAssertTrue(ConfirmedSwitch.askedOff.nextAsk)
        XCTAssertFalse(ConfirmedSwitch.on.nextAsk)
        XCTAssertFalse(ConfirmedSwitch.askedOn.nextAsk)
    }

    func testARequestStaysPendingUntilMayaAgrees() {
        XCTAssertEqual(ConfirmedSwitch.pending(asked: true, confirmed: false), true)
        XCTAssertEqual(ConfirmedSwitch.pending(asked: false, confirmed: true), false)
        XCTAssertEqual(ConfirmedSwitch.pending(asked: true, confirmed: nil), true)
        XCTAssertNil(ConfirmedSwitch.pending(asked: true, confirmed: true))
        XCTAssertNil(ConfirmedSwitch.pending(asked: false, confirmed: false))
        XCTAssertNil(ConfirmedSwitch.pending(asked: nil, confirmed: true))
    }

    // MARK: - telefono ruotato dopo Calibrate

    func testSameOrientationAsAtCalibrateGivesNoNotice() {
        var w = RotationWatch()
        XCTAssertFalse(w.rotated(now: 1), "mai calibrato: niente da dire")
        w.calibrated(quarter: 1)
        XCTAssertFalse(w.rotated(now: 1), "il caso sano: stesso verso di quando si e' calibrato")
    }

    func testRotatingAfterCalibrateIsSaidUntilTheNextCalibrate() {
        var w = RotationWatch()
        w.calibrated(quarter: 0)
        XCTAssertTrue(w.rotated(now: 1))
        w.calibrated(quarter: 1)
        XCTAssertFalse(w.rotated(now: 1))
        XCTAssertTrue(w.rotated(now: 0))
        w.reset()
        XCTAssertFalse(w.rotated(now: 0))
    }

    // MARK: - mirino

    func testImagesArrivingWhileOneIsDecodedAreDropped() {
        let gate = BusyGate()
        XCTAssertTrue(gate.enter())
        XCTAssertFalse(gate.enter())
        XCTAssertFalse(gate.enter())
        XCTAssertEqual(gate.dropped, 2)
        gate.leave()
        XCTAssertTrue(gate.enter(), "finita la decodifica la prossima immagine passa")
        XCTAssertEqual(gate.dropped, 2)
    }
}
