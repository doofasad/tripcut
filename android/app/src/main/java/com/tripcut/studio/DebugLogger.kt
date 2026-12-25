package com.tripcut.studio

import android.content.ClipData
import android.content.ClipboardManager
import android.content.ContentValues
import android.content.Context
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.util.Log
import androidx.compose.runtime.mutableStateListOf
import java.io.File
import java.io.PrintWriter
import java.io.StringWriter
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

object DebugLogger {
    private const val TAG = "TripCutDebug"
    private val timeFmt = SimpleDateFormat("HH:mm:ss.SSS", Locale.US)

    val entries = mutableStateListOf<String>()
    private var logFile: File? = null
    private var initialized = false

    @Synchronized
    fun init(context: Context) {
        if (initialized) return
        initialized = true
        val file = File(context.filesDir, "tripcut_debug.log")
        logFile = file

        if (file.exists() && file.length() > 0) {
            try {
                val prevLines = file.readLines().takeLast(200)
                entries.addAll(prevLines)
                appendToFile("--- NEW SESSION ---")
            } catch (_: Exception) {
            }
        }

        val prevHandler = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { thread, throwable ->
            error("CRASH", "Uncaught exception on ${thread.name}: ${throwable.message}", throwable)
            prevHandler?.uncaughtException(thread, throwable)
        }

        log("INIT", "TripCut Ready | Android ${Build.VERSION.RELEASE} (SDK ${Build.VERSION.SDK_INT}) | ${Build.MANUFACTURER} ${Build.MODEL}")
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
        appendToFile(line)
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
                append(sw.toString().take(6000))
            }
        }
        Log.e(TAG, line, throwable)
        entries.add(line)
        if (entries.size > 400) {
            entries.removeAt(0)
        }
        appendToFile(line)
    }

    private fun appendToFile(line: String) {
        try {
            val f = logFile ?: return
            if (f.exists() && f.length() > 512_000) {
                val tail = f.readLines().takeLast(250).joinToString("\n") + "\n"
                f.writeText(tail)
            }
            f.appendText(line + "\n")
        } catch (_: Exception) {
        }
    }

    @Synchronized
    fun clear() {
        entries.clear()
        try {
            logFile?.writeText("")
        } catch (_: Exception) {
        }
        log("INIT", "Logs cleared")
    }

    fun asText(): String = entries.joinToString("\n")

    fun copyToClipboard(context: Context): Boolean {
        return try {
            val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
            cm.setPrimaryClip(ClipData.newPlainText("TripCut Logs", asText()))
            true
        } catch (_: Exception) {
            false
        }
    }

    fun saveLogToDownloads(context: Context): String? {
        val filename = "tripcut_log_${SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(Date())}.txt"
        val content = asText()
        return try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                val values = ContentValues().apply {
                    put(MediaStore.Downloads.DISPLAY_NAME, filename)
                    put(MediaStore.Downloads.MIME_TYPE, "text/plain")
                    put(MediaStore.Downloads.RELATIVE_PATH, "${Environment.DIRECTORY_DOWNLOADS}/TripCut")
                }
                val uri = context.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                    ?: return null
                context.contentResolver.openOutputStream(uri)?.use { out ->
                    out.write(content.toByteArray())
                }
                "Downloads/TripCut/$filename"
            } else {
                val dir = File(
                    Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS),
                    "TripCut"
                ).apply { mkdirs() }
                val outFile = File(dir, filename)
                outFile.writeText(content)
                outFile.absolutePath
            }
        } catch (e: Exception) {
            error("LOG_SAVE", "Failed to save log file", e)
            null
        }
    }
}
