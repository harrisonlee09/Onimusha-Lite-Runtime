package com.droiddeck.launcher.session

internal object OlrPressure {
    enum class Level { NORMAL, WARNING, CRITICAL, EMERGENCY }

    fun level(availableKb: Long): Level = when {
        availableKb < 1024L * 1024 -> Level.EMERGENCY
        availableKb < 1792L * 1024 -> Level.CRITICAL
        availableKb <= 2560L * 1024 -> Level.WARNING
        else -> Level.NORMAL
    }

    fun reclaim(
        strong: Boolean,
        availableKb: Long,
        ramLossKb: Long,
        swapLossKb: Long,
        gpuGrowthKb: Long?,
        psiSome: Double?,
        psiFull: Double?,
        elapsedSinceActionMs: Long,
    ): Boolean {
        val pressure = level(availableKb)
        val cooldown = if (pressure == Level.EMERGENCY) 10_000L else if (strong) 20_000L else 40_000L
        if (elapsedSinceActionMs < cooldown || pressure == Level.NORMAL) return false
        if (pressure == Level.EMERGENCY) return true
        val fastLoss = ramLossKb >= 96L * 1024 || swapLossKb >= 64L * 1024
        val gpuGrowth = (gpuGrowthKb ?: 0) >= 64L * 1024
        val stalled = (psiFull ?: 0.0) >= 1.0 || (psiSome ?: 0.0) >= 5.0
        return pressure == Level.CRITICAL && (strong || fastLoss || stalled) ||
            strong && fastLoss && (stalled || gpuGrowth)
    }
}
