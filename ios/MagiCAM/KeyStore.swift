// La chiave della firma (v3) nel portachiavi dell'iPhone: non nelle preferenze, non in un file.
// Solo su questo dispositivo (non va nei backup ne' su iCloud), leggibile dopo il primo sblocco.

import Foundation
import Security

enum KeyStore {
    private static let service = "io.github.mrbagigio.magicam.signing"
    private static let account = "pairing-key"

    private static var query: [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: service,
         kSecAttrAccount as String: account]
    }

    static func load() -> Data? {
        var q = query
        q[kSecReturnData as String] = true
        q[kSecMatchLimit as String] = kSecMatchLimitOne
        var out: CFTypeRef?
        guard SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess, let data = out as? Data else { return nil }
        return data
    }

    /// Mette la chiave al posto di quella di prima. false se il portachiavi non la prende.
    @discardableResult
    static func save(_ secret: Data) -> Bool {
        SecItemDelete(query as CFDictionary)
        var q = query
        q[kSecValueData as String] = secret
        q[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        return SecItemAdd(q as CFDictionary, nil) == errSecSuccess
    }

    static func remove() {
        SecItemDelete(query as CFDictionary)
    }
}
