package com.tripcut.studio

import android.net.Uri
import java.io.File

data class EditingStyle(
    val id: String,
    val emoji: String,
    val name: String,
    val tagline: String,
    val photoDurationMs: Long,
    val videoMaxDurationMs: Long,
    val contrast: Float,
    val saturationDelta: Float,
    val accentHex: Long
)

val TRIP_STYLES = listOf(
    EditingStyle(
        id = "vlog",
        emoji = "🎥",
        name = "Vlog",
        tagline = "Bright · Lively",
        photoDurationMs = 2400L,
        videoMaxDurationMs = 4500L,
        contrast = 0.08f,
        saturationDelta = 15f,
        accentHex = 0xFF38BDF8
    ),
    EditingStyle(
        id = "cinematic",
        emoji = "🎬",
        name = "Cinema",
        tagline = "Moody · Smooth",
        photoDurationMs = 3500L,
        videoMaxDurationMs = 6000L,
        contrast = 0.16f,
        saturationDelta = 5f,
        accentHex = 0xFFF59E0B
    ),
    EditingStyle(
        id = "fast_reel",
        emoji = "⚡",
        name = "Fast Reel",
        tagline = "Rapid · Punchy",
        photoDurationMs = 1200L,
        videoMaxDurationMs = 2000L,
        contrast = 0.12f,
        saturationDelta = 26f,
        accentHex = 0xFFF43F5E
    ),
    EditingStyle(
        id = "chill_diary",
        emoji = "🌿",
        name = "Chill",
        tagline = "Warm · Soft",
        photoDurationMs = 3200L,
        videoMaxDurationMs = 5200L,
        contrast = -0.02f,
        saturationDelta = -8f,
        accentHex = 0xFFFBBF24
    ),
    EditingStyle(
        id = "adventure",
        emoji = "🏔️",
        name = "Action",
        tagline = "Crisp · Bold",
        photoDurationMs = 1800L,
        videoMaxDurationMs = 3000L,
        contrast = 0.14f,
        saturationDelta = 20f,
        accentHex = 0xFF10B981
    )
)

data class PickedMedia(
    val uri: Uri,
    val name: String,
    val isVideo: Boolean,
    val durationMs: Long = 2400L,
    val trimStartMs: Long = 0L,
    val trimEndMs: Long = 2400L,
    val speed: Float = 1.0f
)

enum class OverlayPos(val label: String, val yNorm: Float) {
    NONE("Off", 0f),
    TOP("Top", 0.72f),
    CENTER("Center", 0f),
    BOTTOM("Bottom", -0.72f)
}

data class EditorConfig(
    val style: EditingStyle,
    val tripTitle: String,
    val overlayPos: OverlayPos = OverlayPos.BOTTOM,
    val contrastAdjust: Float = 0f,
    val saturationAdjust: Float = 0f,
    val muteOriginalAudio: Boolean = false,
    val musicUri: Uri? = null,
    val musicName: String? = null,
    val smartCrop: Boolean = true,
    val highQuality: Boolean = true
)

data class ExportedVideo(
    val id: String,
    val title: String,
    val platformLabel: String,
    val aspectRatio: String,
    val file: File,
    val clipCount: Int,
    val sizeMb: String
)
