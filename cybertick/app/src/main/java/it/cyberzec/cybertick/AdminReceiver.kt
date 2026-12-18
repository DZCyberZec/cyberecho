package it.cyberzec.cybertick

import android.app.admin.DeviceAdminReceiver

/** Lets `adb shell dpm set-device-owner it.cyberzec.cybertick/.AdminReceiver` make CyberTick the kiosk owner. */
class AdminReceiver : DeviceAdminReceiver()
