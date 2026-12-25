package com.tripcut.studio

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.os.Build
import android.util.Log
import androidx.compose.runtime.mutableStateListOf
import java.io.PrintWriter
import java.io.StringWriter
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

object DebugLogger {
    private const val TAG = "TripCutDebug"
    private val timeFmt = SimpleDateFormat("HH:mm:ss.SSS", Locale.US)

    val entries = mutableStateListOf<String>()

    init {
        log("INIT", "TripCut Debug Logger started | Android ${Build.VERSION.RELEASE} (SDK ${Build.VERSION.SDK_INT}) | ${Build.MANUFACTURER} ${Build.MODEL}")
    }

    @Synchronized
    fun log(tag: String, message: String) {
        val ts = timeFmt.format(Date())
        val line = "[$ts][$tag] $message"
        Log.d(TAG, line)
        entries.add(line)
        if (entries.size > 400) {
            entries.removeAt(0)
        }
    }

    @Synchronized
    fun error(tag: String, message: String, throwable: Throwable? = null) {
        val ts = timeFmt.format(Date())
        val sw = StringWriter()
        if (throwable != null) {
            throwable.printStackTrace(PrintWriter(sw))
        }
        val line = buildString {
            append("[$ts][ERROR][$tag] $message")
            if (throwable != null) {
                append("\n")
                append(sw.toString().take(1800))
            }
        }
        Log.e(TAG, line, throwable)
        entries.add(line)
        if (entries.size > 400) {
            entries.removeAt(0)
        }
    }

    fun clear() {
        entries.clear()
        log("INIT", "Logs cleared by user")
    }

    fun asText(): String = entries.joinToString("\n")

    fun copyToClipboard(context: Context): Boolean {
        return try {
            val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
            cm.setPrimaryClip(ClipData.newPlainText("TripCut Debug Logs", asText()))
            true
        } catch (_: Exception) {
            false
        }
    }
}
