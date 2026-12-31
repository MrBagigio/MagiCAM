// Il telefono torna da una chiamata, dal blocco schermo o da un'altra app.
//
// Che cosa fa ARKit: `sessionWasInterrupted` ferma i fotogrammi; a `sessionInterruptionEnded` riparte e, con
// `sessionShouldAttemptRelocalization` = true, prova a ritrovare la stanza (tracking `.limited(.relocalizing)`),
// poi torna `.normal`. Che cosa fa il PC: alla prima posa buona dopo un buco o dopo un tracking non buono
// RIANCORA senza salto (la camera resta dov'era, il telefono dov'e' adesso).
//
// MISURATO sul PC (tests/test_hardening.py, 2026-12-31): al ritorno la camera non salta (0 m) senza che l'app
// mandi niente; un Recenter mandato dall'app arriva qualche posa dopo e la riporta indietro (10 cm dopo 10 pose a
// 1 cm l'una). Per questo qui non si manda NESSUN comando: si dice solo al regista che cosa e' successo.
// NON misurato su un iPhone: quanto ci mette ARKit a ritrovare la stanza, e se la ritrova.

import Foundation

public struct InterruptionTracker {
    public enum Event: Equatable {
        case interrupted
        case interruptionEnded
        case tracking(normal: Bool, relocalizing: Bool)
    }

    public struct Outcome: Equatable {
        public let notice: String?
        /// Sempre vuoto, apposta: il PC riancora da solo. Sta qui perche' un test lo controlli.
        public let commands: [CommandCode]
    }

    public static let interruptedNotice = "Interrupted: the camera in Maya is on hold"
    public static let returningNotice = "Back: finding the room again"
    public static let resumedNotice =
        "Tracking is back: the camera continues from where it was. "
        + "Calibrate again only if the set must line up with the room."

    public private(set) var waitingForTracking = false

    public init() {}

    public mutating func handle(_ event: Event) -> Outcome {
        switch event {
        case .interrupted:
            waitingForTracking = true
            return Outcome(notice: Self.interruptedNotice, commands: [])
        case .interruptionEnded:
            waitingForTracking = true
            return Outcome(notice: Self.returningNotice, commands: [])
        case let .tracking(normal, relocalizing):
            if relocalizing {
                waitingForTracking = true
                return Outcome(notice: nil, commands: [])
            }
            if normal && waitingForTracking {
                waitingForTracking = false
                return Outcome(notice: Self.resumedNotice, commands: [])
            }
            return Outcome(notice: nil, commands: [])
        }
    }
}
