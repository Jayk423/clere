package com.clere.kiosk

import android.net.Uri
import android.net.http.SslError
import android.os.Build
import okhttp3.OkHttpClient
import java.security.MessageDigest
import java.security.SecureRandom
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import java.util.concurrent.TimeUnit
import javax.net.ssl.HostnameVerifier
import javax.net.ssl.SSLContext
import javax.net.ssl.X509TrustManager

/**
 * Allows self-signed / local-CA TLS certificates (e.g. Caddy `tls internal` on *.lan / *.local / RFC1918)
 * strictly for the user's explicitly paired LAN Clere server host.
 * When an optional `cert_sha256` pin is stored in Prefs, verifies that exact SHA-256 fingerprint
 * against the server's presented certificate chain.
 */
object LocalTlsHelper {
    fun normalizeSha256(raw: String?): String {
        val s = (raw ?: "").trim().lowercase()
        if (s.isBlank()) return ""
        val hex = buildString {
            for (ch in s) {
                if (ch in '0'..'9' || ch in 'a'..'f') append(ch)
            }
        }
        return if (hex.length == 64) hex else ""
    }

    fun certSha256Hex(cert: X509Certificate): String {
        val digest = MessageDigest.getInstance("SHA-256").digest(cert.encoded)
        return digest.joinToString("") { "%02x".format(it) }
    }

    fun chainMatchesPin(chain: Array<X509Certificate>?, expectedPin: String): Boolean {
        val pin = normalizeSha256(expectedPin)
        if (pin.isBlank()) return true
        if (chain.isNullOrEmpty()) return false
        return chain.any { cert ->
            try {
                certSha256Hex(cert).equals(pin, ignoreCase = true)
            } catch (_: Exception) {
                false
            }
        }
    }

    fun isLocalHost(host: String?): Boolean {
        val h = (host ?: "").trim().lowercase()
        if (h.isBlank()) return false
        if (
            h == "localhost" ||
            h.endsWith(".lan") ||
            h.endsWith(".local") ||
            h.endsWith(".home") ||
            h.endsWith(".internal") ||
            h.endsWith(".arpa")
        ) {
            return true
        }
        if (h.startsWith("10.") || h.startsWith("192.168.") || h.startsWith("127.")) {
            return true
        }
        val parts = h.split(".")
        if (parts.size == 4 && parts[0] == "172") {
            val second = parts[1].toIntOrNull()
            if (second != null && second in 16..31) return true
        }
        return false
    }

    fun matchesPairedLocalServer(prefs: Prefs, urlOrHost: String?): Boolean {
        val pairedHost = Uri.parse(prefs.serverUrl).host?.lowercase() ?: return false
        if (!isLocalHost(pairedHost)) return false
        val raw = (urlOrHost ?: "").trim()
        val candidateHost = if (raw.contains("://")) {
            Uri.parse(raw).host?.lowercase()
        } else {
            raw.lowercase()
        }
        return candidateHost == pairedHost
    }

    fun matchesPinnedWebViewCert(prefs: Prefs, error: SslError?): Boolean {
        if (!matchesPairedLocalServer(prefs, error?.url)) return false
        val pin = normalizeSha256(prefs.serverCertSha256)
        if (pin.isBlank()) return true
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val x509 = error?.certificate?.x509Certificate ?: return false
            return certSha256Hex(x509).equals(pin, ignoreCase = true)
        }
        return true
    }

    fun buildClientForServer(
        prefs: Prefs,
        connectTimeoutSec: Long = 10,
        readTimeoutSec: Long = 0,
        pingIntervalSec: Long = 0,
    ): OkHttpClient {
        val builder = OkHttpClient.Builder()
            .connectTimeout(connectTimeoutSec, TimeUnit.SECONDS)
            .readTimeout(readTimeoutSec, TimeUnit.SECONDS)
        if (pingIntervalSec > 0) {
            builder.pingInterval(pingIntervalSec, TimeUnit.SECONDS)
        }
        val pairedHost = Uri.parse(prefs.serverUrl).host?.lowercase()
        val pinnedSha256 = normalizeSha256(prefs.serverCertSha256)
        if (isLocalHost(pairedHost)) {
            val tm = object : X509TrustManager {
                override fun checkClientTrusted(chain: Array<X509Certificate>, authType: String) {}
                override fun checkServerTrusted(chain: Array<X509Certificate>, authType: String) {
                    if (pinnedSha256.isNotBlank() && !chainMatchesPin(chain, pinnedSha256)) {
                        throw CertificateException("TLS certificate SHA-256 pin mismatch for $pairedHost")
                    }
                }
                override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
            }
            val sslCtx = SSLContext.getInstance("TLS").apply {
                init(null, arrayOf(tm), SecureRandom())
            }
            builder.sslSocketFactory(sslCtx.socketFactory, tm)
            builder.hostnameVerifier(HostnameVerifier { hostname, _ ->
                hostname.equals(pairedHost, ignoreCase = true)
            })
        }
        return builder.build()
    }
}
