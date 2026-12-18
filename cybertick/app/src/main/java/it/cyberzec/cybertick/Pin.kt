package it.cyberzec.cybertick

import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.PBEKeySpec

/**
 * The PIN (4–6 digits) that guards Impostazioni › Server. Only a salted PBKDF2-SHA256 hash is kept, and it is kept in
 * the encrypted prefs ([get]/[put]). Five wrong tries in a row lock it for 30 s. Forgotten PIN: adb `--ez reset_pin true`.
 */
class PinLock(private val get: (String) -> String?, private val put: (String, String?) -> Unit, private val clock: () -> Long = System::currentTimeMillis) {
    private var fails = 0
    private var lockedUntil = 0L

    val isSet get() = get(KEY) != null

    /** ms before the next try is allowed; 0 = now. */
    fun waitMs() = (lockedUntil - clock()).coerceAtLeast(0L)

    fun set(pin: String) {
        require(valid(pin)) { "Il PIN ha da 4 a 6 cifre" }
        val salt = ByteArray(16).also { SecureRandom().nextBytes(it) }
        put(KEY, "v1:$ITER:${b64(salt)}:${b64(hash(pin, salt, ITER))}")
        fails = 0
    }

    /** True for the right PIN; false for a wrong one, or while locked out (see [waitMs]). */
    fun check(pin: String): Boolean {
        if (waitMs() > 0) return false
        val p = get(KEY)?.split(':') ?: return false
        val ok = valid(pin) && p.size == 4 && p[0] == "v1" &&
            MessageDigest.isEqual(hash(pin, unb64(p[2]), p[1].toInt()), unb64(p[3]))
        if (ok) fails = 0 else if (++fails >= MAX_FAILS) { fails = 0; lockedUntil = clock() + LOCK_MS }
        return ok
    }

    fun reset() { put(KEY, null); fails = 0; lockedUntil = 0 }

    companion object {
        const val KEY = "settings_pin"
        const val MAX_FAILS = 5
        const val LOCK_MS = 30_000L
        private const val ITER = 20_000 // ~50 ms on the Echo's A73: one tap, and still slow to brute-force off-device
        fun valid(pin: String) = pin.length in 4..6 && pin.all { it in '0'..'9' }
        private fun hash(pin: String, salt: ByteArray, iter: Int): ByteArray =
            SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(PBEKeySpec(pin.toCharArray(), salt, iter, 256)).encoded
        private fun b64(b: ByteArray) = Base64.getEncoder().encodeToString(b)
        private fun unb64(s: String) = Base64.getDecoder().decode(s)
    }
}
