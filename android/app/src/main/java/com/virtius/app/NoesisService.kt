package com.virtius.app

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.util.Log
import com.google.firebase.ai.type.QuotaExceededException
import com.google.firebase.ai.type.RequestTimeoutException
import com.google.firebase.ai.type.ServerException
import com.google.firebase.firestore.FieldValue
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.TimeoutCancellationException
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.tasks.await
import kotlinx.coroutines.withTimeout
import org.json.JSONObject
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.util.concurrent.TimeUnit

/**
 * noos (NOESIS) online — 100% Firebase Spark (sem Blaze / sem Cloud Functions / sem chave de API no app):
 * - Usa Firebase AI Logic (Gemini Developer API) + App Check.
 * - Limite diário: 3 avaliações da IA por dia civil no fuso horário da região do usuário
 *   (`ZoneId.systemDefault()`), validado no servidor pelas regras do Firestore (`users/{uid}/aiQuota/daily`).
 * - Conversa comum (ex.: "oi", dúvidas rápidas) não consome avaliação diária.
 * - Erro honesto quando offline, não configurado ou indisponível (nunca finge IA).
 */
class NoesisService(private val context: Context) {

    companion object {
        private const val TAG = "NoesisService"
        private const val DAILY_EVALUATION_LIMIT = VirtiusFirebase.DAILY_EVALUATION_LIMIT
        private const val FALLBACK_MODEL = VirtiusFirebase.DEFAULT_NOOS_MODEL
        private const val PRIMARY_TIMEOUT_MS = 25_000L
        private const val FALLBACK_TIMEOUT_MS = 35_000L

        private val TRANSIENT_HTTP_STATUS_REGEX = Regex("\\b(?:429|503|504)\\b")
        private val NON_TRANSIENT_HTTP_STATUS_REGEX = Regex("\\b(?:400|401|403)\\b")
        private val TRANSIENT_SERVER_ERROR_PHRASES = listOf(
            "unavailable",
            "overloaded",
            "high demand",
            "resource exhausted",
            "resource_exhausted",
            "quota",
            "rate limit",
            "too many requests",
            "deadline exceeded",
        )
    }

    private data class LocalQuotaWindow(
        val dayKey: String,
        val tzId: String,
        val tzOffsetMinutes: Int,
        val msUntilReset: Long
    )

    private fun currentLocalQuotaWindow(): LocalQuotaWindow {
        val zone = ZoneId.systemDefault()
        val now = Instant.now()
        val today = LocalDate.now(zone)
        val tzOffsetMinutes = (zone.rules.getOffset(now).totalSeconds / 60).coerceIn(-720, 840)
        val nextMidnight = today.plusDays(1).atStartOfDay(zone).toInstant()
        val msUntilReset = Duration.between(now, nextMidnight).toMillis().coerceAtLeast(60_000L)
        return LocalQuotaWindow(
            dayKey = today.toString(),
            tzId = zone.id.take(64),
            tzOffsetMinutes = tzOffsetMinutes,
            msUntilReset = msUntilReset
        )
    }

    private fun isOnline(): Boolean {
        val cm = context.getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager ?: return false
        val net = cm.activeNetwork ?: return false
        val caps = cm.getNetworkCapabilities(net) ?: return false
        return caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
    }

    private fun formatRemaining(ms: Long): String {
        val safeMs = ms.coerceAtLeast(60_000L)
        val hours = TimeUnit.MILLISECONDS.toHours(safeMs)
        val mins = TimeUnit.MILLISECONDS.toMinutes(safeMs) % 60
        return when {
            hours > 0 && mins > 0 -> "${hours}h ${mins}min"
            hours > 0 -> "${hours}h"
            else -> "${mins}min"
        }
    }

    private fun createModel(modelName: String, systemPrompt: String) =
        VirtiusFirebase.getOrCreateNoosModel(modelName, systemPrompt)

    private fun isTransientAiFailure(e: Exception): Boolean {
        if (e is RequestTimeoutException || e is QuotaExceededException) return true
        if (e is ServerException) {
            val message = e.message.orEmpty().lowercase()
            if ("app check" in message || NON_TRANSIENT_HTTP_STATUS_REGEX.containsMatchIn(message)) {
                return false
            }
            return TRANSIENT_HTTP_STATUS_REGEX.containsMatchIn(message) ||
                TRANSIENT_SERVER_ERROR_PHRASES.any { phrase -> phrase in message }
        }
        return false
    }

