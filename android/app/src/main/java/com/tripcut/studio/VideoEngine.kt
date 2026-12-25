package com.tripcut.studio

import android.content.ContentValues
import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import android.graphics.Matrix
import android.media.ExifInterface
import android.media.MediaMetadataRetriever
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.os.Handler
import android.os.Looper
import android.provider.MediaStore
import android.text.Spannable
import android.text.SpannableString
import android.text.style.ForegroundColorSpan
import androidx.annotation.OptIn
import androidx.media3.common.Effect
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.util.UnstableApi
import androidx.media3.effect.Contrast
import androidx.media3.effect.HslAdjustment
import androidx.media3.effect.OverlayEffect
import androidx.media3.effect.OverlaySettings
import androidx.media3.effect.Presentation
import androidx.media3.effect.SpeedChangeEffect
import androidx.media3.effect.TextOverlay
import androidx.media3.transformer.Composition
import androidx.media3.transformer.DefaultEncoderFactory
import androidx.media3.transformer.EditedMediaItem
import androidx.media3.transformer.EditedMediaItemSequence
import androidx.media3.transformer.Effects
import androidx.media3.transformer.ExportException
import androidx.media3.transformer.ExportResult
import androidx.media3.transformer.Transformer
import androidx.media3.transformer.VideoEncoderSettings
import com.google.common.collect.ImmutableList
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File
import java.io.FileOutputStream
import java.util.Locale

object VideoEngine {

