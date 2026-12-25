package com.tripcut.studio

import android.content.ContentValues
import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Matrix
import android.media.ExifInterface
import android.media.MediaMetadataRetriever
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.os.Handler
import android.os.Looper
import android.provider.MediaStore
import androidx.annotation.OptIn
import androidx.media3.common.Effect
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.util.UnstableApi
import androidx.media3.effect.Contrast
import androidx.media3.effect.HslAdjustment
import androidx.media3.effect.Presentation
import androidx.media3.transformer.Composition
import androidx.media3.transformer.DefaultEncoderFactory
import androidx.media3.transformer.EditedMediaItem
import androidx.media3.transformer.EditedMediaItemSequence
import androidx.media3.transformer.Effects
import androidx.media3.transformer.ExportException
import androidx.media3.transformer.ExportResult
import androidx.media3.transformer.Transformer
import androidx.media3.transformer.VideoEncoderSettings
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File
import java.io.FileOutputStream
import java.util.Locale

object VideoEngine {

    @OptIn(UnstableApi::class)
    suspend fun renderPack(
        context: Context,
        media: List<PickedMedia>,
        style: EditingStyle,
        tripTitle: String,
        smartCrop: Boolean,
        highQuality: Boolean,
        onProgress: (Int, String) -> Unit
    ): List<ExportedVideo> = withContext(Dispatchers.IO) {
        if (media.isEmpty()) throw IllegalArgumentException("No media selected")

        val exportDir = File(context.getExternalFilesDir(Environment.DIRECTORY_MOVIES), "TripCut").apply {
            mkdirs()
        }
        val cachePrepDir = File(context.cacheDir, "tripcut_prep").apply {
            if (exists()) deleteRecursively()
            mkdirs()
        }
        val slug = tripTitle.lowercase(Locale.US).replace(Regex("[^a-z0-9]+"), "_").trim('_').ifEmpty { "trip" }

        val vertW = if (highQuality) 1080 else 720
        val vertH = if (highQuality) 1920 else 1280
        val landW = if (highQuality) 1920 else 1280
        val landH = if (highQuality) 1080 else 720

        val results = mutableListOf<ExportedVideo>()

        val pm = context.getSystemService(Context.POWER_SERVICE) as android.os.PowerManager
        val wakeLock = pm.newWakeLock(android.os.PowerManager.PARTIAL_WAKE_LOCK, "TripCut:RenderLock")
        wakeLock.acquire(15 * 60 * 1000L)

        try {
            DebugLogger.log("ENGINE", "Starting renderPack: ${media.size} items, style=${style.id}, smartCrop=$smartCrop, highQuality=$highQuality")
            // Pre-normalize photos (downscale <= 1920px + fix EXIF rotation) so Media3 GL never OOMs on 48MP photos
            onProgress(8, "Preparing ${media.size} photos & videos...")
            val preparedMedia = media.mapIndexed { idx, item ->
                if (item.isVideo) {
                    val dur = getVideoDurationMs(context, item.uri)
                    DebugLogger.log("PREP", "Video[$idx] name=${item.name} durMs=$dur uri=${item.uri}")
                    item
                } else {
                    val preparedUri = preparePhotoForMedia3(context, item.uri, File(cachePrepDir, "img_$idx.jpg"))
                    DebugLogger.log("PREP", "Photo[$idx] name=${item.name} -> $preparedUri")
                    item.copy(uri = preparedUri)
                }
            }

            // 1. Instagram Reel (9:16) - up to 12 curated items
            val reelItems = sampleItems(preparedMedia, 12)
            val reelFile = File(exportDir, "${slug}_instagram_reel_9x16.mp4")
            onProgress(18, "Rendering Instagram Reel (9:16)...")
            DebugLogger.log("EXPORT", "Starting Reel 9:16 (${reelItems.size} items) -> ${reelFile.absolutePath}")
            exportSequence(
                context = context,
                items = reelItems,
                outFile = reelFile,
                width = vertW,
                height = vertH,
                photoMs = (style.photoDurationMs * 0.85).toLong().coerceAtLeast(1000L),
                videoMaxMs = (style.videoMaxDurationMs * 0.75).toLong().coerceAtLeast(1500L),
                style = style,
                smartCrop = smartCrop,
                highQuality = highQuality
            )
            DebugLogger.log("EXPORT", "Finished Reel 9:16: ${reelFile.length()} bytes")
            results.add(
                ExportedVideo(
                    id = "reel_1",
                    title = "Highlight Reel",
                    platformLabel = "Instagram Reels (9:16)",
                    aspectRatio = "9:16",
                    file = reelFile,
                    clipCount = reelItems.size,
                    sizeMb = formatMb(reelFile.length())
                )
            )

            // 2. YouTube Short / TikTok (9:16) - fast-cut montage
            val shortItems = sampleItems(preparedMedia.reversed(), 14)
            val shortFile = File(exportDir, "${slug}_youtube_short_9x16.mp4")
            onProgress(50, "Rendering YouTube Short / TikTok (9:16)...")
            DebugLogger.log("EXPORT", "Starting Short 9:16 (${shortItems.size} items) -> ${shortFile.absolutePath}")
            exportSequence(
                context = context,
                items = shortItems,
                outFile = shortFile,
                width = vertW,
                height = vertH,
                photoMs = (style.photoDurationMs * 0.55).toLong().coerceAtLeast(850L),
                videoMaxMs = (style.videoMaxDurationMs * 0.5).toLong().coerceAtLeast(1200L),
                style = style,
                smartCrop = smartCrop,
                highQuality = highQuality
            )
            DebugLogger.log("EXPORT", "Finished Short 9:16: ${shortFile.length()} bytes")
            results.add(
                ExportedVideo(
                    id = "short_1",
                    title = "Rapid Montage Short",
                    platformLabel = "YouTube Shorts / TikTok (9:16)",
                    aspectRatio = "9:16",
                    file = shortFile,
                    clipCount = shortItems.size,
                    sizeMb = formatMb(shortFile.length())
                )
            )

            // 3. Full-Size Trip Film (16:9) - full chronological story (fit without 3x portrait crop zoom)
            val fullItems = sampleItems(preparedMedia, 45)
            val fullFile = File(exportDir, "${slug}_full_film_16x9.mp4")
            onProgress(76, "Rendering Full-Size Trip Film (16:9)...")
            DebugLogger.log("EXPORT", "Starting Full Film 16:9 (${fullItems.size} items) -> ${fullFile.absolutePath}")
            exportSequence(
                context = context,
                items = fullItems,
                outFile = fullFile,
                width = landW,
                height = landH,
                photoMs = style.photoDurationMs,
                videoMaxMs = style.videoMaxDurationMs,
                style = style,
                smartCrop = false,
                highQuality = highQuality
            )
            DebugLogger.log("EXPORT", "Finished Full Film 16:9: ${fullFile.length()} bytes")
            results.add(
                ExportedVideo(
                    id = "full_1",
                    title = "Full-Size Trip Film",
                    platformLabel = "YouTube / Full HD (16:9)",
                    aspectRatio = "16:9",
                    file = fullFile,
                    clipCount = fullItems.size,
                    sizeMb = formatMb(fullFile.length())
                )
            )

            onProgress(100, "Done! ${results.size} edited videos ready.")
            results
        } catch (t: Throwable) {
            DebugLogger.error("ENGINE", "renderPack failed: ${t.message}", t)
            throw t
        } finally {
            cachePrepDir.deleteRecursively()
            if (wakeLock.isHeld) {
                wakeLock.release()
            }
        }
    }

