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
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AddPhotoAlternate
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Download
import androidx.compose.material.icons.filled.Movie
import androidx.compose.material.icons.filled.Share
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.FileProvider
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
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
                Surface(modifier = Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
                    TripCutScreen()
                }
            }
        }
    }
}

@Composable
fun TripCutScreen() {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    var pickedMedia by remember { mutableStateOf<List<PickedMedia>>(emptyList()) }
    var tripTitle by remember { mutableStateOf("My Recent Trip") }
    var selectedStyle by remember { mutableStateOf(TRIP_STYLES.first()) }
    var smartCrop by remember { mutableStateOf(true) }
    var highQuality by remember { mutableStateOf(true) }

    var isRendering by remember { mutableStateOf(false) }
    var progressPct by remember { mutableIntStateOf(0) }
    var progressMsg by remember { mutableStateOf("") }
    var errorMsg by remember { mutableStateOf<String?>(null) }
    var exportedVideos by remember { mutableStateOf<List<ExportedVideo>>(emptyList()) }

    fun appendPickedUris(source: String, uris: List<Uri>) {
        DebugLogger.log("PICKER", "$source returned ${uris.size} URI(s)")
        if (uris.isEmpty()) return
        val videoExts = setOf("mp4", "mov", "m4v", "mkv", "webm", "avi", "3gp")
        val mapped = uris.map { uri ->
            val mime = context.contentResolver.getType(uri) ?: "unknown"
            val name = resolveFileName(context, uri)
            val ext = name.substringAfterLast('.', "").lowercase()
            val isVid = mime.startsWith("video/") || ext in videoExts
            DebugLogger.log("PICKER", "  item: name=$name mime=$mime isVideo=$isVid uri=$uri")
            PickedMedia(uri = uri, name = name, isVideo = isVid)
        }
        pickedMedia = pickedMedia + mapped
        errorMsg = null
    }

    val mediaPicker = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.PickMultipleVisualMedia(maxItems = 500)
    ) { uris: List<Uri> ->
        appendPickedUris("PhotoPicker", uris)
    }

    val docPicker = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.OpenMultipleDocuments()
    ) { uris: List<Uri> ->
        appendPickedUris("DocPicker", uris)
    }

    val photoCount = pickedMedia.count { !it.isVideo }
    val videoCount = pickedMedia.count { it.isVideo }

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .padding(horizontal = 16.dp),
        contentPadding = PaddingValues(top = 20.dp, bottom = 36.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp)
    ) {
        // Header
        item {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Box(
                    modifier = Modifier
                        .size(44.dp)
                        .clip(RoundedCornerShape(14.dp))
                        .background(Brush.linearGradient(listOf(Color(0xFFF59E0B), Color(0xFFF43F5E)))),
                    contentAlignment = Alignment.Center
                ) {
                    Icon(Icons.Default.Movie, contentDescription = null, tint = Color(0xFF09090B))
                }
                Column {
                    Text("TripCut Studio", fontSize = 22.sp, fontWeight = FontWeight.Bold, color = Color.White)
                    Text("100s of trip photos & videos → Reels, Shorts & Full Film", fontSize = 12.sp, color = Color(0xFFA1A1AA))
                }
            }
        }

        // Step 1: Pick Media
        item {
            Card(
                colors = CardDefaults.cardColors(containerColor = Color(0xFF18181B)),
                border = BorderStroke(1.dp, Color(0xFF27272A)),
                shape = RoundedCornerShape(18.dp)
            ) {
                Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text("1. Select Trip Photos & Videos", fontWeight = FontWeight.SemiBold, fontSize = 15.sp)
                    Button(
                        onClick = {
                            try {
                                mediaPicker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageAndVideo))
                            } catch (_: Exception) {
                                docPicker.launch(arrayOf("image/*", "video/*"))
                            }
                        },
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(12.dp),
                        colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF27272A), contentColor = Color.White)
                    ) {
                        Icon(Icons.Default.AddPhotoAlternate, contentDescription = null, modifier = Modifier.size(18.dp))
                        Spacer(Modifier.width(8.dp))
                        Text(if (pickedMedia.isEmpty()) "Pick from Gallery" else "Add More from Gallery")
                    }
                    OutlinedButton(
                        onClick = { docPicker.launch(arrayOf("image/*", "video/*")) },
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(12.dp)
                    ) {
                        Text("Browse Files / Folders", fontSize = 12.sp, color = Color(0xFFFBBF24))
                    }

                    if (pickedMedia.isNotEmpty()) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Text(
                                "$photoCount photos · $videoCount videos selected",
                                fontSize = 13.sp,
                                color = Color(0xFFFBBF24),
                                fontWeight = FontWeight.Medium
                            )
                            TextButton(onClick = { pickedMedia = emptyList() }) {
                                Text("Clear", color = Color(0xFFF43F5E), fontSize = 12.sp)
                            }
                        }
                    }
                }
            }
        }

        // Step 2: Style Selection
        item {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text("2. Choose Editing Style", fontWeight = FontWeight.SemiBold, fontSize = 15.sp, color = Color.White)
                LazyRow(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    items(TRIP_STYLES) { style ->
                        val active = style.id == selectedStyle.id
                        Card(
                            modifier = Modifier
                                .width(200.dp)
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
                            Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween, modifier = Modifier.fillMaxWidth()) {
                                    Text(style.name, fontWeight = FontWeight.Bold, fontSize = 14.sp, color = Color.White)
                                    Box(modifier = Modifier.size(10.dp).clip(CircleShape).background(Color(style.accentHex)))
                                }
                                Text(style.tagline, fontSize = 11.sp, color = Color(style.accentHex), maxLines = 1, overflow = TextOverflow.Ellipsis)
                                Text(style.description, fontSize = 11.sp, color = Color(0xFFA1A1AA), maxLines = 2, overflow = TextOverflow.Ellipsis)
                            }
                        }
                    }
                }
            }
        }

        // Step 3: Trip Options
        item {
            Card(
                colors = CardDefaults.cardColors(containerColor = Color(0xFF18181B)),
                border = BorderStroke(1.dp, Color(0xFF27272A)),
                shape = RoundedCornerShape(18.dp)
            ) {
                Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Text("3. Trip Details & Export", fontWeight = FontWeight.SemiBold, fontSize = 15.sp)
                    OutlinedTextField(
                        value = tripTitle,
                        onValueChange = { tripTitle = it },
                        label = { Text("Trip Name") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(12.dp)
                    )
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Column {
                            Text("Smart Crop (9:16 Full-Bleed)", fontSize = 13.sp, color = Color.White)
                            Text("Fill vertical screen without black bars", fontSize = 11.sp, color = Color(0xFFA1A1AA))
                        }
                        Switch(checked = smartCrop, onCheckedChange = { smartCrop = it })
                    }
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Column {
                            Text("1080p Full HD", fontSize = 13.sp, color = Color.White)
                            Text("Off = 720p faster export", fontSize = 11.sp, color = Color(0xFFA1A1AA))
                        }
                        Switch(checked = highQuality, onCheckedChange = { highQuality = it })
                    }
                }
            }
        }

        // Generate Button & Progress
        item {
            Button(
                onClick = {
                    isRendering = true
                    errorMsg = null
                    exportedVideos = emptyList()
                    progressPct = 5
                    progressMsg = "Preparing ${pickedMedia.size} items..."
                    scope.launch {
                        try {
                            val res = VideoEngine.renderPack(
                                context = context,
                                media = pickedMedia,
                                style = selectedStyle,
                                tripTitle = tripTitle,
                                smartCrop = smartCrop,
                                highQuality = highQuality
                            ) { pct, msg ->
                                progressPct = pct
                                progressMsg = msg
                            }
                            exportedVideos = res
                        } catch (e: Exception) {
                            errorMsg = e.message ?: "Export failed"
                        } finally {
                            isRendering = false
                        }
                    }
                },
                enabled = pickedMedia.isNotEmpty() && !isRendering,
                modifier = Modifier.fillMaxWidth().height(52.dp),
                shape = RoundedCornerShape(14.dp)
            ) {
                Text(
                    if (isRendering) "Rendering Videos..." else "Create Reels, Shorts & Full Film",
                    fontWeight = FontWeight.Bold
                )
            }

            if (isRendering) {
                Spacer(Modifier.height(12.dp))
                LinearProgressIndicator(
                    progress = { progressPct / 100f },
                    modifier = Modifier.fillMaxWidth().height(8.dp).clip(RoundedCornerShape(4.dp))
                )
                Spacer(Modifier.height(6.dp))
                Text("$progressPct% · $progressMsg", fontSize = 12.sp, color = Color(0xFFFBBF24))
            }

            if (errorMsg != null) {
                Spacer(Modifier.height(8.dp))
                Text("Error: $errorMsg", color = Color(0xFFF43F5E), fontSize = 12.sp)
            }
        }

        // Exported Results
        if (exportedVideos.isNotEmpty()) {
            item {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Icon(Icons.Default.CheckCircle, contentDescription = null, tint = Color(0xFF10B981))
                    Text("Ready to Upload (${exportedVideos.size} Videos)", fontWeight = FontWeight.Bold, fontSize = 16.sp)
                }
            }

            items(exportedVideos) { out ->
                Card(
                    colors = CardDefaults.cardColors(containerColor = Color(0xFF18181B)),
                    border = BorderStroke(1.dp, Color(0xFF27272A)),
                    shape = RoundedCornerShape(16.dp)
                ) {
                    Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Column {
                                Text(out.title, fontWeight = FontWeight.Bold, fontSize = 15.sp, color = Color.White)
                                Text("${out.platformLabel} · ${out.clipCount} clips · ${out.sizeMb}", fontSize = 12.sp, color = Color(0xFFA1A1AA))
                            }
                        }
                        Row(horizontalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxWidth()) {
                            OutlinedButton(
                                onClick = {
                                    val uri = VideoEngine.saveVideoToGallery(context, out.file)
                                    val msg = if (uri != null) "Saved to Movies/TripCut!" else "Could not save to Gallery"
                                    DebugLogger.log("GALLERY", "Save ${out.file.name} -> $uri")
                                    Toast.makeText(context, msg, Toast.LENGTH_SHORT).show()
                                },
                                modifier = Modifier.weight(1f),
                                shape = RoundedCornerShape(10.dp)
                            ) {
                                Icon(Icons.Default.Download, contentDescription = null, modifier = Modifier.size(16.dp))
                                Spacer(Modifier.width(6.dp))
                                Text("Save to Gallery", fontSize = 12.sp)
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
                                    context.startActivity(Intent.createChooser(intent, "Upload ${out.title}"))
                                },
                                modifier = Modifier.weight(1f),
                                shape = RoundedCornerShape(10.dp)
                            ) {
                                Icon(Icons.Default.Share, contentDescription = null, modifier = Modifier.size(16.dp))
                                Spacer(Modifier.width(6.dp))
                                Text("Share / Post", fontSize = 12.sp)
                            }
                        }
                    }
                }
            }
        }

        // Debug Logs Console
        item {
            Card(
                colors = CardDefaults.cardColors(containerColor = Color(0xFF111114)),
                border = BorderStroke(1.dp, Color(0xFF27272A)),
                shape = RoundedCornerShape(16.dp)
            ) {
                Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text("Debug Logs (${DebugLogger.entries.size})", fontWeight = FontWeight.SemiBold, fontSize = 13.sp, color = Color(0xFFFBBF24))
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            TextButton(onClick = { DebugLogger.clear() }) {
                                Text("Clear", fontSize = 11.sp, color = Color(0xFFA1A1AA))
                            }
                            Button(
                                onClick = {
                                    val ok = DebugLogger.copyToClipboard(context)
                                    Toast.makeText(
                                        context,
                                        if (ok) "Logs copied to clipboard!" else "Copy failed",
                                        Toast.LENGTH_SHORT
                                    ).show()
                                },
                                shape = RoundedCornerShape(8.dp),
                                contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp)
                            ) {
                                Text("Copy Logs", fontSize = 11.sp, fontWeight = FontWeight.Bold)
                            }
                        }
                    }
                    Text(
                        text = DebugLogger.entries.takeLast(35).joinToString("\n"),
                        fontSize = 10.sp,
                        lineHeight = 14.sp,
                        fontFamily = androidx.compose.ui.text.font.FontFamily.Monospace,
                        color = Color(0xFFD4D4D8)
                    )
                }
            }
        }
    }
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
