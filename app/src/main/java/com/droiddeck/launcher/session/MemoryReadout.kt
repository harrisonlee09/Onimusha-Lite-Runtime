package com.droiddeck.launcher.session

import android.content.Context
import android.os.Handler
import android.os.Looper
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import coil.imageLoader
import com.droiddeck.launcher.R
import java.io.File
import java.util.Locale

internal object MemoryReadout {
    data class Device(
        val totalKb: Long, val availableKb: Long, val swapTotalKb: Long, val swapFreeKb: Long,
        val fileCachedKb: Long? = null, val reclaimableSlabKb: Long? = null, val sharedKb: Long? = null,
        val freeKb: Long? = null, val activeFileKb: Long? = null, val inactiveFileKb: Long? = null,
    ) {
        val usedKb get() = (totalKb - availableKb).coerceAtLeast(0)
        val swapUsedKb get() = (swapTotalKb - swapFreeKb).coerceAtLeast(0)
    }

    data class Split(val gameKb: Long, val droiddeckKb: Long, val gpuKb: Long?)

    internal enum class ProcessGroup {
        LAUNCHER, STEAM, WEBHELPER, WINE, FEX, GAMESCOPE, OTHER
    }

    internal fun group(name: String, root: Boolean, winePrefix: Boolean): ProcessGroup = when {
        root -> ProcessGroup.LAUNCHER
        name.equals("steamwebhelper", ignoreCase = true) -> ProcessGroup.WEBHELPER
        name.equals("steam", ignoreCase = true) -> ProcessGroup.STEAM
        name.equals("gamescope", ignoreCase = true) -> ProcessGroup.GAMESCOPE
        name.startsWith("FEX", ignoreCase = true) -> ProcessGroup.FEX
        winePrefix || name.startsWith("wine", ignoreCase = true) -> ProcessGroup.WINE
        else -> ProcessGroup.OTHER
    }

    internal enum class ProcessMetric(val column: String, val field: String) {
        RSS("rss", "Rss"), PSS("pss", "Pss"), SWAP_PSS("swap_pss", "SwapPss"),
        PSS_ANON("pss_anon", "Pss_Anon"), PSS_FILE("pss_file", "Pss_File"),
        PSS_SHMEM("pss_shmem", "Pss_Shmem"),
    }

    internal class ProcessMemory {
        var processes = 0
            private set
        private val sums = LongArray(ProcessMetric.entries.size)
        private val counts = IntArray(ProcessMetric.entries.size)

        fun add(status: String, rollup: String) {
            processes++
            val fields = kbFields(rollup)
            for (metric in ProcessMetric.entries) {
                val value = fields[metric.field] ?: if (metric == ProcessMetric.RSS) kbFields(status)["VmRSS"] else null
                if (value == null) continue
                sums[metric.ordinal] += value
                counts[metric.ordinal]++
            }
        }

        fun count(metric: ProcessMetric): Int = counts[metric.ordinal]

        fun sum(metric: ProcessMetric): Long? = sums[metric.ordinal].takeIf { count(metric) > 0 }
    }

    private val KB_FIELD = Regex("""^([A-Za-z_()]+):[ \t]+([0-9]+)[ \t]+kB[ \t]*$""")

    private fun kbFields(text: String): Map<String, Long> = text.lineSequence().mapNotNull { line ->
        val match = KB_FIELD.matchEntire(line) ?: return@mapNotNull null
        match.groupValues[2].toLongOrNull()?.let { match.groupValues[1] to it }
    }.toMap()

    fun parseMeminfo(text: String): Device? {
        val fields = kbFields(text)
        return Device(
            fields["MemTotal"] ?: return null, fields["MemAvailable"] ?: return null,
            fields["SwapTotal"] ?: 0, fields["SwapFree"] ?: 0,
            fields["Cached"], fields["SReclaimable"], fields["Shmem"],
            fields["MemFree"], fields["Active(file)"], fields["Inactive(file)"],
        )
    }

    fun residentKb(status: String): Long {
        fun field(name: String) = Regex("""(?m)^$name:\s+(\d+) kB""").find(status)?.groupValues?.get(1)?.toLongOrNull() ?: 0
        return field("RssAnon") + field("RssShmem")
    }

    fun inWinePrefix(environ: ByteArray): Boolean {
        var start = 0
        val key = "WINEPREFIX=".toByteArray()
        for (i in 0..environ.size) {
            if (i == environ.size || environ[i] == 0.toByte()) {
                if (i - start >= key.size && (key.indices).all { environ[start + it] == key[it] }) return true
                start = i + 1
            }
        }
        return false
    }

    fun gb(kb: Long): String = String.format(Locale.US, "%.1f", kb / (1024.0 * 1024.0))

    internal fun pressureAverage(text: String, scope: String): Double? =
        pressureField(text, scope, "avg10")?.toDoubleOrNull()

