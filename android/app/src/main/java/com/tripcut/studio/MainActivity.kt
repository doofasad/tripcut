package com.tripcut.studio

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.provider.OpenableColumns
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ArrowDownward
import androidx.compose.material.icons.filled.ArrowUpward
import androidx.compose.material.icons.filled.ContentCopy
import androidx.compose.material.icons.filled.DeleteOutline
import androidx.compose.material.icons.filled.Download
import androidx.compose.material.icons.filled.FolderOpen
import androidx.compose.material.icons.filled.MusicNote
import androidx.compose.material.icons.filled.PhotoLibrary
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Share
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.FileProvider
import androidx.media3.common.MediaItem
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.ui.PlayerView
import kotlinx.coroutines.launch
import java.io.File
import java.util.Locale

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        DebugLogger.init(applicationContext)
        setContent {
            MaterialTheme(
                colorScheme = darkColorScheme(
                    primary = Color(0xFFF59E0B),
                    secondary = Color(0xFFF43F5E),
                    background = Color(0xFF09090B),
                    surface = Color(0xFF18181B),
                    onPrimary = Color(0xFF09090B),
                    onBackground = Color(0xFFF4F4F5),
                    onSurface = Color(0xFFF4F4F5)
                )
            ) {
                Surface(
                    modifier = Modifier
                        .fillMaxSize()
                        .statusBarsPadding()
                        .navigationBarsPadding(),
                    color = MaterialTheme.colorScheme.background
                ) {
                    TripCutEditorScreen()
                }
            }
        }
    }
}

