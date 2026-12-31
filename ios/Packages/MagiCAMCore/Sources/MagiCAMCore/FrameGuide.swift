// Formato e margini disegnati sul mirino del telefono: solo geometria, niente che vada al PC.
// L'immagine che arriva da Maya ha il formato della camera di Maya; qui si disegna DENTRO quella il rettangolo
// del formato scelto (1,85 o 2,39 dentro un 16:9, per esempio) e il margine di sicurezza.

import CoreGraphics
import Foundation

public enum FrameFormat: String, CaseIterable {
    case full = "Full"
    case r169 = "16:9"
    case r185 = "1.85"
    case r239 = "2.39"

    /// Larghezza diviso altezza; nil = tutta l'immagine, nessuna maschera.
    public var aspect: Double? {
        switch self {
        case .full: return nil
        case .r169: return 16.0 / 9.0
        case .r185: return 1.85
        case .r239: return 2.39
        }
    }
}

public enum FrameGuide {
    /// Quota del formato tenuta dal margine di sicurezza (il 90% classico dell'«action safe»).
    public static let safeFraction = 0.9

    /// Il rettangolo piu' grande con quel formato che sta dentro un'immagine `width` x `height`, centrato.
    public static func rect(width: Double, height: Double, aspect: Double?) -> CGRect {
        guard width > 0, height > 0, let aspect, aspect > 0 else {
            return CGRect(x: 0, y: 0, width: max(0, width), height: max(0, height))
        }
        if width / height >= aspect { // immagine piu' larga del formato: bande ai lati
            let w = height * aspect
            return CGRect(x: (width - w) / 2, y: 0, width: w, height: height)
        }
        let h = width / aspect // immagine piu' stretta: bande sopra e sotto
        return CGRect(x: 0, y: (height - h) / 2, width: width, height: h)
    }

    /// Lo stesso rettangolo rimpicciolito attorno al suo centro.
    public static func inset(_ r: CGRect, fraction: Double) -> CGRect {
        let w = r.width * fraction
        let h = r.height * fraction
        return CGRect(x: r.midX - w / 2, y: r.midY - h / 2, width: w, height: h)
    }
}