    fun probeVideoDurationMs(context: Context, uri: Uri): Long {
        return try {
            val retriever = MediaMetadataRetriever()
            retriever.setDataSource(context, uri)
            val raw = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION)
            retriever.release()
            (raw?.toLongOrNull() ?: 3000L).coerceAtLeast(200L)
        } catch (_: Exception) {
            3000L
        }
    }

    @OptIn(UnstableApi::class)
    suspend fun renderPack(
        context: Context,
        media: List<PickedMedia>,
        config: EditorConfig,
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
        val slug = config.tripTitle.lowercase(Locale.US).replace(Regex("[^a-z0-9]+"), "_").trim('_').ifEmpty { "trip" }

        val vertW = if (config.highQuality) 1080 else 720
        val vertH = if (config.highQuality) 1920 else 1280
        val landW = if (config.highQuality) 1920 else 1280
        val landH = if (config.highQuality) 1080 else 720

        val results = mutableListOf<ExportedVideo>()
        val pm = context.getSystemService(Context.POWER_SERVICE) as android.os.PowerManager
        val wakeLock = pm.newWakeLock(android.os.PowerManager.PARTIAL_WAKE_LOCK, "TripCut:RenderLock")
        wakeLock.acquire(15 * 60 * 1000L)

        try {
            DebugLogger.log(
                "ENGINE",
                "renderPack: ${media.size} clips | style=${config.style.id} | overlay=${config.overlayPos} | music=${config.musicName ?: "none"} | crop=${config.smartCrop} | 1080p=${config.highQuality}"
            )
            onProgress(8, "Preparing ${media.size} clips...")
            val preparedMedia = media.mapIndexed { idx, item ->
                if (item.isVideo) {
                    item
                } else {
                    val preparedUri = preparePhotoForMedia3(context, item.uri, File(cachePrepDir, "img_$idx.jpg"))
                    item.copy(uri = preparedUri)
                }
            }

            // 1. Highlight Reel (9:16)
            val reelItems = sampleItems(preparedMedia, 12)
            val reelFile = File(exportDir, "${slug}_reel_9x16.mp4")
            onProgress(18, "Rendering Reel (9:16)...")
            exportSequence(
                context = context,
                items = reelItems,
                outFile = reelFile,
                width = vertW,
                height = vertH,
                config = config,
                smartCrop = config.smartCrop,
                useCustomTrim = false
            )
            results.add(
                ExportedVideo(
                    id = "reel_1",
                    title = "Highlight Reel",
                    platformLabel = "Reels (9:16)",
                    aspectRatio = "9:16",
                    file = reelFile,
                    clipCount = reelItems.size,
                    sizeMb = formatMb(reelFile.length())
                )
            )

            // 2. Rapid Short (9:16)
            val shortItems = sampleItems(preparedMedia.reversed(), 14)
            val shortFile = File(exportDir, "${slug}_short_9x16.mp4")
            onProgress(50, "Rendering Short (9:16)...")
            exportSequence(
                context = context,
                items = shortItems,
                outFile = shortFile,
                width = vertW,
                height = vertH,
                config = config,
                smartCrop = config.smartCrop,
                useCustomTrim = false,
                fastFactor = 0.6f
            )
            results.add(
                ExportedVideo(
                    id = "short_1",
                    title = "Montage Short",
                    platformLabel = "Shorts / TikTok (9:16)",
                    aspectRatio = "9:16",
                    file = shortFile,
                    clipCount = shortItems.size,
                    sizeMb = formatMb(shortFile.length())
                )
            )

            // 3. Full Timeline Edit (16:9) - respects exact per-clip trims, order & speed!
            val fullFile = File(exportDir, "${slug}_full_16x9.mp4")
            onProgress(76, "Rendering Full Film (16:9)...")
            exportSequence(
                context = context,
                items = preparedMedia,
                outFile = fullFile,
                width = landW,
                height = landH,
                config = config,
                smartCrop = false,
                useCustomTrim = true
            )
            results.add(
                ExportedVideo(
                    id = "full_1",
                    title = "Full Timeline Film",
                    platformLabel = "YouTube / HD (16:9)",
                    aspectRatio = "16:9",
                    file = fullFile,
                    clipCount = preparedMedia.size,
                    sizeMb = formatMb(fullFile.length())
                )
            )

            onProgress(100, "Done! ${results.size} videos ready.")
            results
        } catch (t: Throwable) {
            DebugLogger.error("ENGINE", "renderPack failed: ${t.message}", t)
            throw t
        } finally {
            cachePrepDir.deleteRecursively()
            if (wakeLock.isHeld) wakeLock.release()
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
            } ?: return srcUri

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
        config: EditorConfig,
        smartCrop: Boolean,
        useCustomTrim: Boolean,
        fastFactor: Float = 1.0f
    ) {
        if (outFile.exists()) outFile.delete()

        val layoutMode = if (smartCrop) {
            Presentation.LAYOUT_SCALE_TO_FIT_WITH_CROP
        } else {
            Presentation.LAYOUT_SCALE_TO_FIT
        }

        val totalContrast = (config.style.contrast + config.contrastAdjust).coerceIn(-0.8f, 0.8f)
        val totalSat = (config.style.saturationDelta + config.saturationAdjust).coerceIn(-80f, 80f)

        val baseEffects = mutableListOf<Effect>(
            Presentation.createForWidthAndHeight(width, height, layoutMode),
            Contrast(totalContrast),
            HslAdjustment.Builder().adjustSaturation(totalSat).build()
        )

        if (config.overlayPos != OverlayPos.NONE && config.tripTitle.isNotBlank()) {
            val span = SpannableString(config.tripTitle.trim()).apply {
                setSpan(ForegroundColorSpan(Color.WHITE), 0, length, Spannable.SPAN_EXCLUSIVE_EXCLUSIVE)
            }
            val overlaySettings = OverlaySettings.Builder()
                .setOverlayFrameAnchor(0f, config.overlayPos.yNorm)
                .build()
            val textOverlay = TextOverlay.createStaticTextOverlay(span, overlaySettings)
            baseEffects.add(OverlayEffect(ImmutableList.of(textOverlay)))
        }

        val editedItems = items.map { picked ->
            val clipEffectsList = baseEffects.toMutableList()
            if (picked.isVideo && picked.speed != 1.0f) {
                clipEffectsList.add(SpeedChangeEffect(picked.speed))
            }
            val clipEffects = Effects(emptyList(), clipEffectsList)

            if (!picked.isVideo) {
                val durMs = if (useCustomTrim) {
                    picked.durationMs.coerceIn(500L, 8000L)
                } else {
                    (config.style.photoDurationMs * fastFactor).toLong().coerceAtLeast(800L)
                }
                val mi = MediaItem.Builder()
                    .setUri(picked.uri)
                    .setMimeType(MimeTypes.IMAGE_JPEG)
                    .setImageDurationMs(durMs)
                    .build()
                EditedMediaItem.Builder(mi)
                    .setDurationUs(durMs * 1000L)
                    .setFrameRate(30)
                    .setEffects(clipEffects)
                    .build()
            } else {
                val startMs = if (useCustomTrim) picked.trimStartMs else 0L
                val endMs = if (useCustomTrim) {
                    picked.trimEndMs.coerceAtLeast(startMs + 200L)
                } else {
                    val maxD = (config.style.videoMaxDurationMs * fastFactor).toLong().coerceAtLeast(1000L)
                    picked.durationMs.coerceAtMost(maxD).coerceAtLeast(150L)
                }
                val mi = MediaItem.Builder()
                    .setUri(picked.uri)
                    .setClippingConfiguration(
                        MediaItem.ClippingConfiguration.Builder()
                            .setStartPositionMs(startMs)
                            .setEndPositionMs(endMs)
                            .build()
                    )
                    .build()
                EditedMediaItem.Builder(mi)
                    .setRemoveAudio(config.muteOriginalAudio)
                    .setEffects(clipEffects)
                    .build()
            }
        }

        val mainSeq = EditedMediaItemSequence(editedItems)
        val sequences = mutableListOf(mainSeq)

        if (config.musicUri != null) {
            val musicItem = EditedMediaItem.Builder(MediaItem.fromUri(config.musicUri))
                .setRemoveVideo(true)
                .build()
            sequences.add(EditedMediaItemSequence(listOf(musicItem), true))
        }

        val composition = Composition.Builder(sequences)
            .experimentalSetForceAudioTrack(true)
            .build()

        val targetBitrate = if (config.highQuality) 14_000_000 else 8_000_000
        val encoderSettings = VideoEncoderSettings.Builder()
            .setBitrate(targetBitrate)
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
