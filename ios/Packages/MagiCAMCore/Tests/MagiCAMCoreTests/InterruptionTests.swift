// Il telefono torna da una chiamata: che cosa si dice al regista, e che non si manda nessun comando al PC.

import XCTest
@testable import MagiCAMCore

final class InterruptionTests: XCTestCase {
    func testACallAndBackTellsTheDirectorAndSendsNothing() {
        var t = InterruptionTracker()
        let steps: [(InterruptionTracker.Event, String?)] = [
            (.interrupted, InterruptionTracker.interruptedNotice),
            (.interruptionEnded, InterruptionTracker.returningNotice),
            (.tracking(normal: false, relocalizing: true), nil),
            (.tracking(normal: true, relocalizing: false), InterruptionTracker.resumedNotice),
        ]
        for (event, notice) in steps {
            let out = t.handle(event)
            XCTAssertEqual(out.notice, notice)
            // il PC riancora da solo: un Recenter da qui farebbe tornare indietro la camera
            XCTAssertEqual(out.commands, [])
        }
        XCTAssertFalse(t.waitingForTracking)
        XCTAssertTrue(InterruptionTracker.resumedNotice.contains("Calibrate again only if"))
    }

    func testOrdinaryTrackingChangesSayNothing() {
        var t = InterruptionTracker()
        // contrasto: senza interruzione, il tracking che va e viene non fa comparire l'avviso del ritorno
        XCTAssertNil(t.handle(.tracking(normal: false, relocalizing: false)).notice)
        XCTAssertNil(t.handle(.tracking(normal: true, relocalizing: false)).notice)
        XCTAssertFalse(t.waitingForTracking)
    }

    func testTheNoticeOfTheReturnComesOnce() {
        var t = InterruptionTracker()
        _ = t.handle(.interruptionEnded)
        XCTAssertEqual(t.handle(.tracking(normal: true, relocalizing: false)).notice, InterruptionTracker.resumedNotice)
        XCTAssertNil(t.handle(.tracking(normal: true, relocalizing: false)).notice)
    }

    func testRelocalizingWithoutAnInterruptionAlsoEndsWithTheNotice() {
        var t = InterruptionTracker()
        _ = t.handle(.tracking(normal: false, relocalizing: true))
        XCTAssertTrue(t.waitingForTracking)
        XCTAssertEqual(t.handle(.tracking(normal: true, relocalizing: false)).notice, InterruptionTracker.resumedNotice)
    }
}
