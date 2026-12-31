// Gli stessi vettori di tests/test_signing.py, generati da magicam.signing: Python e Swift devono firmare
// con gli stessi byte, altrimenti il telefono e Maya non si parlano. HMAC-SHA256 contro la RFC 4231.

import CryptoKit
import XCTest
@testable import MagiCAMCore

final class SigningTests: XCTestCase {
    static let secret = Data((0..<16).map { UInt8($0) })
    static let nonce = PoseEncoderTests.data("0102030405060708")
    static let run: UInt32 = 0xCAFE_F00D

    func hex(_ d: Data) -> String { d.map { String(format: "%02x", $0) }.joined() }

    func testHmacMatchesRfc4231() {
        let k1 = [UInt8](repeating: 0x0B, count: 20)
        XCTAssertEqual(hex(Data(Signing.mac(k1, Array("Hi There".utf8)))),
                       "b0344c61d8db38535ca8afceaf0bf12b881dc200c9833da726e9376c2e32cff7")
        XCTAssertEqual(hex(Data(Signing.mac(Array("Jefe".utf8), Array("what do ya want for nothing?".utf8)))),
                       "5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843")
    }

    func testKeysMatchPython() {
        XCTAssertEqual(hex(Signing.staticKey(secret: Self.secret, .phoneToPC)),
                       "b6b8b0cbea55039fdb37240e6156b48912b5bd0cc2e74c22e07d84930e13f0cd")
        XCTAssertEqual(hex(Signing.staticKey(secret: Self.secret, .pcToPhone)),
                       "ad3e2932bfe93b4ab29c53339620c184c852bb76cc971e78e25b2ea951065214")
        XCTAssertEqual(hex(Signing.sessionKey(secret: Self.secret, .phoneToPC, nonce: Self.nonce, runId: Self.run)),
                       "6bc7d2672678aafd4060adc8f3a4d8fb9fc2966340868043277e9ef2ce602dfc")
        XCTAssertEqual(hex(Signing.sessionKey(secret: Self.secret, .pcToPhone, nonce: Self.nonce, runId: Self.run)),
                       "b94b0d0dd233e60d36af340dd7ef0134c3c273e3e5c9838bc976cb56ceb38ad1")
    }

    func testSealedCommandMatchesPythonAndOpensOnlyUntouched() {
        // CALIBRATE con seq 3, firmato con la chiave di sessione telefono -> PC: il vettore di PROTOCOL.md
        let key = Signing.sessionKey(secret: Self.secret, .phoneToPC, nonce: Self.nonce, runId: Self.run)
        let plain = PoseEncoder.encode(CommandMessage(seq: 3, tSensor: 0, command: .calibrate))
        let sealed = Signing.seal(key: key, plain)
        XCTAssertEqual(hex(sealed),
                       "4d47433203000200030000000000000000000000010000000000000000001e3a9190cd011dfdd5470f5dc62b28ce")
        XCTAssertEqual(Signing.open(key: key, sealed), plain)
        XCTAssertNil(Signing.open(key: Signing.sessionKey(secret: Self.secret, .pcToPhone, nonce: Self.nonce, runId: Self.run), sealed))
        for i in 0..<sealed.count {
            var broken = Array(sealed)
            broken[i] ^= 1
            XCTAssertNil(Signing.open(key: key, Data(broken)), "byte \(i)")
        }
        XCTAssertNil(Signing.open(key: key, Data()))
    }

    func testHelloAndSessionAndStatsMatchPython() {
        var s = SignedSession(secret: Self.secret, runId: Self.run)
        XCTAssertFalse(s.ready)
        XCTAssertNil(s.seal(PoseEncoderTests.data(PoseEncoderTests.poseHex)))
        XCTAssertEqual(hex(s.hello(seq: 1, tSensor: 2.0)),
                       "4d4743320300020001000000000000000000004008000df0feca000000004eff00e50bf0f91883f30f4c19a51cee")
        let session = PoseEncoderTests.data(
            "4d4743320300050001000000000000000000000001020304050607080df0feca88206c5ce0a94cb5f594515d28475278")
        XCTAssertTrue(Signing.isSession(session))
        XCTAssertTrue(s.offer(session))
        XCTAssertTrue(s.ready)
        XCTAssertEqual(s.nonce, Self.nonce)
        XCTAssertFalse(s.offer(session)) // lo stesso, rimandato: non e' piu' nuovo
        let stats = PoseEncoderTests.data(
            "4d4743320300030002000000000000000000f83f0c000000030000000000803e05f5f3c46cab99e9e25beafef7e483ee1d")
        XCTAssertFalse(Signing.isSession(stats))
        let opened = s.open(stats)
        XCTAssertEqual(opened.map(hex), "4d4743320200030002000000000000000000f83f0c000000030000000000803e05")
        XCTAssertEqual(try opened.map(PoseEncoder.decodeStats)?.received, 12)
        // non firmato, o firmato da un altro: non passa
        XCTAssertNil(s.open(PoseEncoderTests.data("4d4743320200030002000000000000000000f83f0c000000030000000000803e05")))
    }

