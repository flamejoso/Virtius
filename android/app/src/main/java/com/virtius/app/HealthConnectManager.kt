package com.virtius.app

import android.content.Context
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.permission.HealthPermission
import androidx.health.connect.client.records.ExerciseSessionRecord
import androidx.health.connect.client.records.HeartRateRecord
import androidx.health.connect.client.records.HeightRecord
import androidx.health.connect.client.records.RestingHeartRateRecord
import androidx.health.connect.client.records.SleepSessionRecord
import androidx.health.connect.client.records.StepsRecord
import androidx.health.connect.client.records.WeightRecord
import androidx.health.connect.client.request.AggregateRequest
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.time.TimeRangeFilter
import org.json.JSONObject
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter

class HealthConnectManager(private val context: Context) {

    val requiredPermissions: Set<String> = setOf(
        HealthPermission.getReadPermission(StepsRecord::class),
        HealthPermission.getReadPermission(SleepSessionRecord::class),
        HealthPermission.getReadPermission(HeartRateRecord::class),
        HealthPermission.getReadPermission(RestingHeartRateRecord::class),
        HealthPermission.getReadPermission(WeightRecord::class),
        HealthPermission.getReadPermission(HeightRecord::class),
        HealthPermission.getReadPermission(ExerciseSessionRecord::class)
    )

    fun availabilityStatus(): Int = HealthConnectClient.getSdkStatus(context)

    fun isAvailable(): Boolean = availabilityStatus() == HealthConnectClient.SDK_AVAILABLE

    private fun getClientOrNull(): HealthConnectClient? {
        return if (isAvailable()) {
            runCatching { HealthConnectClient.getOrCreate(context) }.getOrNull()
        } else {
            null
        }
    }

    suspend fun hasGrantedPermissions(): Boolean {
        val client = getClientOrNull() ?: return false
        return runCatching {
            val granted = client.permissionController.getGrantedPermissions()
            granted.containsAll(requiredPermissions)
        }.getOrDefault(false)
    }

    suspend fun readTodayMetrics(): JSONObject {
        val client = getClientOrNull()
            ?: return JSONObject().put("ok", false).put("available", false).put("connected", false)

        val granted = runCatching { client.permissionController.getGrantedPermissions() }
            .getOrDefault(emptySet())
        if (granted.isEmpty()) {
            return JSONObject().put("ok", true).put("available", true).put("connected", false)
        }

        val zone = ZoneId.systemDefault()
        val now = Instant.now()
        val startOfDay = LocalDate.now(zone).atStartOfDay(zone).toInstant()
        val last24h = now.minus(Duration.ofHours(24))
        val last7d = now.minus(Duration.ofDays(7))
        val last90d = now.minus(Duration.ofDays(90))

        var steps = 0L
        var sleepHours = 0.0
        var sleepBedtime = ""
        var hrBpm = 0L
        var hrWeekAvg = 0L
        var weightKg = 0.0
        var heightCm = 0.0

        // Passos do dia (agregação oficial evita contagem dupla de fontes)
        if (granted.contains(HealthPermission.getReadPermission(StepsRecord::class))) {
            runCatching {
                val agg = client.aggregate(
                    AggregateRequest(
                        metrics = setOf(StepsRecord.COUNT_TOTAL),
                        timeRangeFilter = TimeRangeFilter.between(startOfDay, now)
                    )
                )
                steps = agg[StepsRecord.COUNT_TOTAL] ?: 0L
            }
        }

        // Última sessão de sono (últimas 36h)
        if (granted.contains(HealthPermission.getReadPermission(SleepSessionRecord::class))) {
            runCatching {
                val sleepRes = client.readRecords(
                    ReadRecordsRequest(
                        recordType = SleepSessionRecord::class,
                        timeRangeFilter = TimeRangeFilter.between(now.minus(Duration.ofHours(36)), now)
                    )
                )
                val latest = sleepRes.records.maxByOrNull { it.endTime }
                if (latest != null) {
                    val mins = Duration.between(latest.startTime, latest.endTime).toMinutes()
                    sleepHours = (mins / 60.0)
                    sleepBedtime = latest.startTime.atZone(zone).format(DateTimeFormatter.ofPattern("HH:mm"))
                }
            }
        }

        // Frequência cardíaca de repouso ou amostras recentes
        if (granted.contains(HealthPermission.getReadPermission(RestingHeartRateRecord::class))) {
            runCatching {
                val rhr = client.readRecords(
                    ReadRecordsRequest(
                        recordType = RestingHeartRateRecord::class,
                        timeRangeFilter = TimeRangeFilter.between(last7d, now)
                    )
                ).records
                if (rhr.isNotEmpty()) {
                    hrBpm = rhr.maxByOrNull { it.time }?.beatsPerMinute ?: 0L
                    hrWeekAvg = rhr.map { it.beatsPerMinute }.average().toLong()
                }
            }
        }
        if (hrBpm == 0L && granted.contains(HealthPermission.getReadPermission(HeartRateRecord::class))) {
            runCatching {
                val hr = client.readRecords(
                    ReadRecordsRequest(
                        recordType = HeartRateRecord::class,
                        timeRangeFilter = TimeRangeFilter.between(last24h, now)
                    )
                ).records
                val samples = hr.flatMap { it.samples }
                if (samples.isNotEmpty()) {
                    hrBpm = samples.maxByOrNull { it.time }?.beatsPerMinute ?: 0L
                    hrWeekAvg = samples.map { it.beatsPerMinute }.average().toLong()
                }
            }
        }

        // Último peso registrado
        if (granted.contains(HealthPermission.getReadPermission(WeightRecord::class))) {
            runCatching {
                val weights = client.readRecords(
                    ReadRecordsRequest(
                        recordType = WeightRecord::class,
                        timeRangeFilter = TimeRangeFilter.between(last90d, now)
                    )
                ).records
                weightKg = weights.maxByOrNull { it.time }?.weight?.inKilograms ?: 0.0
            }
        }

        // Última altura registrada
        if (granted.contains(HealthPermission.getReadPermission(HeightRecord::class))) {
            runCatching {
                val heights = client.readRecords(
                    ReadRecordsRequest(
                        recordType = HeightRecord::class,
                        timeRangeFilter = TimeRangeFilter.between(last90d, now)
                    )
                ).records
                heightCm = (heights.maxByOrNull { it.time }?.height?.inMeters ?: 0.0) * 100.0
            }
        }

        // Recuperação estimada apenas quando há sono ou FC real
        val recoveryPct = when {
            sleepHours > 0.0 -> ((sleepHours / 8.0) * 100.0).toInt().coerceIn(25, 100)
            hrBpm > 0L -> (110 - (hrBpm - 50).toInt()).coerceIn(40, 95)
            else -> 0
        }

        val metrics = JSONObject().apply {
            put("steps", steps)
            put("sleepHours", sleepHours)
            put("sleepBedtime", sleepBedtime)
            put("heartRateBpm", hrBpm)
            put("heartRateWeekAvg", hrWeekAvg)
            put("weightKg", weightKg)
            put("heightCm", heightCm)
            put("recoveryPct", recoveryPct)
        }
        return JSONObject().apply {
            put("ok", true)
            put("available", true)
            put("connected", true)
            put("metrics", metrics)
        }
    }
}
