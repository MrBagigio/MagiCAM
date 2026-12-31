// ARKit -> pacchetti MagiCAM. OGNI frame viene inviato (nessuna soglia che zittisce il telefono da fermo),
// con il timestamp del sensore, lo stato del tracking e le intrinseche. Le statistiche a video sono SOLO
// quelle che il PC rimanda (StatsMessage): il telefono conta solo quanti pacchetti ha spedito.

import ARKit
import Combine
import Foundation
import MagiCAMCore
import Network
import UIKit

final class ARSessionManager: NSObject, ObservableObject, ARSessionDelegate {
    /// R4: mentre trasmette, il blocco automatico dello schermo e' spento. Prima l'app non lo toccava: tenendo il
    /// telefono senza toccare lo schermo, allo scadere del blocco l'app andava in sottofondo e ARKit si fermava.
    @Published var isRunning = false {
        didSet {
            let on = isRunning
            DispatchQueue.main.async { UIApplication.shared.isIdleTimerDisabled = on }
        }
    }

    /// R4: `ProcessInfo.ThermalState.rawValue` (0 nominale … 3 critico): il banner avvisa prima che iOS rallenti.
    @Published var thermal: Int = ProcessInfo.processInfo.thermalState.rawValue
    @Published var linkState: UDPLink.State = .idle
    @Published var framesSent: UInt32 = 0
    @Published var tracking: ARCamera.TrackingState = .notAvailable
    @Published var stats: StatsMessage?
    @Published var statsAge: TimeInterval = .infinity
    @Published var notice: String?
    /// Avvisi prima e durante la ripresa: poca luce, pochi dettagli, troppo veloce (MagiCAMCore/Director.swift).
    @Published var advice: [ShootingAdvice] = []
    private var advisor = ShootingAdvisor()
    private var lastAdvice: [ShootingAdvice] = []
    /// Mirino: l'ultima immagine intera della camera di Maya, e da quanto e' arrivata.
    @Published var viewfinder: UIImage?
    @Published var viewfinderAge: TimeInterval = .infinity
    /// Chiede l'immagine al PC, una volta al secondo col PING. Un PC di prima non conosce la richiesta e la scarta.
    var wantsViewfinder = true
    /// Il formato video scelto (fps e risoluzione) e quelli che il telefono offre: a video, per sapere a quanti Hz
    /// arrivano le pose senza misurarlo ogni volta dal PC.
    @Published var videoFormat: String = "—"
    @Published var videoFormatsAvailable: String = ""

    /// Token di pairing (F4.1). 0 = nessuno; il PC puo' rifiutare i comandi senza token.
    var token: UInt32 = 0
    /// La chiave della firma (v3), dal portachiavi. nil = protocollo di prima, col codice. Si legge a Start.
    var secret: Data?
    /// La firma per questa corsa: saluto, numero di sessione, chiavi. Toccata da piu' code: sempre sotto `signLock`.
    private var signed: SignedSession?
    private let signLock = NSLock()
    /// I comandi partono da piu' code (lo schermo, il saluto del collegamento): il numero si prende sotto lucchetto,
    /// perche' con la firma un numero gia' usato e' un ripetuto e il comando si perderebbe.
    private let seqLock = NSLock()
    private var signedSince: TimeInterval = 0
    /// C'e' la chiave ma il PC non ha mai risposto col numero di sessione: di solito Maya e' su «6-digit code».
    @Published var keyUnanswered = false

    private let session = ARSession()
    /// Solo nella build di prova: se c'e', le pose vengono da qui e ARKit non parte.
    private var otherSource: PoseSource?
    private let link = UDPLink()
    private var poseSeq: UInt32 = 0
    private var commandSeq: UInt32 = 0
    private var lastStatsUptime: TimeInterval = 0
    private var lastFrameUptime: TimeInterval = 0
    private var assembler = FrameAssembler() // usato solo dalla coda del collegamento
    /// Il JPEG del mirino si apre su una coda sua: ne' il main thread ne' la coda della rete aspettano.
    private let decodeQueue = DispatchQueue(label: "magicam.viewfinder.decode", qos: .userInitiated)
    private let decodeGate = BusyGate()
    private var interruption = InterruptionTracker()
    private var uiFrameCounter = 0
    private var framesSinceLastPing = 0
    private var lastPingUptime: TimeInterval = 0
    private var framesPerPing = 60 // un PING al secondo: agli fps del formato scelto

