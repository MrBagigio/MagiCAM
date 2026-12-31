// Inquadra il QR del pannello di Maya, una volta. Si apre solo a sessione ferma: ARKit e questa cattura non
// usano la camera insieme. Il contenuto e' un segreto: non si registra e non si mostra.

import AVFoundation
import MagiCAMCore
import SwiftUI
import UIKit

struct QRScannerView: UIViewControllerRepresentable {
    /// Chiamata una volta, sul thread principale, con la chiave letta da un QR di MagiCAM.
    let onKey: (Data) -> Void
    /// Il pulsante «Close» del foglio.
    let onClose: () -> Void

    func makeUIViewController(context: Context) -> ScannerController {
        let c = ScannerController()
        c.onKey = onKey
        c.onClose = onClose
        return c
    }

    func updateUIViewController(_ controller: ScannerController, context: Context) {}

    final class ScannerController: UIViewController, AVCaptureMetadataOutputObjectsDelegate {
        var onKey: ((Data) -> Void)?
        var onClose: (() -> Void)?
        private let close = UIButton(type: .system)
        private let capture = AVCaptureSession()
        private var preview: AVCaptureVideoPreviewLayer?
        private let message = UILabel()
        private var done = false

        override func viewDidLoad() {
            super.viewDidLoad()
            view.backgroundColor = .black
            message.textColor = .white
            message.numberOfLines = 0
            message.textAlignment = .center
            message.text = "Point the camera at the QR shown by the MagiCAM panel in Maya."
            message.translatesAutoresizingMaskIntoConstraints = false
            view.addSubview(message)
            // VISTO nel simulatore: il foglio si chiudeva solo col gesto verso il basso, senza niente che lo dicesse
            close.setTitle("Close", for: .normal)
            close.setTitleColor(.white, for: .normal)
            close.titleLabel?.font = .preferredFont(forTextStyle: .headline)
            close.addTarget(self, action: #selector(closeTapped), for: .touchUpInside)
            close.translatesAutoresizingMaskIntoConstraints = false
            view.addSubview(close)
            NSLayoutConstraint.activate([
                close.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor, constant: 12),
                close.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -16),
                close.heightAnchor.constraint(greaterThanOrEqualToConstant: 44),
                message.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 16),
                message.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -16),
                message.bottomAnchor.constraint(equalTo: view.safeAreaLayoutGuide.bottomAnchor, constant: -24),
            ])
            AVCaptureDevice.requestAccess(for: .video) { [weak self] granted in
                DispatchQueue.main.async {
                    if granted {
                        self?.startCapture()
                    } else {
                        self?.message.text = "Camera access is off. Allow it in Settings, or type the key by hand."
                    }
                }
            }
        }

        @objc private func closeTapped() {
            onClose?()
        }

        private func startCapture() {
            guard let device = AVCaptureDevice.default(for: .video),
                  let input = try? AVCaptureDeviceInput(device: device),
                  capture.canAddInput(input) else {
                message.text = "No camera available here. Type the key by hand."
                return
            }
            capture.addInput(input)
            let output = AVCaptureMetadataOutput()
            guard capture.canAddOutput(output) else { return }
            capture.addOutput(output)
            output.setMetadataObjectsDelegate(self, queue: DispatchQueue.main)
            if output.availableMetadataObjectTypes.contains(.qr) {
                output.metadataObjectTypes = [.qr]
            }
            let layer = AVCaptureVideoPreviewLayer(session: capture)
            layer.videoGravity = .resizeAspectFill
            layer.frame = view.bounds
            view.layer.insertSublayer(layer, at: 0)
            preview = layer
            let session = capture
            DispatchQueue.global(qos: .userInitiated).async { session.startRunning() }
        }

        override func viewDidLayoutSubviews() {
            super.viewDidLayoutSubviews()
            preview?.frame = view.bounds
        }

        override func viewWillDisappear(_ animated: Bool) {
            super.viewWillDisappear(animated)
            let session = capture
            DispatchQueue.global(qos: .userInitiated).async {
                if session.isRunning { session.stopRunning() }
            }
        }

        func metadataOutput(
            _ output: AVCaptureMetadataOutput,
            didOutput objects: [AVMetadataObject],
            from connection: AVCaptureConnection
        ) {
            guard !done else { return }
            for object in objects {
                guard let code = object as? AVMetadataMachineReadableCodeObject, let text = code.stringValue else { continue }
                if let secret = Signing.secret(fromQR: text) {
                    done = true
                    onKey?(secret)
                    return
                }
                message.text = "This is not a MagiCAM QR."
            }
        }
    }
}
