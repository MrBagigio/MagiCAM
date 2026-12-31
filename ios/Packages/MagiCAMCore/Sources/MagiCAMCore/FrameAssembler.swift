// Mirino: rimette insieme l'immagine che il PC manda a pezzi (messaggio tipo 4), e dice quanto e' fresca.
// Sta in MagiCAMCore perche' le regole si provano con `swift test`, senza telefono:
// - un pezzo di un'immagine piu' vecchia di quella in corso si scarta: non deve finire dentro la nuova;
// - un'immagine a cui manca un pezzo non si mostra mai: quando ne comincia una nuova, quella si abbandona;
// - dopo un secondo di silenzio qualunque numero d'immagine vale come nuovo: e' il PC che e' ripartito da 1.

import Foundation

public struct FrameAssembler {
    public struct Frame: Equatable {
        public let id: UInt32
        public let width: Int
        public let height: Int
        public let jpeg: Data
    }

    /// Dopo cosi' tanto silenzio i numeri d'immagine ripartono (Maya riavviato, Start premuto di nuovo).
    public static let resetAfter: TimeInterval = 1

    public private(set) var completed = 0
    /// Immagini lasciate a meta' perche' ne e' cominciata una nuova.
    public private(set) var abandoned = 0
    /// Pezzi arrivati tardi, di un'immagine gia' superata o gia' finita.
    public private(set) var late = 0

    private var newest: UInt32?
    private var inProgress = false
    private var parts: [Data?] = []
    private var missing = 0
    private var lastChunkAt: TimeInterval = -.infinity

    public init() {}

    /// Aggiunge un pezzo. Restituisce l'immagine quando e' intera, altrimenti nil.
    public mutating func add(_ c: FrameChunk, now: TimeInterval) -> Frame? {
        if now - lastChunkAt > Self.resetAfter {
            if inProgress { abandoned += 1 }
            newest = nil
            inProgress = false
        }
        lastChunkAt = now

        if let n = newest {
            let delta = Int32(truncatingIfNeeded: c.frameId &- n)
            if delta < 0 || (delta == 0 && !inProgress) {
                late += 1
                return nil
            }
            if delta > 0 {
                if inProgress { abandoned += 1 }
                start(c)
            }
        } else {
            start(c)
        }

        let i = Int(c.index)
        guard parts.count == Int(c.count), i < parts.count else { return nil }
        if parts[i] == nil {
            parts[i] = c.payload
            missing -= 1
        }
        guard missing == 0 else { return nil }

        var jpeg = Data(capacity: Int(c.totalLength))
        for case let part? in parts {
            jpeg.append(part)
        }
        inProgress = false
        parts = []
        completed += 1
        return Frame(id: c.frameId, width: Int(c.width), height: Int(c.height), jpeg: jpeg)
    }

    private mutating func start(_ c: FrameChunk) {
        newest = c.frameId
        inProgress = true
        parts = [Data?](repeating: nil, count: Int(c.count))
        missing = Int(c.count)
    }
}

/// Quanto e' fresca l'immagine a schermo. Un'immagine ferma sembra viva: oltre `liveFor` si deve VEDERE che e'
/// ferma, oltre `shownFor` si toglie.
public enum ViewfinderFreshness: Equatable {
    case none
    case live
    case frozen

    public static let liveFor: TimeInterval = 1
    public static let shownFor: TimeInterval = 5

    public static func of(age: TimeInterval?) -> ViewfinderFreshness {
        guard let age = age, age >= 0, age <= shownFor else { return .none }
        return age <= liveFor ? .live : .frozen
    }
}
