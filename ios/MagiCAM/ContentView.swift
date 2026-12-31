// Vista operatore: host/porta/codice, Avvia, Calibra, Ricentra, Freeze, Rec, scala del moto, e i numeri VERI che
// arrivano dal PC. Freeze e Rec a video seguono i FLAG del PC quando le stats sono fresche: un interruttore locale che
// dice «freeze» mentre Maya non lo e' sarebbe un canale che mente (il v1 contava i frame con un timer).

import ARKit
import MagiCAMCore
import SwiftUI

struct ContentView: View {
    @StateObject private var manager = ARSessionManager()
    @AppStorage("magicam.host") private var host = "192.168.1.100"
    @AppStorage("magicam.port") private var port = 9000
    @AppStorage("magicam.token") private var tokenText = ""
    @State private var hasKey = KeyStore.load() != nil
    @State private var scanning = false
    @State private var keyText = ""
    @State private var keyNote = ""
    @FocusState private var keyFieldFocused: Bool
    @AppStorage("magicam.scale") private var scale = 1.0
    @AppStorage("magicam.viewfinder") private var viewfinderOn = true
    @AppStorage("magicam.frameFormat") private var frameFormat = FrameFormat.full.rawValue
    @AppStorage("magicam.safeMargins") private var safeMargins = false
    @StateObject private var browser = PCBrowser()
    // ultimo stato CHIESTO dal telefono: vale solo finche' il PC non risponde con i suoi flag
    @State private var recAsk: Bool?
    @State private var freezeAsk: Bool?
    @State private var showSettings = false
    @State private var rotation = RotationWatch()
    @Environment(\.verticalSizeClass) private var vSize

    private let haptic = UIImpactFeedbackGenerator(style: .medium)

    var body: some View {
        Group {
            // iPhone in orizzontale = classe verticale compatta: la vista da regia. In verticale resta com'era.
            if vSize == .compact {
                directorView
            } else {
                portraitView
            }
        }
        .onAppear {
            #if MAGICAM_UITEST
            // la prova nel simulatore dice dove sta il PC finto: niente di questo e' nella build Release
            if let h = TestBuild.value("MAGICAM_HOST") { host = h }
            if let p = TestBuild.value("MAGICAM_PORT").flatMap({ Int($0) }) { port = p }
            if let t = TestBuild.value("MAGICAM_TOKEN") { tokenText = t }
            #endif
            browser.start()
            manager.wantsViewfinder = viewfinderOn
        }
        .onChange(of: viewfinderOn) { on in manager.wantsViewfinder = on }
        .onReceive(manager.$stats) { s in
            // una richiesta resta «asked» finche' Maya non dice la stessa cosa
            guard let s = s else { return }
            recAsk = ConfirmedSwitch.pending(asked: recAsk, confirmed: s.flags.contains(.recording))
            freezeAsk = ConfirmedSwitch.pending(asked: freezeAsk, confirmed: s.flags.contains(.frozen))
        }
        .onDisappear { browser.stop() }
    }

    private var portraitView: some View {
        NavigationView {
            VStack(spacing: 8) {
                // R4: stato e Rec grandi in cima, leggibili col telefono in mano a braccio teso
                liveBanner
                bigRecButton
                // mirino: sotto lo stato e il Rec, che restano sempre visibili
                viewfinderView
                Form {
                    connectionSection
                    cameraSection
                    statusSection
                }
            }
            .navigationTitle("MagiCAM")
            .navigationBarTitleDisplayMode(.inline)
        }
        .navigationViewStyle(.stack)
    }

    // MARK: - regia in orizzontale

