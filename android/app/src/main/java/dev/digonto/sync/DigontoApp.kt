package dev.digonto.sync

import android.app.Activity
import android.app.Application
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import androidx.appcompat.app.AlertDialog
import java.io.File

class DigontoApp : Application() {
    override fun onCreate() {
        super.onCreate()
        registerActivityLifecycleCallbacks(Edge)   // Android 15+: keep the screens inside the system bars
        // if the app ever stops by itself, keep the reason: it is shown (ready to copy) the next time it opens
        val previous = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { t, e ->
            try {
                File(filesDir, "last-crash.txt").writeText(
                    "Digonto Sync ${packageManager.getPackageInfo(packageName, 0).versionName} · Android ${android.os.Build.VERSION.RELEASE} · " +
                    "${android.os.Build.MANUFACTURER} ${android.os.Build.MODEL}\n\n" + android.util.Log.getStackTraceString(e))
            } catch (_: Exception) { }
            previous?.uncaughtException(t, e)
        }
        try { SyncEngine.load(this) } catch (_: Exception) { }
    }

    companion object {
        /** shows the saved reason of the last stop once, with a Copy button */
        fun showLastCrash(a: Activity) {
            val f = File(a.filesDir, "last-crash.txt")
            if (!f.exists()) return
            val text = try { f.readText() } catch (_: Exception) { "" }
            f.delete()
            if (text.isBlank()) return
            AlertDialog.Builder(a)
                .setTitle(tr("Digonto Sync stopped last time"))
                .setMessage(tr("Copy this and send it to Digonto, so it can be fixed:\n\n") + text.take(1500))
                .setPositiveButton(tr("Copy")) { _, _ ->
                    (a.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager).setPrimaryClip(ClipData.newPlainText("Digonto Sync", text))
                }
                .setNegativeButton(tr("Close"), null)
                .show()
        }
    }
}