    internal fun pressureTotal(text: String, scope: String): Long? =
        pressureField(text, scope, "total")?.toLongOrNull()

    private fun pressureField(text: String, scope: String, field: String): String? =
        text.lineSequence().firstOrNull { it.startsWith("$scope ") }
            ?.split(' ')?.firstOrNull { it.startsWith("$field=") }
            ?.substringAfter('=')

    internal fun pressure(): String = runCatching { File("/proc/pressure/memory").readText() }.getOrDefault("")

    fun availableMb(): Long? = runCatching { parseMeminfo(File("/proc/meminfo").readText())?.availableKb?.div(1024) }.getOrNull()

    fun device(): Device? = runCatching { parseMeminfo(File("/proc/meminfo").readText()) }.getOrNull()

    fun split(
        root: Int = android.os.Process.myPid(),
        breakdown: MutableMap<ProcessGroup, ProcessMemory>? = null,
        rollupBudgetNanos: Long = Long.MAX_VALUE,
    ): Split {
        val parents = HashMap<Int, Int>()
        File("/proc").listFiles()?.forEach { entry ->
            val pid = entry.name.toIntOrNull() ?: return@forEach
            parentOf(pid)?.let { parents[pid] = it }
        }
        val children = parents.entries.groupBy({ it.value }, { it.key })
        var game = 0L
        var droiddeck = 0L
        val queue = ArrayDeque<Int>().apply { add(root) }
        val seen = HashSet<Int>()
        val scanStarted = System.nanoTime()
        while (queue.isNotEmpty()) {
            val pid = queue.removeFirst()
            if (!seen.add(pid)) continue
            val status = runCatching { File("/proc/$pid/status").readText() }.getOrNull()
            if (status != null) {
                val kb = residentKb(status)
                val windows = pid != root && runCatching { inWinePrefix(File("/proc/$pid/environ").readBytes()) }.getOrDefault(false)
                if (windows) game += kb else droiddeck += kb
                if (breakdown != null) {
                    val name = status.lineSequence().firstOrNull { it.startsWith("Name:") }
                        ?.substringAfter(':')?.trim().orEmpty()
                    val memory = breakdown.getOrPut(group(name, pid == root, windows)) { ProcessMemory() }
                    val withinBudget = System.nanoTime() - scanStarted < rollupBudgetNanos
                    val rollup = if (withinBudget) {
                        runCatching { File("/proc/$pid/smaps_rollup").readText() }.getOrDefault("")
                    } else ""
                    memory.add(status, rollup)
                }
            }
            children[pid]?.let(queue::addAll)
        }
        return Split(game, droiddeck, gpuKb())
    }

    private fun parentOf(pid: Int): Int? {
        val stat = runCatching { File("/proc/$pid/stat").readText() }.getOrNull() ?: return null
        val close = stat.lastIndexOf(')')
        if (close < 0 || close + 2 >= stat.length) return null
        return stat.substring(close + 2).split(' ').getOrNull(1)?.toIntOrNull()
    }

    internal fun gpuKb(): Long? = runCatching {
        File("/sys/class/kgsl/kgsl/page_alloc").readText().trim().split(Regex("\\s+"))[0].toLong() / 1024
    }.getOrNull()
}

object MemoryLog {
    private const val TAG = "Memory"
    private const val PERIOD_MS = 2_000L
    private const val DETAIL_MS = 6_000L
    private const val MAX_FILE_BYTES = 1024 * 1024
    @Volatile private var thread: Thread? = null

    internal fun line(device: MemoryReadout.Device, split: MemoryReadout.Split): String =
        "used ${device.usedKb / 1024}/${device.totalKb / 1024} MB, available ${device.availableKb / 1024} MB, " +
            "swap ${device.swapUsedKb / 1024}/${device.swapTotalKb / 1024} MB | game ${split.gameKb / 1024}, " +
            "launcher tree ${split.droiddeckKb / 1024} MB (anon/shmem RSS), device KGSL " +
            "${split.gpuKb?.div(1024) ?: "?"} MB"