    /// L'immagine di Maya grande quanto lo schermo permette, e sopra solo cio' che serve mentre si gira. I comandi
    /// stanno ai lati, sotto i pollici, dentro l'area sicura (quindi mai sotto la Dynamic Island). Il resto e' in
    /// «Settings». NON provato su un iPhone: le misure dei bottoni sono scelte, non misurate con le mani.
    private var directorView: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            directorImage
            VStack(spacing: 4) {
                directorStrip
                Spacer()
                lensRow
            }
            .padding(.vertical, 4)
            HStack {
                VStack(spacing: 12) {
                    sideButton("Calibrate") { command(.calibrate) }
                    sideButton(freezeLabel, tint: frozen ? .orange : .white) { toggleFreeze() }
                    sideButton("Settings", enabled: true) { showSettings = true }
                }
                Spacer()
                directorRec
            }
            .padding(.horizontal, 6)
        }
        .sheet(isPresented: $showSettings) { settingsSheet }
    }

    /// Mirino assente o fermo: si VEDE, con una scritta al posto dell'immagine o sopra.
    @ViewBuilder private var directorImage: some View {
        let fresh = ViewfinderFreshness.of(age: manager.viewfinder == nil ? nil : manager.viewfinderAge)
        if viewfinderOn, fresh != .none, let image = manager.viewfinder {
            ZStack {
                Image(uiImage: image)
                    .resizable()
                    .aspectRatio(contentMode: .fit)
                    .opacity(fresh == .live ? 1 : 0.35)
                    .overlay(GeometryReader { geo in frameGuides(in: geo.size) })
                if fresh == .frozen {
                    Text("VIEWFINDER FROZEN")
                        .font(.headline)
                        .foregroundColor(.orange)
                        .padding(6)
                        .background(Color.black.opacity(0.7))
                }
            }
            .accessibilityLabel(fresh == .live ? "Maya camera view" : "Maya camera view, frozen")
        } else {
            Text(!manager.isRunning ? "STOPPED · open Settings to connect"
                : (viewfinderOn ? "NO IMAGE FROM MAYA" : "VIEWFINDER OFF"))
                .font(.system(.headline, design: .monospaced))
                .foregroundColor(.gray)
        }
    }

    private var directorStrip: some View {
        let s = live
        return VStack(spacing: 4) {
            HStack(spacing: 8) {
                Text(s.title)
                    .font(.system(size: 16, weight: .heavy, design: .rounded))
                    .lineLimit(1)
                    .layoutPriority(1)
                Text(keyProblem ?? s.detail)
                    .font(.system(.caption, design: .monospaced))
                    .lineLimit(1)
                    .minimumScaleFactor(0.6)
            }
            .foregroundColor(.white)
            .padding(.horizontal, 12)
            .frame(height: 30)
            .background(color(s.level))
            .cornerRadius(15)
            ForEach(manager.advice, id: \.self) { a in
                Text(a.text)
                    .font(.system(size: 14, weight: .heavy, design: .rounded))
                    .foregroundColor(.black)
                    .padding(.horizontal, 10)
                    .frame(height: 24)
                    .background(Color.orange)
                    .cornerRadius(12)
            }
            if let r = rotatedText {
                Text(r)
                    .font(.system(size: 14, weight: .heavy, design: .rounded))
                    .foregroundColor(.black)
                    .padding(.horizontal, 10)
                    .frame(height: 24)
                    .background(Color.orange)
                    .cornerRadius(12)
            }
        }
        .frame(maxWidth: 420)
    }

    private var lensRow: some View {
        HStack(spacing: 8) {
            ForEach([24, 35, 50, 85], id: \.self) { mm in
                smallButton("\(mm)") { command(.lensSet, value: Float(mm)) }
            }
            smallButton("Phone") { command(.lensSet, value: 0) }
        }
        .disabled(!manager.isRunning)
        .opacity(manager.isRunning ? 1 : 0.4)
    }

    private func smallButton(_ title: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(title)
                .font(.system(size: 15, weight: .bold, design: .rounded))
                .frame(minWidth: 52, minHeight: 44)
                .foregroundColor(.white)
                .background(Color.black.opacity(0.55))
                .cornerRadius(10)
                .overlay(RoundedRectangle(cornerRadius: 10).stroke(Color.white.opacity(0.6), lineWidth: 1))
        }
    }

    private func sideButton(
        _ title: String, tint: Color = .white, enabled: Bool? = nil, action: @escaping () -> Void
    ) -> some View {
        let on = enabled ?? manager.isRunning
        return Button(action: action) {
            Text(title)
                .font(.system(size: 15, weight: .bold, design: .rounded))
                .lineLimit(1)
                .minimumScaleFactor(0.6)
                .frame(width: 96, height: 50)
                .foregroundColor(tint)
                .background(Color.black.opacity(0.55))
                .cornerRadius(10)
                .overlay(RoundedRectangle(cornerRadius: 10).stroke(tint.opacity(0.7), lineWidth: 1))
        }
        .disabled(!on)
        .opacity(on ? 1 : 0.4)
    }

    private var directorRec: some View {
        Button {
            toggleRec()
        } label: {
            Text(recLabel)
                .font(.system(size: 17, weight: .black, design: .rounded))
                .multilineTextAlignment(.center)
                .lineLimit(3)
                .minimumScaleFactor(0.6)
                .padding(6)
                .frame(width: 104, height: 104)
                .foregroundColor(.white)
                .background(recording ? Color.red : Color(red: 0.35, green: 0.12, blue: 0.12))
                .clipShape(Circle())
                .overlay(Circle().stroke(recording ? Color.white : Color.red, lineWidth: recording ? 3 : 1.5))
        }
        .disabled(!manager.isRunning)
        .opacity(manager.isRunning ? 1 : 0.4)
    }

    /// Connessione, chiave, numeri: la pagina a parte della vista da regia. Sono le stesse sezioni del verticale.
    private var settingsSheet: some View {
        NavigationView {
            Form {
                connectionSection
                cameraSection
                statusSection
            }
            .navigationTitle("Settings")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") { showSettings = false }
                }
            }
        }
        .navigationViewStyle(.stack)
    }

    // MARK: - R4: banner e Rec da ripresa

    private var live: LiveStatus {
        var normal = false
        if case .normal = manager.tracking { normal = true }
        return LiveStatus.evaluate(
            running: manager.isRunning,
            link: manager.linkState,
            stats: manager.stats,
            statsAge: manager.statsAge,
            trackingNormal: normal,
            thermal: manager.thermal
        )
    }

    private func color(_ level: LiveLevel) -> Color {
        switch level {
        case .off: return Color(.systemGray)
        case .ok: return Color(red: 0.16, green: 0.72, blue: 0.38)
        case .warn: return Color(red: 0.95, green: 0.58, blue: 0.15)
        case .bad: return Color(red: 0.90, green: 0.22, blue: 0.18)
        }
    }

    /// Chiave QR senza risposta firmata: va detto QUI. VISTO nel simulatore (2026-12-31): l'avviso stava solo in fondo
    /// alla sezione Status, e il banner consigliava di controllare il codice, che con la chiave non c'entra.
    private var keyProblem: String? {
        guard manager.isRunning, manager.keyUnanswered else { return nil }
        return "No signed answer from Maya: choose QR key there, or remove the key here"
    }

    private var liveBanner: some View {
        let s = live
        return VStack(spacing: 2) {
            Text(s.title)
                .font(.system(size: 26, weight: .heavy, design: .rounded))
                .minimumScaleFactor(0.6)
                .lineLimit(1)
            Text(keyProblem ?? rotatedText ?? adviceText ?? s.detail)
                .font(.system(.subheadline, design: .monospaced))
                .minimumScaleFactor(0.7)
                .lineLimit(2)
                .multilineTextAlignment(.center)
        }
        .foregroundColor(.white)
        // altezza FISSA: con l'avviso su due righe il banner cresceva e REC si spostava sotto il dito
        .frame(maxWidth: .infinity, minHeight: 76, maxHeight: 76)
        .padding(.vertical, 12)
        .padding(.horizontal, 8)
        .background(color(s.level))
        .cornerRadius(14)
        .padding(.horizontal)
        .accessibilityElement(children: .combine)
    }

    private var bigRecButton: some View {
        Button {
            toggleRec()
        } label: {
            Text(recLabel)
                .minimumScaleFactor(0.6)
                .lineLimit(1)
                .font(.system(size: 28, weight: .black, design: .rounded))
                .frame(maxWidth: .infinity, minHeight: 64)
                .foregroundColor(.white)
                .background(recording ? Color.red : Color(red: 0.35, green: 0.12, blue: 0.12))
                .cornerRadius(16)
                .overlay(
                    RoundedRectangle(cornerRadius: 16)
                        .stroke(recording ? Color.white : Color.red, lineWidth: recording ? 3 : 1.5)
                )
        }
        .padding(.horizontal)
        .disabled(!manager.isRunning)
        .opacity(manager.isRunning ? 1 : 0.4)
    }

    // MARK: - sezioni

    /// La chiave della firma: dal QR del pannello, o i 26 caratteri a mano. Solo a sessione ferma.
    @ViewBuilder private var keyRows: some View {
        HStack {
            Text(hasKey ? "QR key: set (messages are signed)" : "QR key: none (pairing by code)")
                .font(.footnote)
            Spacer()
            if hasKey {
                Button("Remove", role: .destructive) {
                    KeyStore.remove()
                    hasKey = false
                    keyNote = ""
                }
                .buttonStyle(.borderless)
            }
        }
        .disabled(manager.isRunning)
        Button("Scan the QR from the Maya panel") { scanning = true }
            .disabled(manager.isRunning)
            .sheet(isPresented: $scanning) {
                QRScannerView(
                    onKey: { secret in
                        scanning = false
                        useKey(secret)
                    },
                    onClose: { scanning = false }
                )
            }
        HStack {
            TextField("or type the 26-character key", text: $keyText)
                .textInputAutocapitalization(.characters)
                .disableAutocorrection(true)
                .focused($keyFieldFocused)
                .submitLabel(.done)
            Button("Use") {
                // VISTO nel simulatore (2026-12-31): la tastiera restava aperta e copriva Start e la conferma
                keyFieldFocused = false
                if let secret = Signing.secret(fromText: keyText) {
                    useKey(secret)
                } else {
                    keyNote = "Not a MagiCAM key: 26 letters and digits, as shown under the QR."
                }
            }
            .buttonStyle(.borderless)
            .disabled(keyText.isEmpty)
        }
        .disabled(manager.isRunning)
        if !keyNote.isEmpty {
            Text(keyNote).font(.footnote).foregroundColor(.secondary)
        }
    }

    private func useKey(_ secret: Data) {
        hasKey = KeyStore.save(secret)
        keyText = "" // la chiave non resta scritta sullo schermo
        keyNote = hasKey ? "Key saved on this iPhone." : "The key could not be saved."
    }

    private var connectionSection: some View {
        Section("Connection") {
            TextField("Host (IP address of the PC running Maya)", text: $host)
                .keyboardType(.numbersAndPunctuation)
                .textInputAutocapitalization(.never)
                .disableAutocorrection(true)
                .disabled(manager.isRunning)
            TextField("UDP port", value: $port, format: .number.grouping(.never))
                .keyboardType(.numberPad)
                .disabled(manager.isRunning)
            TextField("Code shown on the MagiCAM panel (empty = none)", text: $tokenText)
                .keyboardType(.numberPad)
                .disabled(manager.isRunning)
            keyRows
            if !browser.found.isEmpty {
                Picker("PCs found (Bonjour)", selection: $browser.selected) {
                    Text("— type the IP —").tag(Optional<String>.none)
                    ForEach(browser.found, id: \.name) { pc in
                        Text(pc.name).tag(Optional(pc.name))
                    }
                }
                .disabled(manager.isRunning)
            } else {
                Text(browser.status).font(.footnote).foregroundColor(.secondary)
            }
            Button(manager.isRunning ? "Stop" : "Start") {
                haptic.impactOccurred()
                if manager.isRunning {
                    manager.stop()
                } else {
                    manager.token = UInt32(tokenText.trimmingCharacters(in: .whitespaces)) ?? 0
                    manager.secret = KeyStore.load() // nil = col codice, come prima
                    freezeAsk = nil
                    recAsk = nil
                    rotation.reset()
                    if let pc = browser.selectedService {
                        manager.start(endpoint: pc.endpoint)
                    } else {
                        manager.start(host: host, port: UInt16(clamping: port))
                    }
                }
            }
            .buttonStyle(.borderedProminent)
            .tint(manager.isRunning ? .red : .green)
        }
    }

    /// L'immagine della camera di Maya. Se e' ferma si vede che e' ferma; se e' troppo vecchia sparisce.
    @ViewBuilder private var viewfinderView: some View {
        let fresh = ViewfinderFreshness.of(age: manager.viewfinder == nil ? nil : manager.viewfinderAge)
        if viewfinderOn, fresh != .none, let image = manager.viewfinder {
            ZStack {
                Image(uiImage: image)
                    .resizable()
                    .aspectRatio(contentMode: .fit)
                    .opacity(fresh == .live ? 1 : 0.35)
                    .overlay(GeometryReader { geo in frameGuides(in: geo.size) })
                if fresh == .frozen {
                    Text("VIEWFINDER FROZEN")
                        .font(.headline)
                        .foregroundColor(.orange)
                        .padding(6)
                        .background(Color.black.opacity(0.7))
                }
            }
            .frame(maxHeight: 240)
            .accessibilityLabel(fresh == .live ? "Maya camera view" : "Maya camera view, frozen")
        }
    }

    /// Formato e margine di sicurezza disegnati sopra l'immagine di Maya (geometria in MagiCAMCore/FrameGuide).
    @ViewBuilder private func frameGuides(in size: CGSize) -> some View {
        let aspect = FrameFormat(rawValue: frameFormat)?.aspect
        let frame = FrameGuide.rect(width: Double(size.width), height: Double(size.height), aspect: aspect)
        ZStack {
            if aspect != nil {
                Path { p in
                    p.addRect(CGRect(origin: .zero, size: size))
                    p.addRect(frame)
                }
                .fill(Color.black.opacity(0.6), style: FillStyle(eoFill: true))
                Path { p in p.addRect(frame) }.stroke(Color.white, lineWidth: 1)
            }
            if safeMargins {
                Path { p in p.addRect(FrameGuide.inset(frame, fraction: FrameGuide.safeFraction)) }
                    .stroke(Color.white.opacity(0.7), style: StrokeStyle(lineWidth: 1, dash: [4, 4]))
            }
        }
        .allowsHitTesting(false)
    }

    private var cameraSection: some View {
        Section("Camera") {
            Toggle("Viewfinder (Maya camera view)", isOn: $viewfinderOn)
            Picker("Frame", selection: $frameFormat) {
                ForEach(FrameFormat.allCases, id: \.rawValue) { f in Text(f.rawValue).tag(f.rawValue) }
            }
            .pickerStyle(.segmented)
            Toggle("Safe margin (90%)", isOn: $safeMargins)
            HStack {
                Button("Calibrate") { command(.calibrate) }
                Spacer()
                Button("Recenter") { command(.recenter) }
                Spacer()
                Button(freezeLabel) { toggleFreeze() }
                .lineLimit(1)
                .tint(frozen ? .orange : .accentColor)
            }
            .buttonStyle(.bordered)
            .disabled(!manager.isRunning)

            // Obiettivi: passano solo se nel pannello di Maya c'e' «Lens: from the phone» (altrimenti lo dice il banner)
            HStack {
                Text("Lens")
                Spacer()
                ForEach([24, 35, 50, 85], id: \.self) { mm in
                    Button("\(mm)") { command(.lensSet, value: Float(mm)) }
                }
                Button("Phone") { command(.lensSet, value: 0) }
            }
            .buttonStyle(.bordered)
            .disabled(!manager.isRunning)

            VStack(alignment: .leading, spacing: 4) {
                HStack {
                    Text("Motion scale")
                    Spacer()
                    Text(scaleLabel).font(.system(.body, design: .monospaced)).foregroundColor(.secondary)
                }
                // 0,1x (miniatura) … 10x (gru): scala logaritmica; il PC ri-ancora senza salto a ogni cambio
                Slider(value: $scale.logarithmic, in: log10(0.1)...log10(10.0), step: 0.05) { editing in
                    if !editing {
                        command(.scaleSet, value: Float(scale))
                    }
                }
                .disabled(!manager.isRunning)
            }
        }
    }

    private var statusSection: some View {
        Section("Status") {
            #if MAGICAM_UITEST
            row("ARKit world tracking here", ARWorldTrackingConfiguration.isSupported ? "supported" : "NOT supported")
            #endif
            row("Network", linkText)
            row("Tracking ARKit", ARSessionManager.describe(manager.tracking))
            row("Shooting advice", adviceText ?? "none")
            row("Video format", manager.videoFormat)
            if !manager.videoFormatsAvailable.isEmpty {
                Text("Available: \(manager.videoFormatsAvailable)").font(.footnote).foregroundColor(.secondary)
            }
            row("Packets sent", "\(manager.framesSent)")
            if let s = freshStats {
                row("Received by the PC", "\(s.received)")
                row("Lost", "\(s.lost)")
                row("Extra delay (not latency)", String(format: "%.0f ms", s.latencyMs))
                row("Maya", mayaText(s.flags))
            } else {
                row("From the PC", manager.isRunning ? "no reply (freeze and rec not confirmed)" : "—")
            }
            if manager.isRunning && manager.keyUnanswered {
                Text("No signed answer from Maya. This phone uses a QR key: choose QR key in the MagiCAM panel, "
                    + "or remove the key here to pair by code.")
                    .font(.footnote)
                    .foregroundColor(.orange)
            }
            if let n = manager.notice {
                Text(n).font(.footnote).foregroundColor(.orange)
            }
        }
    }

    // MARK: - stato derivato

    /// Le stats del PC valgono per 3 s: dopo, il PC e' «muto» e si mostra solo cio' che il telefono ha chiesto.
    private var freshStats: StatsMessage? {
        guard let s = manager.stats, manager.statsAge < 3 else { return nil }
        return s
    }

    /// Lo stato fresco di Maya, o nil se Maya non risponde: la regola sta in MagiCAMCore/Director.swift.
    private var recState: ConfirmedSwitch {
        ConfirmedSwitch.evaluate(
            confirmed: freshStats.map { $0.flags.contains(.recording) },
            asked: manager.isRunning ? recAsk : nil
        )
    }

    private var freezeState: ConfirmedSwitch {
        ConfirmedSwitch.evaluate(
            confirmed: freshStats.map { $0.flags.contains(.frozen) },
            asked: manager.isRunning ? freezeAsk : nil
        )
    }

    /// Registra SOLO se lo dice uno stato fresco di Maya. VISTO nel simulatore (2026-12-31): senza risposta il
    /// pulsante diventava STOP TAKE per la sola richiesta, cioe' diceva che registrava quando nessuno lo sapeva.
    private var recording: Bool { recState == .on }
    private var frozen: Bool { freezeState == .on }

    /// Anche lo stop e il rilascio chiesti senza risposta si dicono: prima tornavano a «REC» e «Freeze», cioe'
    /// dicevano «fermo» quando Maya poteva stare ancora registrando.
    private var recLabel: String {
        switch recState {
        case .on: return "■  STOP TAKE"
        case .askedOn: return "REC ASKED · NO REPLY"
        case .askedOff: return "STOP ASKED · NO REPLY"
        case .off: return "●  REC"
        }
    }

    private var freezeLabel: String {
        switch freezeState {
        case .on: return "Release"
        case .askedOn: return "Freeze asked"
        case .askedOff: return "Release asked"
        case .off: return "Freeze"
        }
    }

    private func toggleRec() {
        let next = recState.nextAsk
        recAsk = next
        command(next ? .recStart : .recStop)
    }

    private func toggleFreeze() {
        let next = freezeState.nextAsk
        freezeAsk = next
        command(next ? .freeze : .unfreeze)
    }

    /// Il verso del telefono come lo vede l'interfaccia: 0 verticale, 1 orizzontale. Non distingue i due
    /// orizzontali (sinistra e destra): girarlo di mezzo giro non da' l'avviso. Aperto.
    private var quarter: Int { vSize == .compact ? 1 : 0 }

    /// Ruotato dopo Calibrate (il tocco su Calibrate, non la conferma di Maya): MagiCAMCore/Director.swift.
    private var rotatedText: String? {
        manager.isRunning && rotation.rotated(now: quarter) ? RotationWatch.text : nil
    }

    /// Gli avvisi di ARKit (poca luce, pochi dettagli, troppo veloce), solo mentre il telefono trasmette.
    private var adviceText: String? {
        guard manager.isRunning, !manager.advice.isEmpty else { return nil }
        return manager.advice.map(\.text).joined(separator: " · ")
    }

    private var scaleLabel: String {
        scale >= 1 ? String(format: "%.1fx", scale) : String(format: "1:%.0f", 1.0 / scale)
    }

    private var linkText: String {
        switch manager.linkState {
        case .idle: return "stopped"
        case .connecting: return "connecting…"
        case .ready: return "ready"
        case .failed(let why): return "error: \(why)"
        }
    }

    private func command(_ c: CommandCode, value: Float = 0) {
        haptic.impactOccurred()
        if c == .calibrate { rotation.calibrated(quarter: quarter) }
        manager.send(c, value: value)
    }

    private func mayaText(_ f: StatsFlags) -> String {
        var parts: [String] = []
        parts.append(f.contains(.calibrated) ? "calibrated" : "NOT calibrated")
        if f.contains(.frozen) { parts.append("frozen") }
        if f.contains(.recording) { parts.append("recording") }
        if f.contains(.trackingBad) { parts.append("tracking lost") }
        return parts.joined(separator: " · ")
    }

    private func row(_ label: String, _ value: String) -> some View {
        HStack {
            Text(label)
            Spacer()
            Text(value).foregroundColor(.secondary).font(.system(.body, design: .monospaced))
        }
    }
}

private extension Binding where Value == Double {
    /// Slider in log10: il valore salvato resta lineare (la scala vera), il cursore si muove in decadi.
    var logarithmic: Binding<Double> {
        Binding<Double>(
            get: { log10(Swift.max(self.wrappedValue, 1e-6)) },  // `max` nudo = membro dinamico del Binding
            set: { self.wrappedValue = pow(10.0, $0) }
        )
    }
}

struct ContentView_Previews: PreviewProvider {
    static var previews: some View {
        ContentView()
    }
}
