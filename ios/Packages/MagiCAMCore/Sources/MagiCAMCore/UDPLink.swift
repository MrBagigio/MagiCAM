// Collegamento UDP col PC (Network.framework). Manda datagrammi e riceve le stats che il PC rimanda allo
// stesso mittente. Tutto su una coda propria; chi vuole la UI aggiorna sul main thread.
// Sta in MagiCAMCore (non nell'app) perche' l'ordine «saluto prima delle pose» si prova con `swift test`
// su un socket in loopback: Network.framework c'e' anche su macOS.

import Foundation
import Network

public final class UDPLink {
    public enum State: Equatable {
        case idle
        case connecting
        case ready
        case failed(String)
    }

    private let queue = DispatchQueue(label: "io.github.mrbagigio.magicam.udp", qos: .userInteractive)
    // `state` lo scrive la coda della connessione e lo legge chi spedisce (il delegate di ARKit): sotto lock,
    // e sotto lo STESSO lock il saluto a .ready e ogni send, cosi' nessuna posa entra in coda prima del saluto.
    private let lock = NSLock()
    private var connection: NWConnection?
    private var receiving = false // un solo giro di ricezione per connessione, anche se torna .ready piu' volte
    /// Quanto si aspetta prima di riaprire una connessione guasta.
    private static let reopenAfter: TimeInterval = 1
    private var _state: State = .idle

    public var state: State {
        lock.lock()
        defer { lock.unlock() }
        return _state
    }

    public var onReceive: ((Data) -> Void)?
    public var onState: ((State) -> Void)?
    /// Il primo datagramma di ogni connessione pronta (il PING col codice, F4.1). Mandato a OGNI passaggio a
    /// .ready (anche dopo un .waiting), prima di qualunque altro: prima di .ready `send` scarta, quindi un PING
    /// spedito subito dopo `connect` andava perso e le pose arrivavano al PC «non abbinate» (31 il 2026-10-16).
    public var greeting: (() -> Data)?

    public init() {}

    public func connect(host: String, port: UInt16) {
        guard let nwPort = NWEndpoint.Port(rawValue: port) else {
            setState(.failed("invalid port"))
            return
        }
        connect(to: .hostPort(host: NWEndpoint.Host(host), port: nwPort))
    }

    /// Anche un endpoint Bonjour (`.service`): Network.framework lo risolve da solo.
    public func connect(to endpoint: NWEndpoint) {
        disconnect()
        open(endpoint, replacing: nil)
    }

    /// Con `old` la sostituzione e' un passo solo sotto lock: uno Stop arrivato intanto vince, e non si riapre.
    private func open(_ endpoint: NWEndpoint, replacing old: NWConnection?) {
        let conn = NWConnection(to: endpoint, using: .udp)
        conn.stateUpdateHandler = { [weak self, weak conn] st in
            guard let self = self, let conn = conn else { return }
            self.handle(st, from: conn)
        }
        lock.lock()
        if let old = old, old !== connection {
            lock.unlock()
            return
        }
        connection = conn
        receiving = false
        lock.unlock()
        old?.cancel()
        setState(.connecting, from: conn)
        conn.start(queue: queue)
    }

    /// La connessione in uso. Interna, come `handle`: i test le passano un guasto che in loopback non capita da solo.
    var current: NWConnection? {
        lock.lock()
        defer { lock.unlock() }
        return connection
    }

    func handle(_ st: NWConnection.State, from conn: NWConnection) {
        // Gli avvisi di una connessione gia' sostituita non contano: il suo .cancelled arriva anche dopo che la
        // nuova e' pronta, e la spegneva.
        guard conn === current else { return }
        switch st {
        case .setup, .preparing:
            setState(.connecting, from: conn)
        case .ready:
            becomeReady(conn)
            startReceiving(conn)
        case .waiting(let err): // torna .ready da sola quando la rete c'e'
            setState(.failed(err.localizedDescription), from: conn)
        case .failed(let err): // definitivo per Network.framework: ne serve una nuova
            setState(.failed(err.localizedDescription), from: conn)
            reopenLater(conn)
        case .cancelled:
            setState(.idle, from: conn)
        @unknown default:
            break
        }
    }

    public func disconnect() {
        lock.lock()
        let conn = connection
        connection = nil
        lock.unlock()
        conn?.cancel()
        setState(.idle)
    }

    /// Spedisce solo a connessione pronta e DOPO il saluto; prima scarta (e restituisce false).
    @discardableResult
    public func send(_ data: Data) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        guard let conn = connection, _state == .ready else { return false }
        conn.send(content: data, completion: .contentProcessed { _ in })
        return true
    }

    private func becomeReady(_ conn: NWConnection) {
        lock.lock()
        guard conn === connection else { // una connessione gia' sostituita da un connect successivo
            lock.unlock()
            return
        }
        if let hello = greeting?() {
            conn.send(content: hello, completion: .contentProcessed { _ in })
        }
        _state = .ready
        lock.unlock()
        onState?(.ready)
    }

    /// Riapre verso lo stesso indirizzo, se nel frattempo nessuno ha premuto Stop o si e' collegato altrove.
    private func reopenLater(_ conn: NWConnection) {
        queue.asyncAfter(deadline: .now() + Self.reopenAfter) { [weak self, weak conn] in
            guard let self = self, let conn = conn else { return }
            self.open(conn.endpoint, replacing: conn)
        }
    }

    private func startReceiving(_ conn: NWConnection) {
        lock.lock()
        let start = conn === connection && !receiving
        if start { receiving = true }
        lock.unlock()
        if start { receiveNext(conn) }
    }

    private func receiveNext(_ conn: NWConnection) {
        conn.receiveMessage { [weak self, weak conn] data, _, _, error in
            guard let self = self, let conn = conn else { return }
            self.received(data, self.receiveError(error), from: conn)
        }
    }

    /// L'errore di una ricezione finita. Interna: un test ci mette un errore che in loopback non capita da solo.
    var receiveError: (NWError?) -> NWError? = { $0 }

    private func received(_ data: Data?, _ error: NWError?, from conn: NWConnection) {
        guard conn === current else { return }
        if let data = data, !data.isEmpty {
            onReceive?(data)
        }
        if error == nil {
            receiveNext(conn)
        } else { // la ricezione finiva qui, e il telefono non sentiva piu' il PC: si riapre
            reopenLater(conn)
        }
    }

    /// Con `conn` lo stato cambia solo se quella e' ancora la connessione in uso.
    private func setState(_ s: State, from conn: NWConnection? = nil) {
        lock.lock()
        if let conn = conn, conn !== connection {
            lock.unlock()
            return
        }
        _state = s
        lock.unlock()
        onState?(s)
    }
}