    private fun preparePhotoForMedia3(context: Context, srcUri: Uri, dstFile: File): Uri {
        return try {
            val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            context.contentResolver.openInputStream(srcUri)?.use { BitmapFactory.decodeStream(it, null, bounds) }

            val maxDim = 2560
            var sampleSize = 1
            while (bounds.outWidth / sampleSize > maxDim || bounds.outHeight / sampleSize > maxDim) {
                sampleSize *= 2
            }

            val opts = BitmapFactory.Options().apply { inSampleSize = sampleSize }
            val rawBmp = context.contentResolver.openInputStream(srcUri)?.use {
                BitmapFactory.decodeStream(it, null, opts)
            } ?: run {
                DebugLogger.error("PREP", "BitmapFactory returned null for $srcUri")
                return srcUri
            }

            val rotation = readExifRotation(context, srcUri)
            val finalBmp = if (rotation != 0) {
                val matrix = Matrix().apply { postRotate(rotation.toFloat()) }
                Bitmap.createBitmap(rawBmp, 0, 0, rawBmp.width, rawBmp.height, matrix, true).also {
                    if (it !== rawBmp) rawBmp.recycle()
                }
            } else {
                rawBmp
            }

            FileOutputStream(dstFile).use { out ->
                finalBmp.compress(Bitmap.CompressFormat.JPEG, 97, out)
            }
            finalBmp.recycle()
            Uri.fromFile(dstFile)
        } catch (e: Exception) {
            DebugLogger.error("PREP", "preparePhotoForMedia3 failed for $srcUri", e)
            srcUri
        }
    }

    private fun readExifRotation(context: Context, uri: Uri): Int {
        return try {
            context.contentResolver.openInputStream(uri)?.use { stream ->
                val exif = ExifInterface(stream)
                when (exif.getAttributeInt(ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_NORMAL)) {
                    ExifInterface.ORIENTATION_ROTATE_90 -> 90
                    ExifInterface.ORIENTATION_ROTATE_180 -> 180
                    ExifInterface.ORIENTATION_ROTATE_270 -> 270
                    else -> 0
                }
            } ?: 0
        } catch (_: Exception) {
            0
        }
    }

