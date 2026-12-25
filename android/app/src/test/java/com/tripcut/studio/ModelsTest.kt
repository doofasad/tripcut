package com.tripcut.studio

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ModelsTest {
    @Test
    fun allFiveStylesAreConfiguredWithValidDurations() {
        assertEquals(5, TRIP_STYLES.size)
        val ids = TRIP_STYLES.map { it.id }.toSet()
        assertEquals(setOf("vlog", "cinematic", "fast_reel", "chill_diary", "adventure"), ids)

        TRIP_STYLES.forEach { style ->
            assertTrue("photoDurationMs must be positive for ${style.id}", style.photoDurationMs >= 1000L)
            assertTrue("videoMaxDurationMs must exceed photoDurationMs for ${style.id}", style.videoMaxDurationMs >= style.photoDurationMs)
        }
    }
}