    override init() {
        super.init()
        session.delegate = self
        link.onState = { [weak self] st in
            DispatchQueue.main.async { self?.linkState = st }
        }
        link.onReceive = { [weak self] data in
            self?.handleFromLink(data)
        }
        // Il PING col codice parte quando la connessione e' PRONTA, e prima di ogni posa: mandato subito dopo
        // `connect` veniva scartato (link non pronto) e le prime pose arrivavano «non abbinate» (31 il 2026-10-16).
        link.greeting = { [weak self] in
            self?.helloData() ?? Data()
        }
        NotificationCenter.default.addObserver(
            forName: ProcessInfo.thermalStateDidChangeNotification, object: nil, queue: .main
        ) { [weak self] _ in
            self?.thermal = ProcessInfo.processInfo.thermalState.rawValue
        }
    }

    // MARK: - ciclo di vita

    func start(host: String, port: UInt16) {
        start(connecting: { $0.connect(host: host, port: port) })
    }

    func start(endpoint: NWEndpoint) {
        start(connecting: { $0.connect(to: endpoint) })
    }

    private func start(connecting: (UDPLink) -> Void) {
        poseSeq = 0
        framesSinceLastPing = 0
        signLock.lock()
        // una corsa nuova a ogni Start: chiavi nuove, e il PC riparte a contare i ripetuti
        signed = secret.map { SignedSession(secret: $0, runId: UInt32.random(in: 1...UInt32.max)) }
        signedSince = ProcessInfo.processInfo.systemUptime
        signLock.unlock()
        connecting(link)
        #if MAGICAM_UITEST
        if TestBuild.fakePoses {
            let source = FakePoseSource()
            source.onPose = { [weak self] pose in self?.emit(pose) }
            otherSource = source
            tracking = .normal
            videoFormat = "fake poses (test build)"
            isRunning = true
            notice = nil
            // la luce finta della prova: senza la variabile non c'e' stima, come senza ARKit
            updateAdvice(light: TestBuild.value("MAGICAM_FAKE_LIGHT").flatMap { Double($0) }, reason: .none)
            source.start()
            return
        }
        #endif
        let config = ARWorldTrackingConfiguration()
        config.worldAlignment = .gravity
        chooseVideoFormat(for: config)
        session.run(config, options: [.resetTracking, .removeExistingAnchors])
        isRunning = true
        notice = nil
        // niente PING qui: lo manda UDPLink a .ready (greeting), prima della prima posa
    }

    /// Il formato a fps piu' alti (a parita', piu' pixel) fra quelli della fotocamera posteriore: il default di
    /// ARKit su questo iPhone e' a 30 fps.
    private func chooseVideoFormat(for config: ARWorldTrackingConfiguration) {
        let formats = ARWorldTrackingConfiguration.supportedVideoFormats.filter { $0.captureDevicePosition == .back }
        let candidates = formats.map {
            VideoFormatCandidate(
                framesPerSecond: $0.framesPerSecond,
                width: Int($0.imageResolution.width),
                height: Int($0.imageResolution.height)
            )
        }
        if let i = VideoFormatPicker.bestIndex(candidates) {
            config.videoFormat = formats[i]
            videoFormat = candidates[i].label
            framesPerPing = Swift.max(1, candidates[i].framesPerSecond)
        } else {
            let f = config.videoFormat
            videoFormat = "default ARKit: \(f.framesPerSecond) fps · \(Int(f.imageResolution.width))×\(Int(f.imageResolution.height))"
            framesPerPing = Swift.max(1, f.framesPerSecond)
        }
        videoFormatsAvailable = candidates.map(\.label).joined(separator: ", ")
    }

    func stop() {
        otherSource?.stop()
        otherSource = nil
        session.pause()
        link.disconnect()
        isRunning = false
        advisor = ShootingAdvisor()
        lastAdvice = []
        advice = []
        // a sessione ferma l'eta' non si aggiorna piu': un'immagine rimasta li' sembrerebbe viva
        viewfinder = nil
        viewfinderAge = .infinity
    }

    // MARK: - comandi

    func send(_ command: CommandCode, value: Float = 0) {
        if command == .ping {
            link.send(helloData()) // con la firma il PING e' il saluto, e il PC risponde col numero di sessione
        } else {
            transmit(commandData(command, value: value))
        }
    }