    suspend fun getQuotaStatus(): JSONObject {
        val window = currentLocalQuotaWindow()
        if (!VirtiusFirebase.isReady) {
            return JSONObject().apply {
                put("ok", false)
                put("available", false)
                put("usedToday", 0)
                put("dailyLimit", DAILY_EVALUATION_LIMIT)
                put("remaining", DAILY_EVALUATION_LIMIT)
                put("dayKey", window.dayKey)
                put("tzId", window.tzId)
            }
        }
        val uid = VirtiusFirebase.auth().currentUser?.uid
            ?: return JSONObject().apply {
                put("ok", false)
                put("available", false)
                put("usedToday", 0)
                put("dailyLimit", DAILY_EVALUATION_LIMIT)
                put("remaining", DAILY_EVALUATION_LIMIT)
                put("dayKey", window.dayKey)
                put("tzId", window.tzId)
            }
        return try {
            val snap = VirtiusFirebase.firestore()
                .collection("users").document(uid)
                .collection("aiQuota").document("daily")
                .get().await()
            val usedToday = if (snap.exists() && snap.getString("dayKey") == window.dayKey) {
                (snap.getLong("dailyCount") ?: 0L).coerceAtLeast(0L)
            } else {
                0L
            }
            val remaining = (DAILY_EVALUATION_LIMIT - usedToday).coerceAtLeast(0L)
            JSONObject().apply {
                put("ok", true)
                put("available", remaining > 0L)
                put("usedToday", usedToday)
                put("dailyLimit", DAILY_EVALUATION_LIMIT)
                put("remaining", remaining)
                put("dayKey", window.dayKey)
                put("tzId", window.tzId)
                if (remaining == 0L) {
                    put("retryAfterText", formatRemaining(window.msUntilReset))
                }
            }
        } catch (e: Exception) {
            Log.e(TAG, "Falha ao ler cota diária da noos", e)
            JSONObject().put("ok", false).put("available", false)
        }
    }

    suspend fun ask(prompt: String, contextJson: JSONObject): JSONObject {
        if (!isOnline()) {
            return JSONObject().apply {
                put("ok", false)
                put("code", "OFFLINE")
                put("error", "Sem conexão com a internet. Reconecte-se e tente novamente.")
            }
        }
        if (!VirtiusFirebase.isReady) {
            return JSONObject().apply {
                put("ok", false)
                put("code", "NOT_CONFIGURED")
                put("error", "Firebase ainda não configurado neste build. Adicione google-services.json e ative o Firebase AI Logic (plano Spark).")
            }
        }
        val user = VirtiusFirebase.auth().currentUser
            ?: return JSONObject().apply {
                put("ok", false)
                put("code", "AUTH_REQUIRED")
                put("error", "Faça login com e-mail ou Google para usar a noos online.")
            }

        val modelName = VirtiusFirebase.resolveNoosModel()

        return callFirebaseAiLogic(user.uid, prompt, contextJson, modelName)
    }

    // Avaliação/plano/ajuste gastam 1 das 3 avaliações diárias; conversa comum (ex.: "oi") não.
    private fun isEvaluationPrompt(prompt: String): Boolean {
        val p = prompt.lowercase()
        val keywords = listOf(
            "avalia", "plano", "periodiza", "ficha", "monta", "monte",
            "gera", "gere", "cria", "crie", "novo treino", "treino novo",
            "quero um treino", "preciso de um treino", "ajusta", "ajuste",
            "trocar", "troca", "carga", "slot", "cardio", "alongamento", "aquecimento"
        )
        return keywords.any { p.contains(it) }
    }

