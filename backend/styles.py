"""Editing style presets and FFmpeg filter configurations for TripCut."""

from dataclasses import dataclass, field
from typing import Dict, List


@dataclass(frozen=True)
class EditingStyle:
    id: str
    name: str
    tagline: str
    description: str
    # Pacing in seconds
    photo_duration: float
    video_max_duration: float
    min_clip_duration: float
    transition_duration: float
    transition_type: str  # ffmpeg xfade transition name
    # Color & look
    eq_filter: str
    colorbalance_filter: str
    # Ken Burns motion for photos: zoom_in, zoom_out, pan_right, pan_left
    photo_motions: List[str] = field(default_factory=list)
    # Audio mix
    keep_original_audio: bool = True
    original_audio_volume: float = 0.45
    music_volume: float = 0.65
    # Typography & overlay
    font_color: str = "white"
    accent_color: str = "#F59E0B"
    title_position: str = "bottom_left"  # center, bottom_left, top_center
    # Built-in synth music mood if user doesn't upload custom audio
    music_mood: str = "upbeat"


STYLES: Dict[str, EditingStyle] = {
    "vlog": EditingStyle(
        id="vlog",
        name="Travel Vlog",
        tagline="Bright, energetic, story-driven cuts",
        description=(
            "Natural travel-vlog pacing with crisp contrast, warm highlights, "
            "ambient audio preserved under your soundtrack, and clean lower-third titles."
        ),
        photo_duration=2.4,
        video_max_duration=4.5,
        min_clip_duration=1.5,
        transition_duration=0.35,
        transition_type="fade",
        eq_filter="eq=contrast=1.06:brightness=0.02:saturation=1.15",
        colorbalance_filter="colorbalance=rs=0.03:gs=0.01:bs=-0.02",
        photo_motions=["zoom_in", "pan_right", "zoom_out", "pan_left"],
        keep_original_audio=True,
        original_audio_volume=0.55,
        music_volume=0.55,
        font_color="white",
        accent_color="#38BDF8",
        title_position="bottom_left",
        music_mood="upbeat",
    ),
    "cinematic": EditingStyle(
        id="cinematic",
        name="Cinematic Film",
        tagline="Moody teal-orange grade & sweeping pacing",
        description=(
            "Dramatic 24fps-inspired pacing with filmic contrast, subtle teal-and-orange "
            "color balance, smooth cross-dissolves, and centered editorial titles."
        ),
        photo_duration=3.6,
        video_max_duration=6.0,
        min_clip_duration=2.2,
        transition_duration=0.65,
        transition_type="dissolve",
        eq_filter="eq=contrast=1.12:brightness=-0.02:saturation=1.05",
        colorbalance_filter="colorbalance=rs=0.05:gs=-0.01:bs=-0.06:rm=0.02:bm=-0.04:rh=-0.02:bh=0.05",
        photo_motions=["zoom_in", "zoom_out"],
        keep_original_audio=True,
        original_audio_volume=0.30,
        music_volume=0.75,
        font_color="white",
        accent_color="#F59E0B",
        title_position="center",
        music_mood="cinematic",
    ),
    "fast_reel": EditingStyle(
        id="fast_reel",
        name="Fast-Paced Reel",
        tagline="High-energy rapid cuts for TikTok & Reels",
        description=(
            "Punchy, scroll-stopping 0.9s–2.0s cuts with vibrant saturation, "
            "dynamic zoom motion, and bold social-first title hooks."
        ),
        photo_duration=1.2,
        video_max_duration=2.0,
        min_clip_duration=0.8,
        transition_duration=0.20,
        transition_type="slideleft",
        eq_filter="eq=contrast=1.10:brightness=0.03:saturation=1.28",
        colorbalance_filter="colorbalance=rs=0.02:gs=0.0:bs=0.02",
        photo_motions=["zoom_in", "pan_right", "zoom_in", "pan_left"],
        keep_original_audio=False,
        original_audio_volume=0.0,
        music_volume=0.85,
        font_color="white",
        accent_color="#F43F5E",
        title_position="top_center",
        music_mood="energetic",
    ),
    "chill_diary": EditingStyle(
        id="chill_diary",
        name="Chill Diary",
        tagline="Warm nostalgic tones & gentle flow",
        description=(
            "Relaxed lo-fi travel diary with soft warm tones, gentle dissolves, "
            "and unhurried moments that let the scenery breathe."
        ),
        photo_duration=3.4,
        video_max_duration=5.5,
        min_clip_duration=2.0,
        transition_duration=0.75,
        transition_type="fade",
        eq_filter="eq=contrast=0.98:brightness=0.03:saturation=0.92",
        colorbalance_filter="colorbalance=rs=0.07:gs=0.03:bs=-0.05",
        photo_motions=["zoom_out", "pan_left", "zoom_in", "pan_right"],
        keep_original_audio=True,
        original_audio_volume=0.40,
        music_volume=0.65,
        font_color="#FEF3C7",
        accent_color="#FBBF24",
        title_position="bottom_left",
        music_mood="chill",
    ),
    "adventure": EditingStyle(
        id="adventure",
        name="Adventure & Action",
        tagline="Crisp, vibrant, outdoor-ready momentum",
        description=(
            "Built for hikes, road trips, and outdoor action with crisp clarity, "
            "vibrant greens/blues, and brisk rhythmic transitions."
        ),
        photo_duration=1.8,
        video_max_duration=3.0,
        min_clip_duration=1.1,
        transition_duration=0.25,
        transition_type="wipeleft",
        eq_filter="eq=contrast=1.14:brightness=0.01:saturation=1.22",
        colorbalance_filter="colorbalance=rs=-0.01:gs=0.02:bs=0.04",
        photo_motions=["zoom_in", "pan_right", "pan_left"],
        keep_original_audio=True,
        original_audio_volume=0.35,
        music_volume=0.75,
        font_color="white",
        accent_color="#10B981",
        title_position="bottom_left",
        music_mood="energetic",
    ),
}


def list_styles_payload() -> List[dict]:
    return [
        {
            "id": s.id,
            "name": s.name,
            "tagline": s.tagline,
            "description": s.description,
            "photo_duration": s.photo_duration,
            "video_max_duration": s.video_max_duration,
            "music_mood": s.music_mood,
            "accent_color": s.accent_color,
        }
        for s in STYLES.values()
    ]
