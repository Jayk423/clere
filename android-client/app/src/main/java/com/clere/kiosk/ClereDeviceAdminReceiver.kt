package com.clere.kiosk

import android.app.admin.DeviceAdminReceiver
import android.app.admin.DevicePolicyManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.PersistableBundle
import android.util.Log

class ClereDeviceAdminReceiver : DeviceAdminReceiver() {
    override fun onProfileProvisioningComplete(context: Context, intent: Intent) {
        super.onProfileProvisioningComplete(context, intent)
        val extras = intent.getParcelableExtra<PersistableBundle>(
            DevicePolicyManager.EXTRA_PROVISIONING_ADMIN_EXTRAS_BUNDLE
        )
        if (extras != null) {
            val prefs = Prefs(context)
            extras.getString("server_url")?.let { if (it.isNotBlank()) prefs.serverUrl = it }
            extras.getString("device_id")?.let { if (it.isNotBlank()) prefs.deviceId = it }
            extras.getString("token")?.let { if (it.isNotBlank()) prefs.agentToken = it }
            extras.getString("kiosk_url")?.let { if (it.isNotBlank()) prefs.kioskUrl = it }
            extras.getString("cert_sha256")?.let { if (it.isNotBlank()) prefs.serverCertSha256 = it }
            Log.i(TAG, "Zero-Touch provisioning extras saved for device=${prefs.deviceId}")
        }
        val launch = Intent(context, KioskActivity::class.java).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
        }
        context.startActivity(launch)
    }

    companion object {
        private const val TAG = "ClereAdminReceiver"

        fun componentName(context: Context): ComponentName =
            ComponentName(context.applicationContext, ClereDeviceAdminReceiver::class.java)
    }
}