    func testRepeatsFromThePCAreRefused() {
        var s = SignedSession(secret: Self.secret, runId: Self.run)
        XCTAssertTrue(s.offer(PoseEncoderTests.data(
            "4d4743320300050001000000000000000000000001020304050607080df0feca88206c5ce0a94cb5f594515d28475278")))
        let key = Signing.sessionKey(secret: Self.secret, .pcToPhone, nonce: Self.nonce, runId: Self.run)
        func stats(_ seq: UInt32, flags: UInt8) -> Data {
            Signing.seal(key: key, PoseEncoder.encode(StatsMessage(
                seq: seq, tSensor: 1, received: 0, lost: 0, latencyMs: 0, flags: StatsFlags(rawValue: flags))))
        }
        func chunk(_ frameId: UInt32, _ index: UInt16) -> Data {
            Signing.seal(key: key, PoseEncoder.encode(FrameChunk(
                seq: 1, tSensor: 1, frameId: frameId, index: index, count: 2, totalLength: 2, width: 4, height: 4,
                payload: Data([7]))))
        }
        let recording = stats(5, flags: 1)
        XCTAssertNotNil(s.openFresh(recording))
        XCTAssertNotNil(s.openFresh(stats(6, flags: 0)))
        XCTAssertNil(s.openFresh(recording)) // quello di prima, rimandato: lo stato di adesso non torna indietro
        XCTAssertNotNil(s.open(recording)) // contrasto: la firma e' buona, e' il ripetuto che lo ferma
        XCTAssertNil(s.openFresh(stats(6, flags: 1)))
        XCTAssertNotNil(s.openFresh(stats(7, flags: 0)))
        XCTAssertNotNil(s.openFresh(chunk(10, 0)))
        XCTAssertNotNil(s.openFresh(chunk(10, 1))) // l'altro pezzo della stessa immagine
        XCTAssertNotNil(s.openFresh(chunk(11, 0)))
        XCTAssertNil(s.openFresh(chunk(10, 0))) // un'immagine piu' vecchia
        XCTAssertNotNil(s.openFresh(stats(8, flags: 0))) // i due contatori non si disturbano
    }

    func testASessionForAnotherRunOrAnotherSecretOrAlteredIsRefused() {
        let session = PoseEncoderTests.data(
            "4d4743320300050001000000000000000000000001020304050607080df0feca88206c5ce0a94cb5f594515d28475278")
        var otherRun = SignedSession(secret: Self.secret, runId: 1)
        XCTAssertFalse(otherRun.offer(session))
        var otherSecret = SignedSession(secret: Data((1...16).map { UInt8($0) }), runId: Self.run)
        XCTAssertFalse(otherSecret.offer(session))
        var altered = Array(session)
        altered[20] ^= 0x80 // un numero di sessione «piu' nuovo» scritto da chi non ha il segreto
        var mine = SignedSession(secret: Self.secret, runId: Self.run)
        XCTAssertFalse(mine.offer(Data(altered)))
        XCTAssertTrue(mine.offer(session)) // contrasto
    }

    func testTheKeyAsTextAndAsQr() {
        XCTAssertEqual(Signing.text(fromSecret: Self.secret), "AAAQ-EAYE-AUDA-OCAJ-BIFQ-YDIO-B4")
        XCTAssertEqual(Signing.secret(fromText: "aaaq eayeauda-ocaj bifq ydio b4"), Self.secret)
        XCTAssertEqual(Signing.secret(fromQR: "MGC3:AAAQEAYEAUDAOCAJBIFQYDIOB4\n"), Self.secret)
        XCTAssertNil(Signing.secret(fromQR: "https://example.com"))
        XCTAssertNil(Signing.secret(fromQR: "MGC3:AAAQ"))
        XCTAssertNil(Signing.secret(fromText: "AAAQ-EAYE-AUDA-OCAJ-BIFQ-YDIO-B1")) // '1' non e' nell'alfabeto
        // bit avanzati non a zero: Python (base64.b32decode) lo prende per lo stesso segreto, e qui uguale
        XCTAssertEqual(Signing.secret(fromText: "AAAQ-EAYE-AUDA-OCAJ-BIFQ-YDIO-B5"), Self.secret)
        for _ in 0..<50 {
            let random = Data((0..<16).map { _ in UInt8.random(in: 0...255) })
            XCTAssertEqual(Signing.secret(fromText: Signing.text(fromSecret: random)), random)
        }
    }
}