    @OptIn(UnstableApi::class)
    private suspend fun exportSequence(
        context: Context,
        items: List<PickedMedia>,
        outFile: File,
        width: Int,
        height: Int,
        photoMs: Long,
        videoMaxMs: Long,
        style: EditingStyle,
        smartCrop: Boolean,
        highQuality: Boolean
    ) {
        if (outFile.exists()) outFile.delete()

        val layoutMode = if (smartCrop) {
            Presentation.LAYOUT_SCALE_TO_FIT_WITH_CROP
        } else {
            Presentation.LAYOUT_SCALE_TO_FIT
        }

        val videoEffects = listOf<Effect>(
            Presentation.createForWidthAndHeight(width, height, layoutMode),
            Contrast(style.contrast),
            HslAdjustment.Builder().adjustSaturation(style.saturationDelta).build()
        )
        val effects = Effects(emptyList(), videoEffects)

        val editedItems = items.map { picked ->
            if (!picked.isVideo) {
                val mi = MediaItem.Builder()
                    .setUri(picked.uri)
                    .setMimeType(MimeTypes.IMAGE_JPEG)
                    .setImageDurationMs(photoMs)
                    .build()
                EditedMediaItem.Builder(mi)
                    .setDurationUs(photoMs * 1000L)
                    .setFrameRate(30)
                    .setEffects(effects)
                    .build()
            } else {
                val durMs = getVideoDurationMs(context, picked.uri)
                val clipDur = durMs.coerceAtMost(videoMaxMs).coerceAtLeast(150L)
                val mi = MediaItem.Builder()
                    .setUri(picked.uri)
                    .setClippingConfiguration(
                        MediaItem.ClippingConfiguration.Builder()
                            .setStartPositionMs(0L)
                            .setEndPositionMs(clipDur)
                            .build()
                    )
                    .build()
                EditedMediaItem.Builder(mi)
                    .setEffects(effects)
                    .build()
            }
        }

        val sequence = EditedMediaItemSequence(editedItems)
        // Force audio track so mixed image (no audio) + video (with audio) sequences mux cleanly!
        val composition = Composition.Builder(sequence)
            .experimentalSetForceAudioTrack(true)
            .build()

        val targetBitrate = if (highQuality) 14_000_000 else 8_000_000
        val encoderSettings = VideoEncoderSettings.Builder()
            .setBitrate(targetBitrate)
            .experimentalSetEnableHighQualityTargeting(true)
            .build()
        val encoderFactory = DefaultEncoderFactory.Builder(context)
            .setRequestedVideoEncoderSettings(encoderSettings)
            .build()

        val done = CompletableDeferred<Unit>()
        val mainHandler = Handler(Looper.getMainLooper())

        mainHandler.post {
            val transformer = Transformer.Builder(context)
                .setVideoMimeType(MimeTypes.VIDEO_H264)
                .setAudioMimeType(MimeTypes.AUDIO_AAC)
                .setEncoderFactory(encoderFactory)
                .addListener(object : Transformer.Listener {
                    override fun onCompleted(composition: Composition, exportResult: ExportResult) {
                        done.complete(Unit)
                    }

                    override fun onError(
                        composition: Composition,
                        exportResult: ExportResult,
                        exportException: ExportException
                    ) {
                        val rootCause = generateSequence<Throwable>(exportException) { it.cause }.last()
                        val detail = "code=${exportException.errorCode} (${exportException.errorCodeName}) | ${exportException.message} | root=${rootCause.javaClass.simpleName}: ${rootCause.message}"
                        DebugLogger.error("TRANSFORMER", detail, exportException)
                        done.completeExceptionally(RuntimeException(detail, exportException))
                    }
                })
                .build()
            transformer.start(composition, outFile.absolutePath)
        }

        done.await()
    }

    private fun getVideoDurationMs(context: Context, uri: Uri): Long {
        return try {
            val retriever = MediaMetadataRetriever()
            retriever.setDataSource(context, uri)
            val raw = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION)
            retriever.release()
            raw?.toLongOrNull() ?: 3000L
        } catch (_: Exception) {
            3000L
        }
    }

    private fun sampleItems(items: List<PickedMedia>, maxCount: Int): List<PickedMedia> {
        if (items.size <= maxCount) return items
        val step = items.size.toDouble() / maxCount
        return List(maxCount) { i -> items[(i * step).toInt()] }
    }

    private fun formatMb(bytes: Long): String {
        val mb = bytes / (1024.0 * 1024.0)
        return String.format(Locale.US, "%.1f MB", mb)
    }

    fun saveVideoToGallery(context: Context, file: File): Uri? {
        val values = ContentValues().apply {
            put(MediaStore.Video.Media.DISPLAY_NAME, file.name)
            put(MediaStore.Video.Media.MIME_TYPE, "video/mp4")
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                put(MediaStore.Video.Media.RELATIVE_PATH, "${Environment.DIRECTORY_MOVIES}/TripCut")
                put(MediaStore.Video.Media.IS_PENDING, 1)
            }
        }
        val resolver = context.contentResolver
        val uri = resolver.insert(MediaStore.Video.Media.EXTERNAL_CONTENT_URI, values) ?: return null
        resolver.openOutputStream(uri)?.use { out ->
            file.inputStream().use { input -> input.copyTo(out) }
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            values.clear()
            values.put(MediaStore.Video.Media.IS_PENDING, 0)
            resolver.update(uri, values, null, null)
        }
        return uri
    }
}