    /// Il PING: col codice se non c'e' una chiave, firmato con la chiave fissa se c'e'.
    private func helloData() -> Data {
        signLock.lock()
        let session = signed
        signLock.unlock()
        guard let session = session else { return commandData(.ping) }
        return session.hello(seq: nextCommandSeq(), tSensor: ProcessInfo.processInfo.systemUptime)
    }

    /// Manda un datagramma: com'e' senza chiave, firmato con la chiave. Senza numero di sessione non parte.
    private func transmit(_ plain: Data) {
        signLock.lock()
        let session = signed
        signLock.unlock()
        guard let session = session else {
            link.send(plain)
            return
        }
        if let sealed = session.seal(plain) { link.send(sealed) }
    }

    /// Cio' che arriva dal PC: con la chiave si accetta solo il firmato di questa sessione.
    private func handleFromLink(_ data: Data) {
        signLock.lock()
        guard signed != nil else {
            signLock.unlock()
            handleIncoming(data)
            return
        }
        if Signing.isSession(data) {
            _ = signed?.offer(data)
            signLock.unlock()
            return
        }
        let plain = signed?.openFresh(data) // firmato E non ripetuto
        signLock.unlock()
        if let plain = plain { handleIncoming(plain) }
    }

    private func nextCommandSeq() -> UInt32 {
        seqLock.lock()
        defer { seqLock.unlock() }
        commandSeq &+= 1
        return commandSeq
    }

    private func commandData(_ command: CommandCode, value: Float = 0) -> Data {
        let m = CommandMessage(
            seq: nextCommandSeq(),
            tSensor: ProcessInfo.processInfo.systemUptime,
            command: command,
            token: token,
            value: value
        )
        return PoseEncoder.encode(m)
    }

    // MARK: - ARSessionDelegate

    func session(_ session: ARSession, didUpdate frame: ARFrame) {
        let camera = frame.camera
        let (state, reason) = Self.code(for: camera.trackingState)
        let t = camera.transform
        let position = SIMD3<Float>(t.columns.3.x, t.columns.3.y, t.columns.3.z)
        let q = simd_quatf(t) // rotazione della 4x4 (nessuna scala in ARKit), (ix, iy, iz, r) = (x, y, z, w)
        let resolution = camera.imageResolution
        let message = PoseMessage(
            seq: poseSeq,
            tSensor: frame.timestamp,
            trackingState: state,
            trackingReason: reason,
            position: position,
            quaternion: q.vector,
            focalPx: camera.intrinsics.columns.0.x,
            imageWidth: UInt16(clamping: Int(resolution.width)),
            imageHeight: UInt16(clamping: Int(resolution.height)),
            exposureOffset: camera.exposureOffset
        )
        updateAdvice(light: frame.lightEstimate.map { Double($0.ambientIntensity) }, reason: reason)
        emit(message)
    }

    /// La regola e' in MagiCAMCore; qui si pubblica solo quando l'avviso cambia, non a ogni fotogramma.
    private func updateAdvice(light: Double?, reason: TrackingReasonCode) {
        let now = advisor.evaluate(ambientIntensity: light, reason: reason)
        guard now != lastAdvice else { return }
        lastAdvice = now
        DispatchQueue.main.async { self.advice = now }
    }

    /// Una posa, da ARKit o dalla sorgente finta della build di prova: numero, invio, PING e schermo.
    private func emit(_ pose: PoseMessage) {
        // Il PING va col TEMPO, non col numero di pose, e PRIMA della posa. Con «ogni 60 pose», dopo una pausa piu'
        // lunga dell'abbinamento del PC (3 s) le pose ripartivano prima del PING e si perdevano: nel simulatore
        // 80-86 «non abbinate» a meta' sessione (2026-12-31); la regola del PC e' in tests/test_hardening.py.
        let now = ProcessInfo.processInfo.systemUptime
        if now - lastPingUptime >= 1.0 {
            lastPingUptime = now
            send(.ping)
            send(.viewfinder, value: wantsViewfinder ? 1 : 0)
        }
        var message = pose
        message.seq = poseSeq
        poseSeq &+= 1
        transmit(PoseEncoder.encode(message))


        uiFrameCounter += 1
        if uiFrameCounter % 15 == 0 { // 4 Hz di aggiornamento della UI: non il flusso dei pacchetti
            let sent = poseSeq
            let age = ProcessInfo.processInfo.systemUptime - lastStatsUptime
            let frameAge = ProcessInfo.processInfo.systemUptime - lastFrameUptime
            signLock.lock()
            let waiting = signed.map { !$0.ready } ?? false
            signLock.unlock()
            let unanswered = waiting && ProcessInfo.processInfo.systemUptime - signedSince > 3
            DispatchQueue.main.async {
                self.keyUnanswered = unanswered
                self.framesSent = sent
                self.statsAge = age
                self.viewfinderAge = frameAge
            }
        }
    }

