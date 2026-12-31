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
    /// `firstWait`: quanto aspettare «Allow». Nell'ottavo giro quello della camera e' arrivato dopo i 2 s.
    private func allowSystemAlert(firstWait: TimeInterval = 2) {
        for label in ["Allow", "OK", "Allow While Using App"] {
            let button = springboard.buttons[label]
            if button.waitForExistence(timeout: label == "Allow" ? firstWait : 2) {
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

    /// Il modulo che scorre (sotto banner, REC e mirino): i gesti si fanno li', non al centro dello schermo, dove
    /// col mirino acceso c'e' l'immagine che non scorre (per questo il terzo e il quarto giro erano rossi).
    private var form: XCUIElement {
        let c = app.collectionViews.firstMatch
        return c.exists ? c : app.tables.firstMatch
    }

    /// Trascina il modulo di un passo corto e si ferma li', senza inerzia. Nel quinto giro swipeUp e swipeDown, col
    /// mirino acceso (modulo alto un terzo dello schermo), saltavano da cima a fondo: «Stop», a meta', non si vedeva mai.
    /// Il dito sta sul margine sinistro, fuori dalle righe, per non toccare cursori e campi.
    private func scrollForm(down: Bool) {
        let from = form.coordinate(withNormalizedOffset: CGVector(dx: 0.02, dy: down ? 0.85 : 0.25))
        let to = form.coordinate(withNormalizedOffset: CGVector(dx: 0.02, dy: down ? 0.25 : 0.85))
        from.press(forDuration: 0.05, thenDragTo: to, withVelocity: .default, thenHoldForDuration: 0.2)
    }

    private func tapButton(_ label: String) {
        // il modulo scorre: un bottone fuori schermo non esiste finche' non ci si arriva
        let button = app.buttons[label].firstMatch
        for step in 0..<36 {
            if button.exists && button.isHittable {
                button.tap()
                return
            }
            scrollForm(down: step < 12)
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

        // Freeze: «Release» solo perche' il PC lo conferma, e poi si torna indietro
        tapButton("Freeze")
        XCTAssertTrue(app.buttons["Release"].waitForExistence(timeout: 8), "il PC conferma il freeze: Release")
        save("freeze_confirmed")
        tapButton("Release")
        XCTAssertTrue(app.buttons["Freeze"].waitForExistence(timeout: 8), "il PC conferma il rilascio: Freeze")

        tapButton("2.39")
        sleep(2)
        // nel sesto giro il tocco non aveva preso e la schermata mostrava «Full», senza che la prova lo dicesse
        let ratio = app.buttons["2.39"].firstMatch
        if !ratio.isSelected { tapButton("2.39"); sleep(1) }
        XCTAssertTrue(ratio.isSelected, "il formato 2.39 non e' scelto")
        XCTAssertTrue(app.descendants(matching: .any)["Maya camera view"].waitForExistence(timeout: 8),
                      "il mirino non mostra l'immagine del PC")
        save("viewfinder_239_controls")
        form.swipeDown()
        form.swipeDown()
        save("viewfinder_239_top")

        // lo stato in fondo: cosa dice il simulatore di ARKit (misurato qui, la documentazione letta non lo dice)
        form.swipeUp()
        form.swipeUp()
        form.swipeUp()
        save("status_section")
        form.swipeDown()
        form.swipeDown()
        form.swipeDown()
        tapButton("Stop")

        // --- la chiave: QR senza camera, poi i 26 caratteri a mano ----------------------------------------------
        tapButton("Scan the QR from the Maya panel")
        allowSystemAlert(firstWait: 40)
        if see("Type the key by hand", "senza camera lo scanner deve mandare ai 26 caratteri") { save("qr_no_camera") }
        tapButton("Close")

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

        // --- nessun PC: REC non deve dire che registra ------------------------------------------------------------
        tapButton("Remove")
        launch(port: "9009") // qui non ascolta nessuno
        XCTAssertTrue(app.buttons["Start"].waitForExistence(timeout: 20))
        tapButton("Start")
        sleep(4)
        app.buttons.matching(NSPredicate(format: "label CONTAINS 'REC'")).firstMatch.tap()
        if see("REC ASKED", "senza risposta di Maya il pulsante dice che ha chiesto, non che registra") {
            save("rec_asked_no_reply")
        }
        XCTAssertFalse(text(containing: "STOP TAKE").exists, "senza Maya il pulsante NON deve dire STOP TAKE")
        tapButton("Freeze")
        if see("Freeze asked", "senza risposta di Maya il pulsante dice che ha chiesto, non che e' fermo") {
            save("freeze_asked")
        }
        XCTAssertFalse(app.buttons["Release"].exists, "senza Maya il pulsante NON deve dire Release")
        tapButton("Stop")
        // la chiave di nuovo, per la sessione firmata
        let again = app.textFields["or type the 26-character key"]
        if again.waitForExistence(timeout: 5) {
            again.tap()
            again.typeText(env("MAGICAM_FAKE_KEY"))
            tapButton("Use")
        }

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
