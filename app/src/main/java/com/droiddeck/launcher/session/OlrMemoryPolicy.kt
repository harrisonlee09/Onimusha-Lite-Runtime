package com.droiddeck.launcher.session

import android.content.Context
import android.util.Log
import coil.imageLoader
import java.nio.file.Files

internal class OlrMemoryPolicy(context: Context, steamSession: Boolean) {
    private val app = context.applicationContext
    private val trimImages = steamSession && SessionPrefs.olrAggressiveMemory(app)
    private val adviseFiles = steamSession && SessionPrefs.olrFileCacheAdvice(app)
    private var lastActionMs: Long? = null
    private var filesAdvised = false

    val enabled = trimImages || adviseFiles

    fun sample(device: MemoryReadout.Device, previous: MemoryReadout.Device?, nowMs: Long) {
        if (!shouldTrim(device, previous, nowMs, lastActionMs)) return
        lastActionMs = nowMs
        if (trimImages) {
            val cache = app.imageLoader.memoryCache
            val before = cache?.size
            cache?.clear()
            Log.i("Memory", "OLR launcher image cache bytes: $before -> ${cache?.size}")
        }
        if (adviseFiles && !filesAdvised) {
            filesAdvised = true
            val acceptedBytes = runCatching { adviseImageCache() }
                .onFailure { Log.w("Memory", "OLR image file cache advice unavailable", it) }.getOrNull()
            Log.i("Memory", "OLR image file cache advice accepted bytes: $acceptedBytes")
        }
    }

    @OptIn(coil.annotation.ExperimentalCoilApi::class)
    private fun adviseImageCache(): Long {
        val directory = app.imageLoader.diskCache?.directory?.toFile() ?: return 0
        val cacheRoot = app.cacheDir.canonicalFile
        if (directory.parentFile?.canonicalFile != cacheRoot) return 0
        var accepted = 0L
        Files.newDirectoryStream(directory.toPath()).use { entries ->
            for (path in entries.asSequence().take(256)) {
                if (Thread.currentThread().isInterrupted || accepted >= 64L * 1024 * 1024) break
                val name = path.fileName.toString()
                if (IMAGE_DATA.matches(name)) {
                    accepted += OlrFileCache.advise(directory.absolutePath, name, 64L * 1024 * 1024 - accepted)
                }
            }
        }
        return accepted
    }

    companion object {
        private val IMAGE_DATA = Regex("[a-f0-9]{64}\\.1")

        internal fun shouldTrim(
            device: MemoryReadout.Device,
            previous: MemoryReadout.Device?,
            nowMs: Long,
            lastActionMs: Long?,
        ): Boolean {
            if (device.totalKb !in 10L * 1024 * 1024..13L * 1024 * 1024) return false
            if (lastActionMs != null && nowMs - lastActionMs < 60_000L) return false
            if (device.availableKb <= 1152L * 1024) return true
            return device.availableKb <= 1536L * 1024 && previous != null &&
                previous.availableKb - device.availableKb >= 128L * 1024
        }
    }
}

private object OlrFileCache {
    init {
        System.loadLibrary("olr_reclaim")
    }

    external fun advise(directory: String, filename: String, maxBytes: Long): Long
}
