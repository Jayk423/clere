package com.clere.kiosk

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.util.Log

class OtaInstallReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent?) {
        val status = intent?.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)
            ?: PackageInstaller.STATUS_FAILURE
        val msg = intent?.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE) ?: ""
        val relaunch = intent?.getBooleanExtra("relaunch_kiosk", true) ?: true
        Log.i("ClereOtaReceiver", "Silent APK install status=$status relaunch=$relaunch msg=$msg")
        if (status == PackageInstaller.STATUS_SUCCESS) {
            if (relaunch) {
                val launch = Intent(context, KioskActivity::class.java).apply {
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
                }
                context.startActivity(launch)
            } else {
                ClereAgentService.instance?.pushInstalledAppsNow()
            }
        }
    }
}