    private suspend fun callFirebaseAiLogic(
        uid: String,
        prompt: String,
        contextJson: JSONObject,
        modelName: String
    ): JSONObject {
        val db = VirtiusFirebase.firestore()
        val quotaRef = db.collection("users").document(uid).collection("aiQuota").document("daily")
        val window = currentLocalQuotaWindow()
        val isEvaluation = isEvaluationPrompt(prompt)

        // 1. Conversa livre não gasta avaliação; limite de 3 avaliações/dia no fuso local do usuário
        val quotaSnap = if (!isEvaluation) null else try {
            quotaRef.get().await()
        } catch (e: Exception) {
            Log.e(TAG, "Erro ao verificar cota diária no Firestore", e)
            return JSONObject().apply {
                put("ok", false)
                put("code", "UNAVAILABLE")
                put("error", "Não consegui verificar seu limite diário no Firestore. Verifique a conexão e as regras.")
            }
        }

        val currentTotalCount = quotaSnap?.getLong("count") ?: 0L
        val usedToday = if (quotaSnap != null && quotaSnap.exists() && quotaSnap.getString("dayKey") == window.dayKey) {
            (quotaSnap.getLong("dailyCount") ?: 0L).coerceAtLeast(0L)
        } else {
            0L
        }

        if (isEvaluation && usedToday >= DAILY_EVALUATION_LIMIT) {
            return JSONObject().apply {
                put("ok", false)
                put("code", "QUOTA_DAILY")
                put("usedToday", usedToday)
                put("dailyLimit", DAILY_EVALUATION_LIMIT)
                put("remaining", 0)
                put("dayKey", window.dayKey)
                put("tzId", window.tzId)
                put("retryAfterText", formatRemaining(window.msUntilReset))
                put(
                    "error",
                    "Você já usou suas $DAILY_EVALUATION_LIMIT avaliações diárias da noos hoje (${window.tzId})."
                )
            }
        }

        // 2. Chama Firebase AI Logic (Spark gratuito — Gemini Developer API protegida por App Check)
        val systemPrompt = """
            Você é a noos, a treinadora de IA do app VIRTIUS. Responda SEMPRE em português do Brasil, de forma direta, acolhedora e segura.
            Respeite estritamente limitações/lesões do usuário (joelho, coluna/escoliose, ombro, punho) e nunca substitua avaliação médica.
            Nunca invente dados de login ou mencione chaves/tokens.
            Regra importante ao pedir treino: quando o usuário pedir para montar, criar ou gerar um treino e ainda NÃO tiver dito se quer cardio ou alongamentos/aquecimentos, pergunte primeiro se ele quer incluir cardio (musculação: esteira, escada, elíptico ou bike; calistenia: cardio com o corpo) e alongamentos/aquecimentos simples (nesse caso retorne "plan": null e faça a pergunta curta e clara em "reply").
            Quando já tiver a preferência (ou o usuário confirmar/especificar), gere "plan" ordenando os exercícios de cada dia nesta ordem exata:
            1) Cardio (use "durationMin": 15, "sets": 1, "repMin": 15, "repMax": 15)
            2) Alongamentos/Aquecimentos (use "phase": "antes" ou "depois", "sets": 1, "repMin": 30, "repMax": 30)
            3) Exercícios principais de musculação ou calistenia.
            Retorne EXCLUSIVAMENTE um JSON válido (sem markdown, sem ```json) com esta estrutura:
            {
              "title": "título curto (até 40 caracteres)",
              "subtitle": "subtítulo curto (até 60 caracteres)",
              "reply": "resposta clara e objetiva (até 500 caracteres)",
              "action": "create_plan | adjust_load | advice",
              "plan": null ou {
                "title": "nome curto do plano (ex: Casa, Hipertrofia, até 20 chars)",
                "kind": "extra" ou "calistenia",
                "badge": "etiqueta curta (ex: Casa, noos)",
                "context": "resumo curto (ex: sem equipamentos · em casa)",
                "levelLabel": "Iniciante | Intermediário | Veterano",
                "rest": 60,
                "adaptNote": "nota opcional sobre adaptações para limitações",
                "days": [
                  {
                    "sub": "foco do dia (ex: Peito e tríceps)",
                    "ex": [
                      { "name": "Nome do exercício em PT-BR", "sets": 3, "repMin": 10, "repMax": 15, "durationMin": null, "phase": null }
                    ]
                  }
                ]
              }
            }
            Para calistenia em casa, use exercícios com o peso do corpo sem equipamentos.
        """.trimIndent()

        val userMessage = "Contexto do usuário (apenas dados de treino/perfil; data local ${window.dayKey}, fuso ${window.tzId}): $contextJson\n\nPedido do usuário: ${prompt.take(1200)}"

        return try {
            var activeModelName = modelName
            val rawText = try {
                withTimeout(PRIMARY_TIMEOUT_MS) {
                    val primary = createModel(modelName, systemPrompt)
                    val buffer = StringBuilder()
                    primary.generateContentStream(userMessage).collect { chunk ->
                        val delta = chunk.text
                        if (!delta.isNullOrEmpty()) buffer.append(delta)
                    }
                    buffer.toString().trim()
                }
            } catch (e: TimeoutCancellationException) {
                currentCoroutineContext().ensureActive()
                if (modelName.equals(FALLBACK_MODEL, ignoreCase = true)) throw e
                Log.w(TAG, "Modelo primário ($modelName) excedeu tempo; tentando fallback $FALLBACK_MODEL", e)
                activeModelName = FALLBACK_MODEL
                withTimeout(FALLBACK_TIMEOUT_MS) {
                    val fallback = createModel(FALLBACK_MODEL, systemPrompt)
                    val buffer = StringBuilder()
                    fallback.generateContentStream(userMessage).collect { chunk ->
                        val delta = chunk.text
                        if (!delta.isNullOrEmpty()) buffer.append(delta)
                    }
                    buffer.toString().trim()
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (modelName.equals(FALLBACK_MODEL, ignoreCase = true) || !isTransientAiFailure(e)) {
                    throw e
                }
                Log.w(TAG, "Erro transitório no modelo primário ($modelName); tentando fallback $FALLBACK_MODEL", e)
                activeModelName = FALLBACK_MODEL
                withTimeout(FALLBACK_TIMEOUT_MS) {
                    val fallback = createModel(FALLBACK_MODEL, systemPrompt)
                    val buffer = StringBuilder()
                    fallback.generateContentStream(userMessage).collect { chunk ->
                        val delta = chunk.text
                        if (!delta.isNullOrEmpty()) buffer.append(delta)
                    }
                    buffer.toString().trim()
                }
            }

            if (rawText.isBlank()) {
                return JSONObject().apply {
                    put("ok", false)
                    put("code", "UNAVAILABLE")
                    put("error", "A noos retornou resposta vazia. Tente novamente.")
                }
            }

            val cleanJson = rawText
                .removePrefix("```json")
                .removePrefix("```")
                .removeSuffix("```")
                .trim()
            val parsed = JSONObject(cleanJson)
            parsed.put("ok", true)
            parsed.put("model", activeModelName)

            // 3. Cota só é consumida DEPOIS de resposta com sucesso (erro/rede não consome)
            if (isEvaluation) {
                val newDailyCount = usedToday + 1L
                val remaining = (DAILY_EVALUATION_LIMIT - newDailyCount).coerceAtLeast(0L)
                try {
                    quotaRef.set(
                        mapOf(
                            "dayKey" to window.dayKey,
                            "dailyCount" to newDailyCount,
                            "count" to currentTotalCount + 1L,
                            "tzId" to window.tzId,
                            "tzOffsetMinutes" to window.tzOffsetMinutes,
                            "lastUsedAt" to FieldValue.serverTimestamp(),
                            "lastModel" to activeModelName.take(64)
                        )
                    ).await()
                    parsed.put("usedToday", newDailyCount)
                    parsed.put("dailyLimit", DAILY_EVALUATION_LIMIT)
                    parsed.put("remaining", remaining)
                    parsed.put("dayKey", window.dayKey)
                    parsed.put("tzId", window.tzId)
                    parsed.put(
                        "quotaMessage",
                        "Avaliação $newDailyCount de $DAILY_EVALUATION_LIMIT usada hoje (renova à meia-noite no seu fuso)."
                    )
                } catch (e: Exception) {
                    Log.w(TAG, "Resposta entregue, mas falhou ao registrar contador diário", e)
                    parsed.put("quotaMessage", "Avaliação concluída.")
                }
            }
            parsed
        } catch (e: TimeoutCancellationException) {
            Log.e(TAG, "Timeout na chamada da noos ($modelName)", e)
            JSONObject().apply {
                put("ok", false)
                put("code", "UNAVAILABLE")
                put("error", "A noos demorou demais para responder. Verifique sua conexão e tente novamente.")
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            Log.e(TAG, "Falha na chamada da noos ($modelName)", e)
            val detail = e.message.orEmpty()
            val shortDetail = if (detail.contains("400") || detail.contains("JsonDecoding", true) || detail.contains("Unexpected JSON", true)) {
                "o servidor de IA recusou a requisição (erro 400)"
            } else {
                detail.replace(Regex("<[^>]*>"), " ").split(" ").filter { it.isNotBlank() }.joinToString(" ").take(140)
            }
            val friendly = when {
                detail.contains("App Check", true) || detail.contains("403") ->
                    "App Check recusou a requisição. Confira o token de debug ou SHA no console do Firebase."
                detail.contains("PERMISSION_DENIED", true) ->
                    "Firebase AI Logic não está ativado neste projeto Firebase. Ative em AI > Firebase AI Logic (plano Spark)."
                detail.contains("404") || detail.contains("NOT_FOUND", true) ->
                    "Modelo de IA não encontrado ($modelName). Detalhe: ${shortDetail.ifBlank { e.javaClass.simpleName }}"
                detail.contains("429") || detail.contains("quota", true) ->
                    "Limite temporário da API Gemini atingido. Tente novamente em instantes."
                else ->
                    "A noos está indisponível agora (modelo $modelName). Detalhe: ${shortDetail.ifBlank { e.javaClass.simpleName }}"
            }
            JSONObject().apply {
                put("ok", false)
                put("code", "UNAVAILABLE")
                put("error", friendly)
            }
        }
    }
}
