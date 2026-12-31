// Regole della vista da regia, in Swift puro: si provano con `swift test`, l'app passa solo i fatti.
//
// - ShootingAdvisor: gli avvisi di ARKit prima e durante la ripresa (poca luce, pochi dettagli, troppo veloce).
// - ConfirmedSwitch: REC e Freeze dicono cio' che Maya conferma; senza risposta dicono cio' che e' stato CHIESTO,
//   in tutti e due i versi (anche lo stop e il rilascio), mai cio' che il telefono spera.
// - BusyGate: mentre un'immagine del mirino si decodifica, quelle che arrivano si scartano.

import Foundation

public enum ShootingAdvice: String, Equatable, CaseIterable {
    case lowLight
    case fewDetails
    case tooFast

    public var text: String {
        switch self {
        case .lowLight: return "LOW LIGHT"
        case .fewDetails: return "FEW DETAILS IN VIEW"
        case .tooFast: return "MOVING TOO FAST"
        }
    }
}

public struct ShootingAdvisor: Equatable {
    /// Soglie della luce, in lumen di `ARLightEstimate.ambientIntensity` (circa 1000 = scena ben illuminata).
    /// SONO IPOTESI: nessuna e' stata misurata su un iPhone. L'avviso si accende sotto la prima e si spegne solo
    /// sopra la seconda, cosi' una luce che balla attorno alla soglia non lo fa lampeggiare.
    public static let lowLightOn: Double = 150
    public static let lowLightOff: Double = 250

    public private(set) var lowLight = false

    public init() {}

    /// - Parameters:
    ///   - ambientIntensity: la stima di ARKit, nil se non c'e' (senza stima non si avvisa: non si inventa)
    ///   - reason: il motivo del tracking limitato, com'e' nel pacchetto
    public mutating func evaluate(ambientIntensity: Double?, reason: TrackingReasonCode) -> [ShootingAdvice] {
        if let light = ambientIntensity {
            if light < Self.lowLightOn {
                lowLight = true
            } else if light > Self.lowLightOff {
                lowLight = false
            }
        } else {
            lowLight = false
        }
        var out: [ShootingAdvice] = []
        if lowLight { out.append(.lowLight) }
        if reason == .insufficientFeatures { out.append(.fewDetails) }
        if reason == .excessiveMotion { out.append(.tooFast) }
        return out
    }
}

public enum ConfirmedSwitch: Equatable {
    case off // Maya dice di no, oppure nessuno ha chiesto niente
    case on // Maya dice di si'
    case askedOn // chiesto di accendere, Maya non risponde
    case askedOff // chiesto di spegnere, Maya non risponde

    /// - Parameters:
    ///   - confirmed: cio' che dice uno stato FRESCO di Maya; nil se Maya non risponde
    ///   - asked: l'ultima richiesta del telefono non ancora confermata; nil se non ce n'e'
    public static func evaluate(confirmed: Bool?, asked: Bool?) -> ConfirmedSwitch {
        if let c = confirmed { return c ? .on : .off }
        guard let a = asked else { return .off }
        return a ? .askedOn : .askedOff
    }

    /// Cosa chiede il prossimo tocco: accendere (true) o spegnere (false).
    public var nextAsk: Bool {
        self == .off || self == .askedOff
    }

    /// La richiesta resta in attesa finche' Maya non dice la stessa cosa.
    public static func pending(asked: Bool?, confirmed: Bool?) -> Bool? {
        if let a = asked, let c = confirmed, a == c { return nil }
        return asked
    }
}

/// Calibrate fissa anche il verso in cui si tiene il telefono (a quarti di giro, lo decide il PC in quel momento).
/// Se dopo lo si ruota, l'inquadratura in Maya resta girata finche' non si calibra di nuovo: va detto.
public struct RotationWatch: Equatable {
    public static let text = "ROTATED · CALIBRATE AGAIN"

    /// Il verso al momento dell'ultimo Calibrate; nil = mai calibrato in questa sessione.
    public private(set) var atCalibrate: Int?

    public init() {}

    public mutating func calibrated(quarter: Int) {
        atCalibrate = quarter
    }

    public mutating func reset() {
        atCalibrate = nil
    }

    public func rotated(now quarter: Int) -> Bool {
        guard let then = atCalibrate else { return false }
        return then != quarter
    }
}

/// Un lavoro alla volta: chi arriva mentre e' occupato viene scartato, e contato.
public final class BusyGate {
    private let lock = NSLock()
    private var busy = false
    private var droppedCount = 0

    public init() {}

    public var dropped: Int {
        lock.lock()
        defer { lock.unlock() }
        return droppedCount
    }

    public func enter() -> Bool {
        lock.lock()
        defer { lock.unlock() }
        if busy {
            droppedCount += 1
            return false
        }
        busy = true
        return true
    }

    public func leave() {
        lock.lock()
        busy = false
        lock.unlock()
    }
}