@Composable
fun TripCutEditorScreen() {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    var pickedMedia by remember { mutableStateOf<List<PickedMedia>>(emptyList()) }
    var selectedClipIndex by remember { mutableIntStateOf(-1) }
    var tripTitle by remember { mutableStateOf("My Trip") }
    var selectedStyle by remember { mutableStateOf(TRIP_STYLES.first()) }
    var overlayPos by remember { mutableStateOf(OverlayPos.BOTTOM) }
    var contrastAdjust by remember { mutableFloatStateOf(0f) }
    var saturationAdjust by remember { mutableFloatStateOf(0f) }
    var muteOriginal by remember { mutableStateOf(false) }
    var musicUri by remember { mutableStateOf<Uri?>(null) }
    var musicName by remember { mutableStateOf<String?>(null) }
    var smartCrop by remember { mutableStateOf(true) }
    var highQuality by remember { mutableStateOf(true) }

    var isRendering by remember { mutableStateOf(false) }
    var progressPct by remember { mutableIntStateOf(0) }
    var progressMsg by remember { mutableStateOf("") }
    var errorMsg by remember { mutableStateOf<String?>(null) }
    var exportedVideos by remember { mutableStateOf<List<ExportedVideo>>(emptyList()) }
    var previewFile by remember { mutableStateOf<File?>(null) }

    fun appendPickedUris(source: String, uris: List<Uri>) {
        DebugLogger.log("PICKER", "$source -> ${uris.size} URI(s)")
        if (uris.isEmpty()) return
        val videoExts = setOf("mp4", "mov", "m4v", "mkv", "webm", "avi", "3gp")
        val mapped = uris.map { uri ->
            val mime = context.contentResolver.getType(uri) ?: "unknown"
            val name = resolveFileName(context, uri)
            val ext = name.substringAfterLast('.', "").lowercase()
            val isVid = mime.startsWith("video/") || ext in videoExts
            val dur = if (isVid) VideoEngine.probeVideoDurationMs(context, uri) else selectedStyle.photoDurationMs
            DebugLogger.log("PICKER", "  $name ($mime) vid=$isVid dur=${dur}ms")
            PickedMedia(
                uri = uri,
                name = name,
                isVideo = isVid,
                durationMs = dur,
                trimStartMs = 0L,
                trimEndMs = dur
            )
        }
        pickedMedia = pickedMedia + mapped
        if (selectedClipIndex < 0 && pickedMedia.isNotEmpty()) selectedClipIndex = 0
        errorMsg = null
    }

    val permLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.RequestMultiplePermissions()
    ) { grants ->
        DebugLogger.log("PERM", "Permissions result: $grants")
    }

    LaunchedEffect(Unit) {
        val perms = if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.TIRAMISU) {
            arrayOf(
                android.Manifest.permission.READ_MEDIA_IMAGES,
                android.Manifest.permission.READ_MEDIA_VIDEO
            )
        } else if (android.os.Build.VERSION.SDK_INT <= android.os.Build.VERSION_CODES.P) {
            arrayOf(
                android.Manifest.permission.READ_EXTERNAL_STORAGE,
                android.Manifest.permission.WRITE_EXTERNAL_STORAGE
            )
        } else {
            arrayOf(android.Manifest.permission.READ_EXTERNAL_STORAGE)
        }
        permLauncher.launch(perms)
    }

    val mediaPicker = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.PickMultipleVisualMedia(maxItems = 500)
    ) { uris -> appendPickedUris("PhotoPicker", uris) }

    val docPicker = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.OpenMultipleDocuments()
    ) { uris -> appendPickedUris("DocPicker", uris) }

    val musicPicker = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.OpenDocument()
    ) { uri ->
        if (uri != null) {
            musicUri = uri
            musicName = resolveFileName(context, uri)
            DebugLogger.log("AUDIO", "Selected music: $musicName")
        }
    }

    val photoCount = pickedMedia.count { !it.isVideo }
    val videoCount = pickedMedia.count { it.isVideo }

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .padding(horizontal = 16.dp),
        contentPadding = PaddingValues(top = 12.dp, bottom = 28.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        // Header
        item {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Box(
                    modifier = Modifier
                        .size(42.dp)
                        .clip(RoundedCornerShape(13.dp))
                        .background(Brush.linearGradient(listOf(Color(0xFFF59E0B), Color(0xFFF43F5E)))),
                    contentAlignment = Alignment.Center
                ) {
                    Text("🎬", fontSize = 20.sp)
                }
                Column {
                    Text("TripCut Studio", fontSize = 21.sp, fontWeight = FontWeight.Bold, color = Color.White)
                    Text("✂️ Trim · 🎨 Grade · 🎵 Audio · 📱 Reels & 🎞️ Film", fontSize = 11.sp, color = Color(0xFFA1A1AA))
                }
            }
        }

        // 1. Media + Audio Picker
        item {
            Card(
                colors = CardDefaults.cardColors(containerColor = Color(0xFF18181B)),
                border = BorderStroke(1.dp, Color(0xFF27272A)),
                shape = RoundedCornerShape(18.dp)
            ) {
                Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text("1 · 📂 Media & Audio", fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
                        if (pickedMedia.isNotEmpty()) {
                            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                Text("📸 $photoCount  🎥 $videoCount", fontSize = 12.sp, color = Color(0xFFFBBF24), fontWeight = FontWeight.SemiBold)
                                IconButton(
                                    onClick = { pickedMedia = emptyList(); selectedClipIndex = -1 },
                                    modifier = Modifier.size(28.dp)
                                ) {
                                    Icon(Icons.Default.DeleteOutline, contentDescription = "Clear", tint = Color(0xFFF43F5E), modifier = Modifier.size(18.dp))
                                }
                            }
                        }
                    }

                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                        Button(
                            onClick = {
                                try {
                                    mediaPicker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageAndVideo))
                                } catch (_: Exception) {
                                    docPicker.launch(arrayOf("image/*", "video/*"))
                                }
                            },
                            modifier = Modifier.weight(1f),
                            shape = RoundedCornerShape(12.dp),
                            colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF27272A), contentColor = Color.White)
                        ) {
                            Icon(Icons.Default.PhotoLibrary, contentDescription = null, modifier = Modifier.size(15.dp))
                            Spacer(Modifier.width(5.dp))
                            Text("Gallery", fontSize = 12.sp)
                        }
                        OutlinedButton(
                            onClick = { docPicker.launch(arrayOf("image/*", "video/*")) },
                            modifier = Modifier.weight(1f),
                            shape = RoundedCornerShape(12.dp)
                        ) {
                            Icon(Icons.Default.FolderOpen, contentDescription = null, modifier = Modifier.size(15.dp), tint = Color(0xFFFBBF24))
                            Spacer(Modifier.width(5.dp))
                            Text("Files", fontSize = 12.sp, color = Color(0xFFFBBF24))
                        }
                        OutlinedButton(
                            onClick = { musicPicker.launch(arrayOf("audio/*")) },
                            modifier = Modifier.weight(1f),
                            shape = RoundedCornerShape(12.dp)
                        ) {
                            Icon(Icons.Default.MusicNote, contentDescription = null, modifier = Modifier.size(15.dp), tint = Color(0xFF38BDF8))
                            Spacer(Modifier.width(5.dp))
                            Text("Music", fontSize = 12.sp, color = Color(0xFF38BDF8))
                        }
                    }

                    if (musicName != null) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Text("🎵 $musicName", fontSize = 12.sp, color = Color(0xFF38BDF8), maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                            TextButton(onClick = { musicUri = null; musicName = null }) {
                                Text("✖", fontSize = 12.sp, color = Color(0xFFF43F5E))
                            }
                        }
                    }
                }
            }
        }

        // 2. Interactive Timeline Editor (Reorder, Trim, Speed)
        if (pickedMedia.isNotEmpty()) {
            item {
                Card(
                    colors = CardDefaults.cardColors(containerColor = Color(0xFF18181B)),
                    border = BorderStroke(1.dp, Color(0xFF27272A)),
                    shape = RoundedCornerShape(18.dp)
                ) {
                    Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        Text("2 · 🎞️ Timeline (${pickedMedia.size} clips)", fontWeight = FontWeight.SemiBold, fontSize = 14.sp)

                        LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            itemsIndexed(pickedMedia) { idx, clip ->
                                val isSel = idx == selectedClipIndex
                                Card(
                                    modifier = Modifier
                                        .width(138.dp)
                                        .clickable { selectedClipIndex = idx },
                                    colors = CardDefaults.cardColors(
                                        containerColor = if (isSel) Color(0xFF292014) else Color(0xFF111114)
                                    ),
                                    border = BorderStroke(1.dp, if (isSel) Color(0xFFF59E0B) else Color(0xFF27272A)),
                                    shape = RoundedCornerShape(12.dp)
                                ) {
                                    Column(modifier = Modifier.padding(8.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                        Text(
                                            "${idx + 1}. ${if (clip.isVideo) "🎥" else "📸"} ${clip.name}",
                                            fontSize = 11.sp,
                                            color = Color.White,
                                            maxLines = 1,
                                            overflow = TextOverflow.Ellipsis
                                        )
                                        val durSec = if (clip.isVideo) {
                                            String.format(Locale.US, "%.1fs · %.1fx", (clip.trimEndMs - clip.trimStartMs) / 1000f, clip.speed)
                                        } else {
                                            String.format(Locale.US, "%.1fs", clip.durationMs / 1000f)
                                        }
                                        Text(durSec, fontSize = 10.sp, color = Color(0xFFFBBF24))
                                        Row(horizontalArrangement = Arrangement.SpaceBetween, modifier = Modifier.fillMaxWidth()) {
                                            IconButton(
                                                onClick = {
                                                    if (idx > 0) {
                                                        val mut = pickedMedia.toMutableList()
                                                        val tmp = mut[idx - 1]
                                                        mut[idx - 1] = mut[idx]
                                                        mut[idx] = tmp
                                                        pickedMedia = mut
                                                        selectedClipIndex = idx - 1
                                                    }
                                                },
                                                modifier = Modifier.size(24.dp)
                                            ) {
                                                Icon(Icons.Default.ArrowUpward, contentDescription = "Move up", modifier = Modifier.size(14.dp), tint = Color(0xFFA1A1AA))
                                            }
                                            IconButton(
                                                onClick = {
                                                    if (idx < pickedMedia.lastIndex) {
                                                        val mut = pickedMedia.toMutableList()
                                                        val tmp = mut[idx + 1]
                                                        mut[idx + 1] = mut[idx]
                                                        mut[idx] = tmp
                                                        pickedMedia = mut
                                                        selectedClipIndex = idx + 1
                                                    }
                                                },
                                                modifier = Modifier.size(24.dp)
                                            ) {
                                                Icon(Icons.Default.ArrowDownward, contentDescription = "Move down", modifier = Modifier.size(14.dp), tint = Color(0xFFA1A1AA))
                                            }
                                            IconButton(
                                                onClick = {
                                                    val mut = pickedMedia.toMutableList()
                                                    mut.removeAt(idx)
                                                    pickedMedia = mut
                                                    selectedClipIndex = (mut.lastIndex).coerceAtLeast(-1)
                                                },
                                                modifier = Modifier.size(24.dp)
                                            ) {
                                                Icon(Icons.Default.DeleteOutline, contentDescription = "Remove", modifier = Modifier.size(14.dp), tint = Color(0xFFF43F5E))
                                            }
                                        }
                                    }
                                }
                            }
                        }

                        // Clip Inspector for Selected Clip
                        val selClip = pickedMedia.getOrNull(selectedClipIndex)
                        if (selClip != null) {
                            HorizontalDivider(color = Color(0xFF27272A))
                            Text("✂️ Edit Clip ${selectedClipIndex + 1}: ${selClip.name}", fontSize = 12.sp, fontWeight = FontWeight.Medium, color = Color(0xFFFBBF24), maxLines = 1, overflow = TextOverflow.Ellipsis)

                            if (selClip.isVideo) {
                                val maxSec = (selClip.durationMs / 1000f).coerceAtLeast(0.5f)
                                val startSec = (selClip.trimStartMs / 1000f).coerceIn(0f, maxSec)
                                val endSec = (selClip.trimEndMs / 1000f).coerceIn(startSec + 0.2f, maxSec)
                                Text(
                                    String.format(Locale.US, "Trim: %.1fs – %.1fs (of %.1fs)", startSec, endSec, maxSec),
                                    fontSize = 11.sp,
                                    color = Color(0xFFA1A1AA)
                                )
                                RangeSlider(
                                    value = startSec..endSec,
                                    onValueChange = { range ->
                                        val mut = pickedMedia.toMutableList()
                                        mut[selectedClipIndex] = selClip.copy(
                                            trimStartMs = (range.start * 1000f).toLong(),
                                            trimEndMs = (range.endInclusive * 1000f).toLong().coerceAtLeast((range.start * 1000f).toLong() + 200L)
                                        )
                                        pickedMedia = mut
                                    },
                                    valueRange = 0f..maxSec
                                )

                                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                                    Text("⏩ Speed:", fontSize = 11.sp, color = Color(0xFFA1A1AA))
                                    listOf(0.5f, 1.0f, 1.5f, 2.0f).forEach { spd ->
                                        FilterChip(
                                            selected = selClip.speed == spd,
                                            onClick = {
                                                val mut = pickedMedia.toMutableList()
                                                mut[selectedClipIndex] = selClip.copy(speed = spd)
                                                pickedMedia = mut
                                            },
                                            label = { Text("${spd}x", fontSize = 11.sp) }
                                        )
                                    }
                                }
                            } else {
                                val sec = selClip.durationMs / 1000f
                                Text(String.format(Locale.US, "⏱️ Photo Duration: %.1fs", sec), fontSize = 11.sp, color = Color(0xFFA1A1AA))
                                Slider(
                                    value = sec,
                                    onValueChange = { v ->
                                        val mut = pickedMedia.toMutableList()
                                        mut[selectedClipIndex] = selClip.copy(durationMs = (v * 1000f).toLong())
                                        pickedMedia = mut
                                    },
                                    valueRange = 0.8f..6.0f
                                )
                            }
                        }
                    }
                }
            }
        }

        // 3. Style & Color Grade
        item {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("3 · 🎨 Style & Color", fontWeight = FontWeight.SemiBold, fontSize = 14.sp, color = Color.White)
                LazyRow(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    items(TRIP_STYLES) { style ->
                        val active = style.id == selectedStyle.id
                        Card(
                            modifier = Modifier
                                .width(132.dp)
                                .clickable { selectedStyle = style },
                            colors = CardDefaults.cardColors(
                                containerColor = if (active) Color(0xFF292014) else Color(0xFF18181B)
                            ),
                            border = BorderStroke(
                                width = if (active) 1.5.dp else 1.dp,
                                color = if (active) Color(style.accentHex) else Color(0xFF27272A)
                            ),
                            shape = RoundedCornerShape(16.dp)
                        ) {
                            Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween, modifier = Modifier.fillMaxWidth()) {
                                    Text(style.emoji, fontSize = 20.sp)
                                    Box(modifier = Modifier.size(8.dp).clip(CircleShape).background(Color(style.accentHex)))
                                }
                                Text(style.name, fontWeight = FontWeight.Bold, fontSize = 14.sp, color = Color.White)
                                Text(style.tagline, fontSize = 11.sp, color = Color(style.accentHex), maxLines = 1, overflow = TextOverflow.Ellipsis)
                            }
                        }
                    }
                }

                Card(
                    colors = CardDefaults.cardColors(containerColor = Color(0xFF18181B)),
                    border = BorderStroke(1.dp, Color(0xFF27272A)),
                    shape = RoundedCornerShape(18.dp)
                ) {
                    Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text(String.format(Locale.US, "◐ Contrast: %+.2f", contrastAdjust), fontSize = 12.sp, color = Color(0xFFA1A1AA))
                        Slider(value = contrastAdjust, onValueChange = { contrastAdjust = it }, valueRange = -0.3f..0.3f)
                        Text(String.format(Locale.US, "🎨 Saturation: %+.0f", saturationAdjust), fontSize = 12.sp, color = Color(0xFFA1A1AA))
                        Slider(value = saturationAdjust, onValueChange = { saturationAdjust = it }, valueRange = -30f..30f)
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Text("🔇 Mute Original Clip Audio", fontSize = 13.sp, color = Color.White)
                            Switch(checked = muteOriginal, onCheckedChange = { muteOriginal = it })
                        }
                    }
                }
            }
        }

        // 4. Text Overlay & Export Options
        item {
            Card(
                colors = CardDefaults.cardColors(containerColor = Color(0xFF18181B)),
                border = BorderStroke(1.dp, Color(0xFF27272A)),
                shape = RoundedCornerShape(18.dp)
            ) {
                Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text("4 · ✏️ Title & Export", fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
                    OutlinedTextField(
                        value = tripTitle,
                        onValueChange = { tripTitle = it },
                        label = { Text("✏️ Video Title") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(12.dp)
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                        Text("🏷️ Text:", fontSize = 11.sp, color = Color(0xFFA1A1AA))
                        OverlayPos.entries.forEach { pos ->
                            FilterChip(
                                selected = overlayPos == pos,
                                onClick = { overlayPos = pos },
                                label = { Text(pos.label, fontSize = 11.sp) }
                            )
                        }
                    }
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text("📱 9:16 Full-Bleed Crop", fontSize = 13.sp, color = Color.White)
                        Switch(checked = smartCrop, onCheckedChange = { smartCrop = it })
                    }
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text("✨ 1080p HD (14 Mbps)", fontSize = 13.sp, color = Color.White)
                        Switch(checked = highQuality, onCheckedChange = { highQuality = it })
                    }
                }
            }
        }

        // Export Button & Progress
        item {
            Button(
                onClick = {
                    isRendering = true
                    errorMsg = null
                    exportedVideos = emptyList()
                    previewFile = null
                    progressPct = 5
                    progressMsg = "⏳ ${pickedMedia.size} clips..."
                    val cfg = EditorConfig(
                        style = selectedStyle,
                        tripTitle = tripTitle,
                        overlayPos = overlayPos,
                        contrastAdjust = contrastAdjust,
                        saturationAdjust = saturationAdjust,
                        muteOriginalAudio = muteOriginal,
                        musicUri = musicUri,
                        musicName = musicName,
                        smartCrop = smartCrop,
                        highQuality = highQuality
                    )
                    scope.launch {
                        try {
                            val res = VideoEngine.renderPack(
                                context = context,
                                media = pickedMedia,
                                config = cfg
                            ) { pct, msg ->
                                progressPct = pct
                                progressMsg = msg
                            }
                            exportedVideos = res
                            previewFile = res.firstOrNull()?.file
                        } catch (e: Exception) {
                            errorMsg = e.message ?: "Export failed"
                        } finally {
                            isRendering = false
                        }
                    }
                },
                enabled = pickedMedia.isNotEmpty() && !isRendering,
                modifier = Modifier.fillMaxWidth().height(50.dp),
                shape = RoundedCornerShape(14.dp)
            ) {
                Text(
                    if (isRendering) "⏳ Exporting..." else "🚀 Export Reels · Shorts · Film",
                    fontWeight = FontWeight.Bold,
                    fontSize = 14.sp
                )
            }

            if (isRendering) {
                Spacer(Modifier.height(10.dp))
                LinearProgressIndicator(
                    progress = { progressPct / 100f },
                    modifier = Modifier.fillMaxWidth().height(8.dp).clip(RoundedCornerShape(4.dp))
                )
                Spacer(Modifier.height(6.dp))
                Text("$progressPct% · $progressMsg", fontSize = 12.sp, color = Color(0xFFFBBF24))
            }

            if (errorMsg != null) {
                Spacer(Modifier.height(8.dp))
                Text("❌ $errorMsg", color = Color(0xFFF43F5E), fontSize = 12.sp)
            }
        }

        // In-App ExoPlayer Video Preview
        if (previewFile != null && previewFile!!.exists()) {
            item {
                Card(
                    colors = CardDefaults.cardColors(containerColor = Color.Black),
                    border = BorderStroke(1.dp, Color(0xFFF59E0B)),
                    shape = RoundedCornerShape(16.dp)
                ) {
                    Column {
                        Text("▶️ Preview: ${previewFile!!.name}", fontSize = 12.sp, color = Color(0xFFFBBF24), modifier = Modifier.padding(10.dp))
                        ExoVideoPreview(file = previewFile!!)
                    }
                }
            }
        }

        // Exported Results
        if (exportedVideos.isNotEmpty()) {
            item {
                Text("✅ Ready (${exportedVideos.size})", fontWeight = FontWeight.Bold, fontSize = 16.sp, color = Color(0xFF10B981))
            }

            items(exportedVideos) { out ->
                Card(
                    colors = CardDefaults.cardColors(containerColor = Color(0xFF18181B)),
                    border = BorderStroke(1.dp, Color(0xFF27272A)),
                    shape = RoundedCornerShape(16.dp)
                ) {
                    Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        Column {
                            Text("🎞️ ${out.title}", fontWeight = FontWeight.Bold, fontSize = 15.sp, color = Color.White)
                            Text("${out.platformLabel} · ${out.clipCount} clips · ${out.sizeMb}", fontSize = 12.sp, color = Color(0xFFA1A1AA))
                        }
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                            OutlinedButton(
                                onClick = { previewFile = out.file },
                                modifier = Modifier.weight(1f),
                                shape = RoundedCornerShape(10.dp)
                            ) {
                                Icon(Icons.Default.PlayArrow, contentDescription = null, modifier = Modifier.size(16.dp))
                                Spacer(Modifier.width(4.dp))
                                Text("Play", fontSize = 12.sp)
                            }
                            OutlinedButton(
                                onClick = {
                                    val uri = VideoEngine.saveVideoToGallery(context, out.file)
                                    val msg = if (uri != null) "✅ Saved!" else "❌ Save failed"
                                    DebugLogger.log("GALLERY", "Save ${out.file.name} -> $uri")
                                    Toast.makeText(context, msg, Toast.LENGTH_SHORT).show()
                                },
                                modifier = Modifier.weight(1f),
                                shape = RoundedCornerShape(10.dp)
                            ) {
                                Icon(Icons.Default.Download, contentDescription = null, modifier = Modifier.size(16.dp))
                                Spacer(Modifier.width(4.dp))
                                Text("Save", fontSize = 12.sp)
                            }
                            Button(
                                onClick = {
                                    val shareUri = FileProvider.getUriForFile(
                                        context,
                                        "${context.packageName}.fileprovider",
                                        out.file
                                    )
                                    val intent = Intent(Intent.ACTION_SEND).apply {
                                        type = "video/mp4"
                                        putExtra(Intent.EXTRA_STREAM, shareUri)
                                        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                                    }
                                    context.startActivity(Intent.createChooser(intent, out.title))
                                },
                                modifier = Modifier.weight(1f),
                                shape = RoundedCornerShape(10.dp)
                            ) {
                                Icon(Icons.Default.Share, contentDescription = null, modifier = Modifier.size(16.dp))
                                Spacer(Modifier.width(4.dp))
                                Text("Share", fontSize = 12.sp)
                            }
                        }
                    }
                }
            }
        }

        // Persistent Debug Logs Console
        item {
            Card(
                colors = CardDefaults.cardColors(containerColor = Color(0xFF111114)),
                border = BorderStroke(1.dp, Color(0xFF27272A)),
                shape = RoundedCornerShape(16.dp)
            ) {
                Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text("🐞 Logs (${DebugLogger.entries.size})", fontWeight = FontWeight.SemiBold, fontSize = 12.sp, color = Color(0xFFFBBF24))
                        Row(horizontalArrangement = Arrangement.spacedBy(4.dp), verticalAlignment = Alignment.CenterVertically) {
                            IconButton(onClick = { DebugLogger.clear() }, modifier = Modifier.size(30.dp)) {
                                Icon(Icons.Default.DeleteOutline, contentDescription = "Clear logs", tint = Color(0xFFA1A1AA), modifier = Modifier.size(16.dp))
                            }
                            OutlinedButton(
                                onClick = {
                                    val savedPath = DebugLogger.saveLogToDownloads(context)
                                    Toast.makeText(
                                        context,
                                        if (savedPath != null) "💾 Saved: $savedPath" else "❌ Save failed",
                                        Toast.LENGTH_LONG
                                    ).show()
                                },
                                shape = RoundedCornerShape(8.dp),
                                contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp)
                            ) {
                                Text("💾 .txt", fontSize = 11.sp, color = Color(0xFFFBBF24))
                            }
                            Button(
                                onClick = {
                                    val ok = DebugLogger.copyToClipboard(context)
                                    Toast.makeText(context, if (ok) "📋 Copied!" else "❌ Copy failed", Toast.LENGTH_SHORT).show()
                                },
                                shape = RoundedCornerShape(8.dp),
                                contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp)
                            ) {
                                Icon(Icons.Default.ContentCopy, contentDescription = null, modifier = Modifier.size(14.dp))
                                Spacer(Modifier.width(4.dp))
                                Text("Copy", fontSize = 11.sp, fontWeight = FontWeight.Bold)
                            }
                        }
                    }
                    Text(
                        text = DebugLogger.entries.takeLast(35).joinToString("\n"),
                        fontSize = 10.sp,
                        lineHeight = 14.sp,
                        fontFamily = FontFamily.Monospace,
                        color = Color(0xFFD4D4D8)
                    )
                }
            }
        }
    }
}

@Composable
fun ExoVideoPreview(file: File) {
    val context = LocalContext.current
    val player = remember(file.absolutePath) {
        ExoPlayer.Builder(context).build().apply {
            setMediaItem(MediaItem.fromUri(Uri.fromFile(file)))
            prepare()
            playWhenReady = true
        }
    }
    DisposableEffect(file.absolutePath) {
        onDispose { player.release() }
    }
    AndroidView(
        factory = { ctx ->
            PlayerView(ctx).apply {
                this.player = player
                useController = true
            }
        },
        update = { it.player = player },
        modifier = Modifier
            .fillMaxWidth()
            .height(260.dp)
    )
}

private fun resolveFileName(context: android.content.Context, uri: Uri): String {
    context.contentResolver.query(uri, null, null, null, null)?.use { cursor ->
        val idx = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
        if (idx >= 0 && cursor.moveToFirst()) {
            return cursor.getString(idx) ?: "media"
        }
    }
    return uri.lastPathSegment ?: "media"
}