    @Synchronized
    fun start(context: Context, directory: File) {
        if (thread != null) return
        val output = File(directory, "olr-memory-v2.tsv")
        val timeline = File(directory, "olr-memory-timeline.tsv")
        val kernelSnapshot = File(directory, "olr-kernel-memory.txt")
        val markerFile = File(directory, "olr-marker.txt")
        val policy = OlrMemoryPolicy(context, SessionState.mode == SessionService.MODE_STEAM)
        thread = Thread({
            var previous: MemoryReadout.Device? = null
            val start = android.os.SystemClock.elapsedRealtime()
            val groups = MemoryReadout.ProcessGroup.entries
            val metrics = MemoryReadout.ProcessMetric.entries
            var policyPrevious: MemoryReadout.Device? = null
            var previousGpu: Long? = null
            var lastDetail = start - DETAIL_MS
            var lastScanMs = 0L
            var lastTimelineGpu: Long? = null
            var pressureSnapshotTaken = false
            var marker = ""
            val allowedMarkers = setOf("shader_compile", "capcom_logo", "save_notice", "pre_menu", "menu_first_frame", "menu_10s")
            if (policy.timeline && !timeline.exists()) runCatching {
                kernelSnapshot.writeText(OlrKernelMemory.snapshot("session_start"))
                timeline.writeText("elapsed_ms\twall_ms\tsession_phase\tmarker\tavailable_kib\tswap_free_kib\tkgsl_device_kib\tpsi_some\tpsi_full\tjava_heap_bytes\tnative_heap_bytes\tcoil_bytes\tpressure\tmem_free_kib\tactive_file_kib\tinactive_file_kib\tcached_kib\tpsi_some_total_us\tpsi_full_total_us\tallocstall_total\tpgscan_direct_pages\tpgscan_kswapd_pages\tpgsteal_direct_pages\tpgsteal_kswapd_pages\tworkingset_refault_file_pages\tkgsl_delta_kib\n")
            }
            val header = listOf("phase", "elapsed_ms", "system_total_kib", "available_kib", "available_delta_kib",
                "system_swap_used_kib", "system_swap_delta_kib", "system_cached_kib", "system_sreclaimable_kib",
                "system_shmem_kib", "kgsl_device_kib", "kgsl_device_delta_kib", "psi_some_avg10", "psi_full_avg10") +
                groups.flatMap {
                    val name = it.name.lowercase(Locale.ROOT)
                    listOf("${name}_observed_processes") + metrics.flatMap { metric ->
                        listOf("${name}_${metric.column}_kib", "${name}_${metric.column}_samples")
                    }
                }
            runCatching {
                if (!output.exists()) output.writeText(header.joinToString("\t", postfix = "\n"))
            }
            while (!Thread.currentThread().isInterrupted) {
                val iterationStart = android.os.SystemClock.elapsedRealtime()
                runCatching {
                    val device = MemoryReadout.device() ?: return@runCatching
                    val now = android.os.SystemClock.elapsedRealtime()
                    val pressure = MemoryReadout.pressure()
                    val psiSome = MemoryReadout.pressureAverage(pressure, "some")
                    val psiFull = MemoryReadout.pressureAverage(pressure, "full")
                    val gpu = if (policy.timeline) MemoryReadout.gpuKb() else null
                    val gpuDelta = gpu?.let { current -> lastTimelineGpu?.let { current - it } }
                    lastTimelineGpu = gpu
                    if (policy.timeline && timeline.length() < MAX_FILE_BYTES) {
                        if (markerFile.length() in 1..48) {
                            val sample = runCatching {
                                markerFile.inputStream().use { input ->
                                    val bytes = ByteArray(49)
                                    val count = input.read(bytes)
                                    if (count in 1..48) String(bytes, 0, count, Charsets.UTF_8).trim() else ""
                                }
                            }.getOrDefault("")
                            if (sample in allowedMarkers) marker = sample
                        }
                        val heap = Runtime.getRuntime()
                        val imageBytes = context.applicationContext.imageLoader.memoryCache?.size ?: ""
                        val level = OlrPressure.level(device.availableKb)
                        if (!pressureSnapshotTaken && (level == OlrPressure.Level.CRITICAL || level == OlrPressure.Level.EMERGENCY ||
                                    (gpuDelta ?: 0) >= 128L * 1024)) {
                            pressureSnapshotTaken = true
                            runCatching { kernelSnapshot.appendText(OlrKernelMemory.snapshot("pressure_or_gpu_burst")) }
                        }
                        val counters = OlrKernelMemory.counters()
                        timeline.appendText(listOf(now - start, System.currentTimeMillis(), SessionState.phase.name,
                            marker, device.availableKb, device.swapFreeKb, gpu ?: "", psiSome ?: "", psiFull ?: "",
                            heap.totalMemory() - heap.freeMemory(), android.os.Debug.getNativeHeapAllocatedSize(),
                            imageBytes, level.name, device.freeKb, device.activeFileKb, device.inactiveFileKb,
                            device.fileCachedKb, MemoryReadout.pressureTotal(pressure, "some"),
                            MemoryReadout.pressureTotal(pressure, "full")).plus(counters).plus(gpuDelta)
                            .joinToString("\t", postfix = "\n") { it?.toString().orEmpty() })
                    }
                    val fast = policy.fastMonitor && OlrMemoryPolicy.pressureRising(device, policyPrevious, psiSome)
                    if ((policy.enabled || policy.fastMonitor) && !SessionState.suspended && !SessionState.suspending &&
                        !SessionState.stopRequested && !Thread.currentThread().isInterrupted) {
                        if (policy.enabled) policy.sample(device, policyPrevious, now, psiSome, psiFull, gpuDelta)
                        policyPrevious = device
                    } else {
                        policyPrevious = null
                    }
                    val detailInterval = if (fast && lastScanMs < 150) PERIOD_MS else DETAIL_MS
                    if (now - lastDetail < detailInterval) return@runCatching
                    lastDetail = now
                    val breakdown = mutableMapOf<MemoryReadout.ProcessGroup, MemoryReadout.ProcessMemory>()
                    val scanStart = android.os.SystemClock.elapsedRealtime()
                    val split = MemoryReadout.split(breakdown = breakdown,
                        rollupBudgetNanos = if (fast || policy.timeline) 100_000_000L else Long.MAX_VALUE)
                    lastScanMs = android.os.SystemClock.elapsedRealtime() - scanStart
                    android.util.Log.i(TAG, line(device, split))
                    val prior = previous
                    val values = listOf(
                        if (prior == null) "session_start" else SessionState.phase.name.lowercase(Locale.ROOT),
                        now - start,
                        device.totalKb,
                        device.availableKb,
                        prior?.let { device.availableKb - it.availableKb } ?: "",
                        device.swapUsedKb,
                        prior?.let { device.swapUsedKb - it.swapUsedKb } ?: "",
                        device.fileCachedKb ?: "",
                        device.reclaimableSlabKb ?: "",
                        device.sharedKb ?: "",
                        split.gpuKb ?: "",
                        split.gpuKb?.let { currentGpu -> previousGpu?.let { currentGpu - it } } ?: "",
                        MemoryReadout.pressureAverage(pressure, "some") ?: "",
                        MemoryReadout.pressureAverage(pressure, "full") ?: "",
                    ) + groups.flatMap { group ->
                        val memory = breakdown[group]
                        listOf(memory?.processes ?: 0) + metrics.flatMap { metric ->
                            listOf(memory?.sum(metric) ?: "", memory?.count(metric) ?: 0)
                        }
                    }
                    if (output.length() < MAX_FILE_BYTES) output.appendText(values.joinToString("\t", postfix = "\n"))
                    previous = device
                    previousGpu = split.gpuKb
                }
                try { Thread.sleep(if (policy.timeline) (1_000L - (android.os.SystemClock.elapsedRealtime() - iterationStart)).coerceAtLeast(100L) else if (policy.enabled || policy.fastMonitor) PERIOD_MS else DETAIL_MS) } catch (e: InterruptedException) { break }
            }
        }, "memory-log").apply { isDaemon = true; start() }
    }

