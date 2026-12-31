// Firma dei messaggi (protocollo v3), come magicam/signing.py: stessi byte, stessi vettori (SigningTests).
// Solo HMAC-SHA256 di CryptoKit: nessuna crittografia scritta in casa. Il formato sta in docs/PROTOCOL.md.
// IL SEGRETO NON SI SCRIVE MAI in un registro ne' in un messaggio d'errore.

import CryptoKit
import Foundation

public enum Signing {
    public static let secretSize = 16
    public static let tagSize = 16
    public static let signedVersion: UInt8 = 3
    public static let plainVersion: UInt8 = 2
    public static let sessionType: UInt8 = 5
    public static let sessionSize = 48
    public static let qrPrefix = "MGC3:"

    public enum Direction {
        case phoneToPC, pcToPhone

        var label: [UInt8] {
            switch self {
            case .phoneToPC: return Array("magicam v3 phone->pc".utf8)
            case .pcToPhone: return Array("magicam v3 pc->phone".utf8)
            }
        }
    }

    static func mac(_ key: [UInt8], _ data: [UInt8]) -> [UInt8] {
        Array(HMAC<SHA256>.authenticationCode(for: Data(data), using: SymmetricKey(data: Data(key))))
    }

    public static func staticKey(secret: Data, _ direction: Direction) -> Data {
        Data(mac(Array(secret), direction.label))
    }

    public static func sessionKey(secret: Data, _ direction: Direction, nonce: Data, runId: UInt32) -> Data {
        let run: [UInt8] = [UInt8(runId & 0xFF), UInt8((runId >> 8) & 0xFF), UInt8((runId >> 16) & 0xFF), UInt8(runId >> 24)]
        return Data(mac(Array(secret), direction.label + Array(nonce) + run))
    }

    /// Un datagramma v2 -> lo stesso con version 3 e 16 byte di firma in coda.
    public static func seal(key: Data, _ datagram: Data) -> Data {
        var body = Array(datagram)
        guard body.count >= 6 else { return datagram }
        body[4] = signedVersion
        body[5] = 0
        return Data(body + mac(Array(key), body).prefix(tagSize))
    }

    /// Il datagramma v2 che c'era dentro, o nil se la firma non torna. Confronto a tempo costante.
    public static func open(key: Data, _ data: Data) -> Data? {
        let all = Array(data)
        guard all.count >= 6 + tagSize else { return nil }
        var body = Array(all[0..<(all.count - tagSize)])
        let tag = Array(all[(all.count - tagSize)...])
        let want = Array(mac(Array(key), body).prefix(tagSize))
        var diff: UInt8 = 0
        for i in 0..<tagSize { diff |= want[i] ^ tag[i] }
        guard diff == 0 else { return nil }
        body[4] = plainVersion
        body[5] = 0
        return Data(body)
    }

    /// Dal tipo, non dalla lunghezza: un pezzo del mirino firmato puo' essere lungo uguale.
    public static func isSession(_ data: Data) -> Bool {
        let b = Array(data.prefix(8))
        return b.count == 8 && b[6] == sessionType && b[7] == 0
    }

    /// (numero di sessione, numero di corsa) se e' un messaggio di sessione con la firma giusta.
    public static func unpackSession(secret: Data, _ data: Data) -> (nonce: Data, runId: UInt32)? {
        let all = Array(data)
        guard all.count == sessionSize else { return nil }
        let body = Array(all[0..<32])
        let tag = Array(all[32...])
        let want = Array(mac(Array(staticKey(secret: secret, .pcToPhone)), body).prefix(tagSize))
        var diff: UInt8 = 0
        for i in 0..<tagSize { diff |= want[i] ^ tag[i] }
        guard diff == 0, Array(body[0..<4]) == MagiCAMProtocol.magic, body[4] == signedVersion, body[5] == 0,
              body[6] == sessionType, body[7] == 0 else { return nil }
        let run = UInt32(body[28]) | UInt32(body[29]) << 8 | UInt32(body[30]) << 16 | UInt32(body[31]) << 24
        return (Data(body[20..<28]), run)
    }

    /// I primi 4 byte del numero di sessione: l'ora del PC, big endian.
    public static func nonceTime(_ nonce: Data) -> UInt32 {
        let b = Array(nonce.prefix(4))
        guard b.count == 4 else { return 0 }
        return UInt32(b[0]) << 24 | UInt32(b[1]) << 16 | UInt32(b[2]) << 8 | UInt32(b[3])
    }

    private static let alphabet = Array("ABCDEFGHIJKLMNOPQRSTUVWXYZ234567")

    /// 26 caratteri in gruppi di 4, per chi non puo' inquadrare il QR.
    public static func text(fromSecret secret: Data) -> String {
        var bits = 0
        var acc = 0
        var out: [Character] = []
        for byte in secret {
            acc = (acc << 8) | Int(byte)
            bits += 8
            while bits >= 5 {
                out.append(alphabet[(acc >> (bits - 5)) & 31])
                bits -= 5
                acc &= (1 << bits) - 1 // 16 byte sono 128 bit: senza, l'intero trabocca
            }
        }
        if bits > 0 { out.append(alphabet[(acc << (5 - bits)) & 31]) }
        var grouped = ""
        for (i, ch) in out.enumerated() {
            if i > 0 && i % 4 == 0 { grouped.append("-") }
            grouped.append(ch)
        }
        return grouped
    }

