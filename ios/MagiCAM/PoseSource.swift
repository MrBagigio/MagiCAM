// Da dove arrivano le pose. Sul telefono vero e' ARKit (in ARSessionManager). Nel simulatore non c'e' una camera:
// la build di prova (condizione MAGICAM_UITEST, solo configurazione Debug) puo' usare una sorgente finta, per
// provare tutto il resto dell'app. La build Release non contiene la sorgente finta.

import Foundation
import MagiCAMCore
import simd

protocol PoseSource: AnyObject {
    /// Chiamata a ogni posa. Il numero di sequenza lo mette chi la riceve.
    var onPose: ((PoseMessage) -> Void)? { get set }
    func start()
    func stop()
}

#if MAGICAM_UITEST
/// Un cerchio lento di 30 cm a 60 Hz, tracking «normal». Non e' ARKit e non prova ARKit.
final class FakePoseSource: PoseSource {
    var onPose: ((PoseMessage) -> Void)?
    private var timer: Timer?
    private var t0: TimeInterval = 0

    func start() {
        stop()
        t0 = ProcessInfo.processInfo.systemUptime
        let timer = Timer(timeInterval: 1.0 / 60.0, repeats: true) { [weak self] _ in self?.tick() }
        RunLoop.main.add(timer, forMode: .common)
        self.timer = timer
    }

    func stop() {
        timer?.invalidate()
        timer = nil
    }

    private func tick() {
        let now = ProcessInfo.processInfo.systemUptime
        let a = Float(now - t0) * 0.5
        onPose?(PoseMessage(
            seq: 0,
            tSensor: now,
            trackingState: .normal,
            trackingReason: .none,
            position: SIMD3<Float>(0.3 * cos(a), 1.5, 0.3 * sin(a)),
            quaternion: SIMD4<Float>(0, 0, 0, 1),
            focalPx: 1450,
            imageWidth: 1920,
            imageHeight: 1440,
            exposureOffset: 0
        ))
    }
}

enum TestBuild {
    static let fakePoses = ProcessInfo.processInfo.arguments.contains("-MagiCAMFakePoses")
    static func value(_ name: String) -> String? { ProcessInfo.processInfo.environment[name] }
}
#endif