    @Synchronized
    fun stop() {
        thread?.interrupt()
        thread = null
    }
}

class MemoryHud(context: Context) {
    var text by mutableStateOf("")
        private set

    private val context = context.applicationContext
    private val handler = Handler(Looper.getMainLooper())
    @Volatile private var running = false
    @Volatile private var generation = 0
    private var thread: Thread? = null

    fun refresh() {
        if (SessionPrefs.memoryHud(context) == SessionPrefs.MEMORY_HUD_OFF) stop() else start()
    }

    fun start() {
        if (running || SessionPrefs.memoryHud(context) == SessionPrefs.MEMORY_HUD_OFF) return
        running = true
        val token = ++generation
        thread = Thread({
            while (running && generation == token) {
                val line = runCatching { sample() }.getOrDefault("")
                handler.post { if (running && generation == token) text = line }
                try { Thread.sleep(PERIOD_MS) } catch (e: InterruptedException) { break }
            }
        }, "memory-hud").apply { isDaemon = true; start() }
    }

    fun stop() {
        running = false
        generation++
        thread?.interrupt()
        thread = null
        text = ""
    }

    private fun sample(): String {
        val device = MemoryReadout.device() ?: return ""
        val memory = context.getString(
            R.string.memory_hud_simple,
            MemoryReadout.gb(device.usedKb), MemoryReadout.gb(device.totalKb),
            MemoryReadout.gb(device.swapUsedKb), MemoryReadout.gb(device.swapTotalKb),
        )
        if (SessionPrefs.memoryHud(context) != SessionPrefs.MEMORY_HUD_ADVANCED) return memory
        val split = MemoryReadout.split()
        val parts = context.getString(
            R.string.olr_memory_hud_processes,
            MemoryReadout.gb(split.gameKb), MemoryReadout.gb(split.droiddeckKb),
        )
        val gpu = split.gpuKb?.let { context.getString(R.string.memory_hud_gpu, MemoryReadout.gb(it)) }
        return listOfNotNull(memory, parts, gpu).joinToString("\n")
    }

    private companion object {
        const val PERIOD_MS = 2000L
    }
}
