package com.droiddeck.launcher.session

import android.os.SystemClock
import java.io.File

internal object OlrKernelMemory {
    private val counters = listOf(
        "pgscan_direct", "pgscan_kswapd", "pgsteal_direct", "pgsteal_kswapd", "workingset_refault_file",
    )

    fun counters(): List<Long?> = runCatching {
        parseVmstat(File("/proc/vmstat").readText())
    }.getOrElse { List(counters.size + 1) { null } }

    internal fun parseVmstat(text: String): List<Long?> {
        var allocstall: Long? = null
        var allocstallByZone: Long? = null
        val values = mutableMapOf<String, Long>()
        for (line in text.lineSequence()) {
            val delimiter = line.indexOf(' ')
            if (delimiter < 0) continue
            val name = line.substring(0, delimiter)
            val value = line.substring(delimiter + 1).trim().toLongOrNull() ?: continue
            when {
                name == "allocstall" -> allocstall = value
                name.startsWith("allocstall_") -> allocstallByZone = (allocstallByZone ?: 0) + value
                name in counters -> values[name] = value
            }
        }
        return listOf(allocstall ?: allocstallByZone) + counters.map(values::get)
    }

    fun snapshot(label: String): String = buildString {
        appendLine("[$label] wall_ms=${System.currentTimeMillis()} elapsed_realtime_ms=${SystemClock.elapsedRealtime()}")
        for (path in listOf("/proc/zoneinfo", "/proc/buddyinfo")) {
            appendLine(path)
            appendLine(runCatching {
                File(path).reader().use { reader ->
                    val buffer = CharArray(32768)
                    val count = reader.read(buffer)
                    if (count > 0) String(buffer, 0, count) else ""
                }
            }.getOrElse { "unavailable: ${it.javaClass.simpleName}" })
        }
        for (path in listOf("/sys/kernel/mem-offline", "/sys/kernel/mem_offline", "/sys/devices/system/memory")) {
            val result = runCatching {
                File(path).list()?.let { "readable directory" } ?: "not visible or unreadable"
            }.getOrDefault("not visible or unreadable")
            appendLine("$path: $result")
        }
    }
}
