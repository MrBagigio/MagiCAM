// Mirino: lo stesso vettore di tests/test_viewfinder.py (VETTORE_FRAME), e le regole della ricomposizione.
// Ogni regola ha il suo contrasto: il caso buono da' l'immagine, quello sbagliato no.

import XCTest
@testable import MagiCAMCore

final class ViewfinderTests: XCTestCase {
    // header 'MGC2', v2, frame(4), seq 5, t 1.5; frame 3; pezzo 1 di 2; 1203 byte; 480x270; ultimi 3 byte
    static let frameHex = "4d474332020004000500000000000000000000f83f0300000001000200b3040000e0010e01ffd900"

    static func chunk(_ frame: UInt32, _ index: Int, of count: Int, fill: UInt8) -> FrameChunk {
        // ogni pezzo pieno tranne l'ultimo, che ha 10 byte
        let size = MagiCAMProtocol.frameChunkSize
        let total = (count - 1) * size + 10
        let length = index < count - 1 ? size : 10
        return FrameChunk(
            seq: 0, tSensor: 0, frameId: frame, index: UInt16(index), count: UInt16(count),
            totalLength: UInt32(total), width: 480, height: 270, payload: Data(repeating: fill, count: length)
        )
    }

    func testFrameChunkMatchesPythonVector() throws {
        let data = PoseEncoderTests.data(Self.frameHex)
        let c = try PoseEncoder.decodeFrameChunk(data)
        XCTAssertEqual(c.seq, 5)
        XCTAssertEqual(c.tSensor, 1.5)
        XCTAssertEqual(c.frameId, 3)
        XCTAssertEqual(c.index, 1)
        XCTAssertEqual(c.count, 2)
        XCTAssertEqual(c.totalLength, 1203)
        XCTAssertEqual(c.width, 480)
        XCTAssertEqual(c.height, 270)
        XCTAssertEqual([UInt8](c.payload), [0xFF, 0xD9, 0x00])
        XCTAssertEqual(PoseEncoder.encode(c), data)
    }

    func testMalformedFrameChunkIsRefused() {
        var good = Self.chunk(1, 1, of: 2, fill: 7)
        XCTAssertNoThrow(try PoseEncoder.decodeFrameChunk(PoseEncoder.encode(good)))
        good.index = 2 // oltre il conto
        XCTAssertThrowsError(try PoseEncoder.decodeFrameChunk(PoseEncoder.encode(good)))
        var short = Self.chunk(1, 0, of: 2, fill: 7)
        short.payload = Data(repeating: 7, count: 5) // un pezzo non ultimo deve essere pieno
        XCTAssertThrowsError(try PoseEncoder.decodeFrameChunk(PoseEncoder.encode(short)))
        var wrongTotal = Self.chunk(1, 1, of: 2, fill: 7)
        wrongTotal.totalLength = 5000 // 5 pezzi, non 2
        XCTAssertThrowsError(try PoseEncoder.decodeFrameChunk(PoseEncoder.encode(wrongTotal)))
        XCTAssertThrowsError(try PoseEncoder.decodeFrameChunk(PoseEncoderTests.data(PoseEncoderTests.statsHex)))
        XCTAssertThrowsError(try PoseEncoder.decodeFrameChunk(Data([1, 2, 3])))
    }

    func testAnOlderAppIgnoresFrames() {
        // l'app di prima leggeva solo le stats: un pezzo d'immagine non deve passare per una stats
        XCTAssertThrowsError(try PoseEncoder.decodeStats(PoseEncoderTests.data(Self.frameHex)))
    }

    func testPiecesInAnyOrderMakeTheImage() {
        var a = FrameAssembler()
        XCTAssertNil(a.add(Self.chunk(1, 2, of: 3, fill: 3), now: 0))
        XCTAssertNil(a.add(Self.chunk(1, 0, of: 3, fill: 1), now: 0.01))
        XCTAssertNil(a.add(Self.chunk(1, 0, of: 3, fill: 9), now: 0.01)) // un doppione non conta due volte
        let frame = a.add(Self.chunk(1, 1, of: 3, fill: 2), now: 0.02)
        let size = MagiCAMProtocol.frameChunkSize
        XCTAssertEqual(frame?.jpeg.count, 2 * size + 10)
        XCTAssertEqual(frame?.jpeg.first, 1)
        XCTAssertEqual(frame?.jpeg[size], 2)
        XCTAssertEqual(frame?.jpeg.last, 3)
        XCTAssertEqual(frame?.width, 480)
        XCTAssertEqual(a.completed, 1)
    }

    func testAnImageWithAMissingPieceIsNeverShown() {
        var a = FrameAssembler()
        XCTAssertNil(a.add(Self.chunk(1, 0, of: 2, fill: 1), now: 0))
        // il pezzo 1 dell'immagine 1 e' perso; arriva l'immagine 2
        XCTAssertNil(a.add(Self.chunk(2, 0, of: 2, fill: 5), now: 0.1))
        XCTAssertEqual(a.abandoned, 1)
        // il pezzo perso arriva tardi: non deve completare ne' sporcare l'immagine 2
        XCTAssertNil(a.add(Self.chunk(1, 1, of: 2, fill: 1), now: 0.11))
        XCTAssertEqual(a.late, 1)
        let frame = a.add(Self.chunk(2, 1, of: 2, fill: 6), now: 0.12)
        XCTAssertEqual(frame?.id, 2)
        XCTAssertEqual(frame?.jpeg.first, 5)
        XCTAssertEqual(frame?.jpeg.last, 6)
        // un pezzo ripetuto di un'immagine gia' mostrata non ne apre una nuova
        XCTAssertNil(a.add(Self.chunk(2, 0, of: 2, fill: 5), now: 0.13))
        XCTAssertEqual(a.late, 2)
        XCTAssertEqual(a.completed, 1)
    }

    func testNumbersStartAgainOnlyAfterSilence() {
        var a = FrameAssembler()
        XCTAssertNotNil(a.add(Self.chunk(50, 0, of: 1, fill: 1), now: 0))
        // subito dopo, un numero piu' basso e' un ritardatario
        XCTAssertNil(a.add(Self.chunk(1, 0, of: 1, fill: 2), now: 0.5))
        // dopo il silenzio e' Maya ripartito: si accetta
        let again = a.add(Self.chunk(1, 0, of: 1, fill: 2), now: 0.5 + FrameAssembler.resetAfter + 0.1)
        XCTAssertEqual(again?.id, 1)
    }

    func testAStillImageIsNotShownAsLive() {
        XCTAssertEqual(ViewfinderFreshness.of(age: nil), .none)
        XCTAssertEqual(ViewfinderFreshness.of(age: 0.1), .live)
        XCTAssertEqual(ViewfinderFreshness.of(age: ViewfinderFreshness.liveFor + 0.1), .frozen)
        XCTAssertEqual(ViewfinderFreshness.of(age: ViewfinderFreshness.shownFor + 0.1), .none)
        XCTAssertEqual(ViewfinderFreshness.of(age: .infinity), .none)
    }
}