    func session(_ session: ARSession, cameraDidChangeTrackingState camera: ARCamera) {
        let st = camera.trackingState
        DispatchQueue.main.async { self.tracking = st }
        let relocalizing: Bool
        if case .limited(.relocalizing) = st { relocalizing = true } else { relocalizing = false }
        let normal: Bool
        if case .normal = st { normal = true } else { normal = false }
        // Nessun comando al PC: riancora da solo (misurato). Vedi MagiCAMCore/Interruption.swift.
        show(interruption.handle(.tracking(normal: normal, relocalizing: relocalizing)))
    }

    func session(_ session: ARSession, didFailWithError error: Error) {
        DispatchQueue.main.async {
            self.notice = "ARKit: \(error.localizedDescription)"
            self.isRunning = false
        }
    }

    func sessionWasInterrupted(_ session: ARSession) {
        show(interruption.handle(.interrupted))
    }

    func sessionInterruptionEnded(_ session: ARSession) {
        show(interruption.handle(.interruptionEnded))
    }

    private func show(_ outcome: InterruptionTracker.Outcome) {
        guard let text = outcome.notice else { return }
        DispatchQueue.main.async { self.notice = text }
    }

    func sessionShouldAttemptRelocalization(_ session: ARSession) -> Bool {
        true
    }

    // MARK: - dal PC

    private func handleIncoming(_ data: Data) {
        if let s = try? PoseEncoder.decodeStats(data) {
            lastStatsUptime = ProcessInfo.processInfo.systemUptime
            DispatchQueue.main.async {
                self.stats = s
                self.statsAge = 0
            }
            return
        }
        // mirino: un pezzo d'immagine. Si mostra solo l'immagine intera, e solo se e' un JPEG leggibile.
        guard let chunk = try? PoseEncoder.decodeFrameChunk(data) else { return }
        let now = ProcessInfo.processInfo.systemUptime
        guard let frame = assembler.add(chunk, now: now) else { return }
        // `UIImage(data:)` da solo NON apre il JPEG: lo fa il primo disegno, sul main thread. Con immagini piu'
        // grandi e fino a 25 al secondo si apre qui (`preparingForDisplay`), e quelle che arrivano mentre una si
        // apre si scartano: meglio saltarne una che mostrarle tutte in ritardo. NON misurato su un iPhone.
        guard decodeGate.enter() else { return }
        let jpeg = frame.jpeg
        decodeQueue.async { [weak self] in
            let image = UIImage(data: jpeg).map { $0.preparingForDisplay() ?? $0 }
            self?.decodeGate.leave()
            guard let self = self, let image = image else { return }
            self.lastFrameUptime = now
            DispatchQueue.main.async {
                guard self.isRunning else { return } // arrivata dopo Stop: non deve sembrare viva
                self.viewfinder = image
                self.viewfinderAge = 0
            }
        }
    }

    // MARK: - mappe

    static func code(for state: ARCamera.TrackingState) -> (TrackingStateCode, TrackingReasonCode) {
        switch state {
        case .normal:
            return (.normal, .none)
        case .notAvailable:
            return (.notAvailable, .none)
        case .limited(let reason):
            switch reason {
            case .initializing: return (.limited, .initializing)
            case .relocalizing: return (.limited, .relocalizing)
            case .excessiveMotion: return (.limited, .excessiveMotion)
            case .insufficientFeatures: return (.limited, .insufficientFeatures)
            @unknown default: return (.limited, .none)
            }
        }
    }

    static func describe(_ state: ARCamera.TrackingState) -> String {
        switch state {
        case .normal: return "normal"
        case .notAvailable: return "not available"
        case .limited(.initializing): return "limited: initializing"
        case .limited(.relocalizing): return "limited: relocalizing"
        case .limited(.excessiveMotion): return "limited: too much motion"
        case .limited(.insufficientFeatures): return "limited: not enough detail in view"
        case .limited: return "limited"
        }
    }
}
