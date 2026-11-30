package com.droiddeck.launcher.session

import android.content.Context
import android.util.Log
import coil.imageLoader
import java.nio.file.Files

internal class OlrMemoryPolicy(context: Context, steamSession: Boolean) {
    private val app = context.applicationContext
    private val trimImages = steamSession && SessionPrefs.olrAggressiveMemory(app)
    private val saver = if (steamSession) SessionPrefs.olrGraphicsMemory(app) else 0
    val timeline = steamSession && (saver != 0 || SessionPrefs.olrTimeline(app))
    private val adviseFiles = steamSession && SessionPrefs.olrFileCacheAdvice(app)
    private val budgetBytes = SessionPrefs.olrBudget(app).toLong() * 1024 * 1024
    val fastMonitor = steamSession && (SessionPrefs.olrExtras(app) and SessionPrefs.OLR_FAST_MONITOR) != 0
    private var lastActionMs: Long? = null
    private var filesAdvised = false

    val enabled = trimImages || adviseFiles || saver != 0

    fun sample(
        device: MemoryReadout.Device, previous: MemoryReadout.Device?, nowMs: Long,
        psiSome: Double?, psiFull: Double?, gpuGrowthKb: Long?,
    ) {
        val trim = if (saver == 0) shouldTrim(device, previous, nowMs, lastActionMs, psiSome)
        else OlrPressure.reclaim(
            saver == 2, device.availableKb,
            previous?.let { it.availableKb - device.availableKb } ?: 0,
            previous?.let { it.swapFreeKb - device.swapFreeKb } ?: 0,
            gpuGrowthKb, psiSome, psiFull, lastActionMs?.let { nowMs - it } ?: Long.MAX_VALUE,
        )
        if (trim && (trimImages || saver != 0)) {
            lastActionMs = nowMs
            trimLauncherImages(app, "pressure")
        }
        if (adviseFiles && !filesAdvised && shouldTrim(device, previous, nowMs, null, psiSome)) {
            filesAdvised = true
            val acceptedBytes = runCatching { adviseImageCache() }
                .onFailure { Log.w("Memory", "OLR image file cache advice unavailable", it) }.getOrNull()
            Log.i("Memory", "OLR image file cache advice accepted bytes: $acceptedBytes of $budgetBytes")
        }
    }

    @OptIn(coil.annotation.ExperimentalCoilApi::class)
    private fun adviseImageCache(): Long {
        val directory = app.imageLoader.diskCache?.directory?.toFile() ?: return 0
        val cacheRoot = app.cacheDir.canonicalFile
        if (directory.parentFile?.canonicalFile != cacheRoot) return 0
        var accepted = 0L
        Files.newDirectoryStream(directory.toPath()).use { entries ->
            for (path in entries.asSequence().take(512)) {
                if (Thread.currentThread().isInterrupted || accepted >= budgetBytes) break
                val name = path.fileName.toString()
                if (IMAGE_DATA.matches(name)) {
                    accepted += OlrFileCache.advise(directory.absolutePath, name, budgetBytes - accepted)
                }
            }
        }
        return accepted
    }

    companion object {
        private val IMAGE_DATA = Regex("[a-f0-9]{64}\\.1")

        fun trimLauncherImages(context: Context, reason: String) {
            val cache = context.applicationContext.imageLoader.memoryCache ?: return
            val before = cache.size
            if (before == 0) return
            cache.clear()
            Log.i("Memory", "OLR launcher image cache bytes ($reason): $before -> ${cache.size}")
        }

        internal fun pressureRising(
            device: MemoryReadout.Device,
            previous: MemoryReadout.Device?,
            psiSome: Double?,
        ): Boolean {
            if (device.availableKb <= 1152L * 1024) return true
            if (device.availableKb > 1792L * 1024) return false
            val ramFalling = previous != null && previous.availableKb - device.availableKb >= 128L * 1024
            val swapFalling = previous != null && previous.swapFreeKb - device.swapFreeKb >= 64L * 1024
            return (ramFalling && device.availableKb <= 1536L * 1024) ||
                (psiSome != null && psiSome >= 5.0 && (ramFalling || swapFalling))
        }

        internal fun shouldTrim(
            device: MemoryReadout.Device,
            previous: MemoryReadout.Device?,
            nowMs: Long,
            lastActionMs: Long?,
            psiSome: Double? = null,
        ): Boolean {
            if (device.totalKb !in 10L * 1024 * 1024..13L * 1024 * 1024) return false
            if (lastActionMs != null && nowMs - lastActionMs < 60_000L) return false
            return pressureRising(device, previous, psiSome)
        }
    }
}

private object OlrFileCache {
    init {
        System.loadLibrary("olr_reclaim")
    }

    external fun advise(directory: String, filename: String, maxBytes: Long): Long
}
