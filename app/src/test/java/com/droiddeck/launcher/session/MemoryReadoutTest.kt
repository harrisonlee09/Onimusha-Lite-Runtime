package com.droiddeck.launcher.session

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class MemoryReadoutTest {
    private val meminfo = """
        MemTotal:       11379920 kB
        MemFree:          527864 kB
        MemAvailable:    3235768 kB
        Buffers:            1024 kB
        Cached:           110000 kB
        Active(file):     150000 kB
        Inactive(file):   180000 kB
        SwapTotal:      16777212 kB
        SwapFree:       10358080 kB
    """.trimIndent()

    @Test fun memoryAndSwapInUseComeFromMeminfo() {
        val device = MemoryReadout.parseMeminfo(meminfo)!!
        assertEquals(11379920L - 3235768L, device.usedKb)
        assertEquals(16777212L - 10358080L, device.swapUsedKb)
        assertEquals(527864L, device.freeKb)
        assertEquals(110000L, device.fileCachedKb)
        assertEquals(150000L, device.activeFileKb)
        assertEquals(180000L, device.inactiveFileKb)
        assertEquals("7.8", MemoryReadout.gb(device.usedKb))
        assertEquals("10.9", MemoryReadout.gb(device.totalKb))
        assertEquals(0L, MemoryReadout.parseMeminfo("MemTotal: 100 kB\nMemAvailable: 40 kB\n")!!.swapUsedKb)
        assertNull(MemoryReadout.parseMeminfo("MemTotal: 100 kB\n"))
    }

    @Test fun aProcessCountsItsResidentAnonymousAndSharedMemory() {
        val status = """
            Name:	Diablo IV.exe
            VmRSS:	 2000000 kB
            RssAnon:	 1500000 kB
            RssFile:	  400000 kB
            RssShmem:	  100000 kB
            VmSwap:	  300000 kB
        """.trimIndent()
        assertEquals(1600000L, MemoryReadout.residentKb(status))
        assertEquals(0L, MemoryReadout.residentKb("Name:\tkthreadd\n"))
    }

    @Test fun theGameIsWhatRunsInAWinePrefix() {
        fun env(vararg vars: String) = vars.joinToString("\u0000", postfix = "\u0000").toByteArray()
        assertTrue(MemoryReadout.inWinePrefix(env("HOME=/root", "WINEPREFIX=/root/pfx", "DISPLAY=:0")))
        assertTrue(MemoryReadout.inWinePrefix("WINEPREFIX=/x".toByteArray()))
        assertFalse(MemoryReadout.inWinePrefix(env("HOME=/root", "STEAM_COMPAT_DATA_PATH=/x", "MY_WINEPREFIX=/y")))
        assertFalse(MemoryReadout.inWinePrefix(ByteArray(0)))
    }

    @Test fun namedSteamAndFexProcessesTakePrecedenceOverInheritedWineEnvironment() {
        assertEquals(MemoryReadout.ProcessGroup.WEBHELPER, MemoryReadout.group("steamwebhelper", root = false, winePrefix = true))
        assertEquals(MemoryReadout.ProcessGroup.FEX, MemoryReadout.group("FEXInterpreter", root = false, winePrefix = true))
        assertEquals(MemoryReadout.ProcessGroup.WINE, MemoryReadout.group("Onimusha.exe", root = false, winePrefix = true))
        assertEquals(MemoryReadout.ProcessGroup.LAUNCHER, MemoryReadout.group("launcher.olr", root = true, winePrefix = false))
    }

    @Test fun readsKernelPressureAndLeavesUnavailableValuesMissing() {
        val psi = "some avg10=7.23 avg60=2.31 avg300=0.48 total=43198\nfull avg10=3.02 avg60=0.20 avg300=0.10 total=9876"
        assertEquals(7.23, MemoryReadout.pressureAverage(psi, "some")!!, 0.0)
        assertEquals(3.02, MemoryReadout.pressureAverage(psi, "full")!!, 0.0)
        assertEquals(43198L, MemoryReadout.pressureTotal(psi, "some"))
        assertNull(MemoryReadout.pressureAverage("", "some"))
        assertNull(MemoryReadout.pressureTotal("some avg10=0.30", "some"))
    }

    @Test fun kernelReclaimCountersPreserveMissingFieldsAndAvoidDoubleCountingAllocstalls() {
        val input = "allocstall_normal 12\nallocstall_movable 8\npgscan_direct 51\npgsteal_kswapd 49\n"
        assertEquals(listOf(20L, 51L, null, null, 49L, null), OlrKernelMemory.parseVmstat(input))
        assertEquals(listOf(25L, 51L, null, null, 49L, null), OlrKernelMemory.parseVmstat(input + "allocstall 25\n"))
        assertEquals(List<Long?>(6) { null }, OlrKernelMemory.parseVmstat(""))
    }

    @Test fun unavailableRollupMetricsDoNotBecomeZerosOrUseUnproportionalSwap() {
        val memory = MemoryReadout.ProcessMemory()
        memory.add("VmRSS: 200 kB\nVmSwap: 90 kB", "Rss: 196 kB\nPss: 100 kB\nSwapPss: 0 kB")
        memory.add("VmRSS: 80 kB\nVmSwap: 61 kB", "")
        assertEquals(2, memory.processes)
        assertEquals(276L, memory.sum(MemoryReadout.ProcessMetric.RSS))
        assertEquals(2, memory.count(MemoryReadout.ProcessMetric.RSS))
        assertEquals(100L, memory.sum(MemoryReadout.ProcessMetric.PSS))
        assertEquals(1, memory.count(MemoryReadout.ProcessMetric.PSS))
        assertEquals(0L, memory.sum(MemoryReadout.ProcessMetric.SWAP_PSS))
        assertEquals(1, memory.count(MemoryReadout.ProcessMetric.SWAP_PSS))
        assertNull(memory.sum(MemoryReadout.ProcessMetric.PSS_ANON))
    }

    @Test fun anticipatesFallingHeadroomOnlyOnTwelveGbClassDevicesAndWithCooldown() {
        val device = MemoryReadout.Device(11_379_920, 1400 * 1024, 0, 0)
        val previous = device.copy(availableKb = 1600 * 1024)
        assertTrue(OlrMemoryPolicy.shouldTrim(device, previous, 5000, null))
        assertFalse(OlrMemoryPolicy.shouldTrim(device, device, 5000, null))
        assertFalse(OlrMemoryPolicy.shouldTrim(device, previous, 5000, 0))
        assertFalse(OlrMemoryPolicy.shouldTrim(device.copy(totalKb = 8L * 1024 * 1024), previous, 5000, null))
        assertTrue(OlrMemoryPolicy.shouldTrim(device.copy(availableKb = 895 * 1024), null, 5000, null))
    }

    @Test fun swapLossRequiresBothLowHeadroomAndPsi() {
        val current = MemoryReadout.Device(11_379_920, 1700 * 1024, 8L * 1024 * 1024, 512 * 1024)
        val previous = current.copy(swapFreeKb = 640 * 1024)
        assertTrue(OlrMemoryPolicy.pressureRising(current, previous, 7.0))
        assertFalse(OlrMemoryPolicy.pressureRising(current, previous, 4.0))
        assertFalse(OlrMemoryPolicy.pressureRising(current.copy(availableKb = 2L * 1024 * 1024), previous, 7.0))
    }

    @Test fun theLogLineSaysEveryPartInMegabytes() {
        val device = MemoryReadout.Device(totalKb = 11_379_920, availableKb = 1_048_576, swapTotalKb = 16_777_212, swapFreeKb = 8_388_606)
        val split = MemoryReadout.Split(gameKb = 2_097_152, droiddeckKb = 524_288, gpuKb = 3_145_728)
        assertEquals(
            "used 10089/11113 MB, available 1024 MB, swap 8191/16383 MB | game 2048, launcher tree 512 MB (anon/shmem RSS), device KGSL 3072 MB",
            MemoryLog.line(device, split),
        )
        assertTrue(MemoryLog.line(device, split.copy(gpuKb = null)).endsWith("device KGSL ? MB"))
    }
    @Test fun pressureBandsAndReclaimCooldown() {
        fun reclaim(availableMiB: Int, strong: Boolean = false, loss: Long = 0,
                    gpu: Long? = null, full: Double? = null, elapsed: Long = 60_000) =
            OlrPressure.reclaim(strong, availableMiB * 1024L, loss, 0, gpu, null, full, elapsed)

        assertEquals(OlrPressure.Level.NORMAL, OlrPressure.level(2561L * 1024))
        assertEquals(OlrPressure.Level.WARNING, OlrPressure.level(1792L * 1024))
        assertEquals(OlrPressure.Level.CRITICAL, OlrPressure.level(1024L * 1024))
        assertEquals(OlrPressure.Level.EMERGENCY, OlrPressure.level(1023L * 1024))
        assertTrue(reclaim(1500, full = 1.0))
        assertFalse(reclaim(1500))
        assertTrue(reclaim(1500, strong = true, elapsed = 20_000))
        assertFalse(reclaim(1500, strong = true, elapsed = 19_999))
        assertTrue(reclaim(2000, strong = true, loss = 100 * 1024L, gpu = 80 * 1024L))
        assertFalse(reclaim(2600, strong = true, loss = 100 * 1024L, full = 3.0))
        assertTrue(reclaim(900, elapsed = 10_000))
        assertFalse(reclaim(900, elapsed = 9_999))
    }

}