    /// L'inverso, tollerante a spazi, trattini e minuscole. nil se non sono 16 byte.
    public static func secret(fromText text: String) -> Data? {
        var bits = 0
        var acc = 0
        var out: [UInt8] = []
        var count = 0
        for ch in text.uppercased() where ch.isLetter || ch.isNumber {
            guard let v = alphabet.firstIndex(of: ch) else { return nil }
            count += 1
            acc = ((acc << 5) | v) & 0xFFFF
            bits += 5
            if bits >= 8 {
                out.append(UInt8((acc >> (bits - 8)) & 0xFF))
                bits -= 8
            }
        }
        // i bit che avanzano non si guardano, come fa base64.b32decode in Python: stesso testo, stesso esito
        guard count == 26, out.count == secretSize else { return nil }
        return Data(out)
    }

    /// Il segreto da cio' che la camera ha letto nel QR, o nil se non e' un QR di MagiCAM.
    public static func secret(fromQR payload: String) -> Data? {
        let body = payload.trimmingCharacters(in: .whitespacesAndNewlines).uppercased()
        guard body.hasPrefix(qrPrefix) else { return nil }
        return secret(fromText: String(body.dropFirst(qrPrefix.count)))
    }
}

/// Lo stato della firma per UNA corsa dell'app: saluto, numero di sessione, chiavi dei due versi.
public struct SignedSession {
    public let secret: Data
    public let runId: UInt32
    public private(set) var nonce = Data()
    private var keyOut = Data()
    private var keyIn = Data()
    private var lastStatsSeq: UInt32?
    private var newestFrameId: UInt32?

    public init(secret: Data, runId: UInt32) {
        self.secret = secret
        self.runId = runId
    }

    /// Senza numero di sessione non c'e' chiave: non si mandano pose, si risaluta.
    public var ready: Bool { !nonce.isEmpty }

    /// Il saluto: un PING firmato con la chiave fissa, col numero di corsa al posto del codice.
    public func hello(seq: UInt32, tSensor: Double) -> Data {
        let ping = PoseEncoder.encode(CommandMessage(seq: seq, tSensor: tSensor, command: .ping, token: runId))
        return Signing.seal(key: Signing.staticKey(secret: secret, .phoneToPC), ping)
    }

    /// Un messaggio di sessione dal PC. Si prende solo se firmato, per QUESTA corsa, e piu' nuovo di quello che
    /// si ha: uno vecchio rimandato non riporta il telefono indietro.
    public mutating func offer(_ data: Data) -> Bool {
        guard let got = Signing.unpackSession(secret: secret, data), got.runId == runId else { return false }
        if !nonce.isEmpty && Signing.nonceTime(got.nonce) <= Signing.nonceTime(nonce) { return false }
        nonce = got.nonce
        lastStatsSeq = nil // sessione nuova del PC: i suoi contatori ripartono
        newestFrameId = nil
        keyOut = Signing.sessionKey(secret: secret, .phoneToPC, nonce: nonce, runId: runId)
        keyIn = Signing.sessionKey(secret: secret, .pcToPhone, nonce: nonce, runId: runId)
        return true
    }

    /// Un datagramma v2 da mandare -> firmato, o nil se il numero di sessione non c'e' ancora.
    public func seal(_ datagram: Data) -> Data? {
        ready ? Signing.seal(key: keyOut, datagram) : nil
    }

    /// Un datagramma arrivato dal PC -> quello v2 che c'era dentro, o nil se non e' firmato per questa sessione.
    public func open(_ data: Data) -> Data? {
        ready ? Signing.open(key: keyIn, data) : nil
    }

    /// Come `open`, ma scarta anche i RIPETUTI: uno stato con un numero non piu' nuovo dell'ultimo, un pezzo di
    /// un'immagine piu' vecchia della piu' nuova vista. Chi registra la rete non puo' rimandare «REC acceso».
    public mutating func openFresh(_ data: Data) -> Data? {
        guard let plain = open(data) else { return nil }
        let b = Array(plain)
        guard b.count >= 24, b[7] == 0 else { return nil }
        func u32(_ at: Int) -> UInt32 {
            UInt32(b[at]) | UInt32(b[at + 1]) << 8 | UInt32(b[at + 2]) << 16 | UInt32(b[at + 3]) << 24
        }
        switch b[6] {
        case UInt8(MessageType.stats.rawValue):
            let seq = u32(8)
            if let last = lastStatsSeq, Int32(truncatingIfNeeded: seq &- last) <= 0 { return nil }
            lastStatsSeq = seq
        case UInt8(MessageType.frame.rawValue):
            let id = u32(20) // i pezzi della stessa immagine hanno lo stesso numero: uguale passa, minore no
            if let newest = newestFrameId, Int32(truncatingIfNeeded: id &- newest) < 0 { return nil }
            newestFrameId = id
        default:
            return nil // dal PC arrivano solo stati e pezzi del mirino
        }
        return plain
    }
}
