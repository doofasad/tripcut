package com.tripcut.studio

import android.net.Uri
import java.io.File

data class EditingStyle(
    val id: String,
    val name: String,
    val tagline: String,
    val description: String,
    val photoDurationMs: Long,
    val videoMaxDurationMs: Long,
    val contrast: Float,
    val saturationDelta: Float,
    val accentHex: Long
)

val TRIP_STYLES = listOf(
    EditingStyle(
        id = "vlog",
        name = "Travel Vlog",
        tagline = "Bright, energetic, story-driven cuts",
        description = "Crisp contrast, vibrant colors, and lively vlog pacing.",
        photoDurationMs = 2400L,
        videoMaxDurationMs = 4500L,
        contrast = 0.08f,
        saturationDelta = 15f,
        accentHex = 0xFF38BDF8
    ),
    EditingStyle(
        id = "cinematic",
        name = "Cinematic Film",
        tagline = "Moody grade & sweeping pacing",
        description = "Dramatic contrast and unhurried editorial cuts.",
        photoDurationMs = 3500L,
        videoMaxDurationMs = 6000L,
        contrast = 0.16f,
        saturationDelta = 5f,
        accentHex = 0xFFF59E0B
    ),
    EditingStyle(
        id = "fast_reel",
        name = "Fast-Paced Reel",
        tagline = "Rapid cuts for TikTok & Reels",
        description = "Punchy 1.2s–2.0s cuts with bold, vibrant saturation.",
        photoDurationMs = 1200L,
        videoMaxDurationMs = 2000L,
        contrast = 0.12f,
        saturationDelta = 26f,
        accentHex = 0xFFF43F5E
    ),
    EditingStyle(
        id = "chill_diary",
        name = "Chill Diary",
        tagline = "Soft tones & gentle flow",
        description = "Relaxed, nostalgic pacing that lets scenery breathe.",
        photoDurationMs = 3200L,
        videoMaxDurationMs = 5200L,
        contrast = -0.02f,
        saturationDelta = -8f,
        accentHex = 0xFFFBBF24
    ),
    EditingStyle(
        id = "adventure",
        name = "Adventure & Action",
        tagline = "Crisp, vibrant outdoor momentum",
        description = "Built for hikes, road trips, and action clips.",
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
    val isVideo: Boolean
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
