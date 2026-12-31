// L'app VERA nel simulatore, con le pose finte della build di prova, che parla col ricevitore Python vero
// (ios/ci/pc_side.py) sulla stessa macchina. Ogni schermata va in SHOTS_DIR e fra gli allegati della prova.
// Non prova: ARKit, la camera, la rete vera, Maya. La chiave e' FINTA (il repo e' pubblico).

import XCTest

final class ScreensTests: XCTestCase {
    private let app = XCUIApplication()
    private let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
    private var shot = 0

    override func setUp() {
        continueAfterFailure = true // una schermata che manca non deve far perdere le altre
    }

    private func env(_ name: String) -> String { ProcessInfo.processInfo.environment[name] ?? "" }

    private func launch(port: String) {
        app.terminate()
        app.launchArguments = ["-MagiCAMFakePoses"]
        app.launchEnvironment = ["MAGICAM_HOST": "127.0.0.1", "MAGICAM_PORT": port, "MAGICAM_TOKEN": "123456"]
        app.launch()
    }

    private func save(_ name: String) {
        shot += 1
        let png = XCUIScreen.main.screenshot().pngRepresentation
        let file = String(format: "%02d_%@.png", shot, name)
        let attachment = XCTAttachment(data: png, uniformTypeIdentifier: "public.png")
        attachment.name = file
        attachment.lifetime = .keepAlways
        add(attachment)
        let dir = env("SHOTS_DIR")
        if !dir.isEmpty {
            try? FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
            try? png.write(to: URL(fileURLWithPath: dir).appendingPathComponent(file))
        }
    }

    /// Un avviso di sistema (rete locale, camera): lo si accetta, se c'e'.
    private func allowSystemAlert() {
        for label in ["Allow", "OK", "Allow While Using App"] {
            let button = springboard.buttons[label]
            if button.waitForExistence(timeout: 2) {
                button.tap()
                return
            }
        }
    }

    private func text(containing piece: String) -> XCUIElement {
        app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", piece)).firstMatch
    }

    @discardableResult
    private func see(_ piece: String, timeout: TimeInterval = 12, _ what: String) -> Bool {
        let found = text(containing: piece).waitForExistence(timeout: timeout)
        XCTAssertTrue(found, "non si vede «\(piece)»: \(what)")
        return found
    }

    private func tapButton(_ label: String) {
        // il modulo scorre: un bottone fuori schermo non esiste finche' non ci si arriva
        let button = app.buttons[label].firstMatch
        for step in 0..<14 {
            if button.exists && button.isHittable {
                button.tap()
                return
            }
            // si trascina nella parte BASSA dello schermo: col mirino acceso il centro e' l'immagine, che non scorre
            // (VISTO nel terzo giro: la prova restava in fondo al modulo e non trovava piu' i bottoni)
            let low = app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.9))
            let mid = app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.68))
            if step < 5 { low.press(forDuration: 0.05, thenDragTo: mid) } else { mid.press(forDuration: 0.05, thenDragTo: low) }
        }
        XCTFail("manca il bottone «\(label)»")
    }

    func testScreens() {
        // --- col codice a 6 cifre -------------------------------------------------------------------------------
        launch(port: "9000")
        XCTAssertTrue(app.buttons["Start"].waitForExistence(timeout: 20), "l'app non si e' aperta")
        save("connection")

        tapButton("Start")
        allowSystemAlert()
        if see("CONNECTED", "pose finte accettate dal ricevitore vero, col codice") { save("connected_code") }

        tapButton("Calibrate")
        if see("CALIBRATE REFUSED", "il primo Calibrate e' rifiutato dal PC finto") { save("calibrate_refused") }
        sleep(5) // l'avviso dura 4 s sul PC
        tapButton("Calibrate")
        if see("LIVE", "il secondo Calibrate passa") { save("live") }

        app.buttons.matching(NSPredicate(format: "label CONTAINS 'REC'")).firstMatch.tap()
        if see("STOP TAKE", "il PC ha confermato la registrazione") { save("rec") }
        let stopTake = app.buttons.matching(NSPredicate(format: "label CONTAINS 'STOP TAKE'")).firstMatch
        if stopTake.exists { stopTake.tap() }
        _ = app.buttons.matching(NSPredicate(format: "label CONTAINS 'REC'")).firstMatch.waitForExistence(timeout: 8)

        tapButton("35")
        if see("LENS IS SET IN MAYA", "l'obiettivo dal telefono e' rifiutato") { save("lens_is_set_in_maya") }

        tapButton("2.39")
        sleep(2)
        XCTAssertTrue(app.descendants(matching: .any)["Maya camera view"].waitForExistence(timeout: 8),
                      "il mirino non mostra l'immagine del PC")
        save("viewfinder_239_controls")
        app.swipeDown()
        app.swipeDown()
        save("viewfinder_239_top")

        // lo stato in fondo: cosa dice il simulatore di ARKit (misurato qui, la documentazione letta non lo dice)
        app.swipeUp()
        app.swipeUp()
        app.swipeUp()
        save("status_section")
        app.swipeDown()
        app.swipeDown()
        app.swipeDown()
        tapButton("Stop")

        // --- la chiave: QR senza camera, poi i 26 caratteri a mano ----------------------------------------------
        tapButton("Scan the QR from the Maya panel")
        allowSystemAlert()
        if see("Type the key by hand", "senza camera lo scanner deve mandare ai 26 caratteri") { save("qr_no_camera") }
        app.swipeDown(velocity: .fast) // chiude il foglio
        if text(containing: "Type the key by hand").exists { app.swipeDown(velocity: .fast) }

        let field = app.textFields["or type the 26-character key"]
        if field.waitForExistence(timeout: 5) {
            field.tap()
            field.typeText("NOT-A-KEY")
            tapButton("Use")
            if see("Not a MagiCAM key", "una chiave sbagliata va detta") { save("key_wrong") }
            field.tap()
            field.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: 12))
            field.typeText(env("MAGICAM_FAKE_KEY"))
            tapButton("Use")
            if see("Key saved on this iPhone", "il portachiavi del simulatore deve prendere la chiave") {
                save("key_saved")
            }
        } else {
            XCTFail("manca il campo dei 26 caratteri")
        }

        // chiave sul telefono, Maya sul codice: il telefono deve dirlo
        tapButton("Start")
        if see("No signed answer from Maya", "chiave senza risposta") { save("key_unanswered") }
        tapButton("Stop")

        // --- con la firma: la porta del ricevitore che ha la stessa chiave finta ---------------------------------
        launch(port: "9001")
        XCTAssertTrue(app.buttons["Start"].waitForExistence(timeout: 20))
        tapButton("Start")
        if see("CONNECTED", "sessione firmata fra l'app e il ricevitore vero") { save("connected_signed") }
        app.buttons.matching(NSPredicate(format: "label CONTAINS 'REC'")).firstMatch.tap()
        if see("STOP TAKE", "comando firmato accettato, stato firmato letto") { save("rec_signed") }
        let stopSigned = app.buttons.matching(NSPredicate(format: "label CONTAINS 'STOP TAKE'")).firstMatch
        if stopSigned.exists { stopSigned.tap() }
        sleep(1)
        tapButton("Stop")
        tapButton("Remove") // il simulatore torna senza chiave
    }
}
