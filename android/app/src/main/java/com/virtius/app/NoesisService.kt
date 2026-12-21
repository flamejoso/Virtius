package com.virtius.app

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import com.google.firebase.Firebase
import com.google.firebase.ai.ai
import com.google.firebase.ai.type.GenerativeBackend
import com.google.firebase.ai.type.content
import com.google.firebase.ai.type.generationConfig
import com.google.firebase.auth.FirebaseAuth
import com.google.firebase.firestore.FieldValue
import com.google.firebase.firestore.FirebaseFirestore
import com.google.firebase.functions.FirebaseFunctions
import com.google.firebase.remoteconfig.FirebaseRemoteConfig
import kotlinx.coroutines.tasks.await
import kotlinx.coroutines.withTimeout
import org.json.JSONObject
import java.util.concurrent.TimeUnit

/**
 * NOESIS online:
 * - Zero chaves de API no app ou repositório.
 * - Caminho padrão gratuito (Firebase Spark): Firebase AI Logic (Gemini Developer API) + App Check.
 * - Caminho opcional com controle de servidor (Firebase Blaze): Cloud Function chamável `noesisChat`.
 * - Trava obrigatória: 1 avaliação da IA por 24h por usuário, validada por timestamp do servidor no Firestore.
 * - Erro honesto quando offline, não configurado ou indisponível (nunca finge IA).
 */
class NoesisService(private val context: Context) {

    companion object {
        private const val COOLDOWN_MS = 24L * 60L * 60L * 1000L
        private const val REQUEST_TIMEOUT_MS = 35_000L
        // Migracao 2026-12-21: carimbo anterior a correcao e ignorado (so o carimbo).
        private const val QUOTA_RESET_CUTOFF_MS = 1797824400000L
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

    suspend fun getQuotaStatus(): JSONObject {
        if (!VirtiusApplication.isFirebaseReady) {
            return JSONObject().put("ok", false).put("available", false)
        }
        val uid = FirebaseAuth.getInstance().currentUser?.uid
            ?: return JSONObject().put("ok", false).put("available", false)
        return try {
            val snap = FirebaseFirestore.getInstance()
                .collection("users").document(uid)
                .collection("aiQuota").document("daily")
                .get().await()
            if (!snap.exists()) {
                JSONObject().put("ok", true).put("available", true)
            } else {
                val ts = snap.getTimestamp("lastUsedAt")?.toDate()?.time ?: 0L
                val elapsed = System.currentTimeMillis() - ts
                if (ts < QUOTA_RESET_CUTOFF_MS || elapsed >= COOLDOWN_MS) {
                    JSONObject().put("ok", true).put("available", true).put("lastUsedAtMs", ts)
                } else {
                    JSONObject().apply {
                        put("ok", true)
                        put("available", false)
                        put("lastUsedAtMs", ts)
                        put("retryAfterText", formatRemaining(COOLDOWN_MS - elapsed))
                    }
                }
            }
        } catch (_: Exception) {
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
        if (!VirtiusApplication.isFirebaseReady) {
            return JSONObject().apply {
                put("ok", false)
                put("code", "NOT_CONFIGURED")
                put("error", "Firebase ainda não configurado neste build. Adicione google-services.json e ative o Firebase AI Logic.")
            }
        }
        val user = FirebaseAuth.getInstance().currentUser
            ?: return JSONObject().apply {
                put("ok", false)
                put("code", "AUTH_REQUIRED")
                put("error", "Faça login com e-mail ou Google para usar a noos online.")
            }

        val rc = FirebaseRemoteConfig.getInstance()
        val backendMode = rc.getString("noesis_backend").ifBlank { BuildConfig.NOESIS_BACKEND_MODE }.ifBlank { "ai_logic" }
        val modelName = rc.getString("noesis_model").ifBlank { BuildConfig.NOESIS_DEFAULT_MODEL }.ifBlank { "gemini-2.5-flash" }

        return if (backendMode.equals("cloud_function", ignoreCase = true)) {
            callCloudFunction(prompt, contextJson)
        } else {
            callFirebaseAiLogic(user.uid, prompt, contextJson, modelName)
        }
    }

    private suspend fun callCloudFunction(prompt: String, contextJson: JSONObject): JSONObject {
        return try {
            val payload = hashMapOf(
                "prompt" to prompt.take(1200),
                "context" to jsonToMap(contextJson)
            )
            val result = withTimeout(REQUEST_TIMEOUT_MS) {
                FirebaseFunctions.getInstance(BuildConfig.NOESIS_FUNCTION_REGION)
                    .getHttpsCallable("noesisChat")
                    .call(payload)
                    .await()
            }
            val dataMap = result.getData() as? Map<*, *>
                ?: return JSONObject().put("ok", false).put("code", "UNAVAILABLE")
                    .put("error", "Resposta vazia do servidor da noos.")
            val out = anyToJson(dataMap) as? JSONObject
                ?: JSONObject().put("ok", false).put("error", "Resposta inválida do servidor.")
            if (!out.has("ok")) out.put("ok", true)
            out
        } catch (e: Exception) {
            val msg = e.message ?: ""
            when {
                msg.contains("RESOURCE_EXHAUSTED", true) || msg.contains("24h", true) -> JSONObject().apply {
                    put("ok", false)
                    put("code", "QUOTA_24H")
                    put("error", msg.ifBlank { "Você já usou sua avaliação da noos nas últimas 24h." })
                }
                msg.contains("UNAUTHENTICATED", true) -> JSONObject().apply {
                    put("ok", false)
                    put("code", "AUTH_REQUIRED")
                    put("error", "Sessão expirada. Entre novamente na sua conta.")
                }
                else -> JSONObject().apply {
                    put("ok", false)
                    put("code", "UNAVAILABLE")
                    put("error", "Não foi possível conectar ao servidor da noos agora. Tente novamente em instantes.")
                }
            }
        }
    }

    // Avaliacao/plano gastam a cota de 24h; conversa comum (ex.: "oi") nao.

    private fun isEvaluationPrompt(prompt: String): Boolean {

        val p = prompt.lowercase()

        val keywords = listOf("avalia", "plano", "periodiza", "ficha", "monta", "monte", "gera", "gere", "cria", "crie", "novo treino", "treino novo", "quero um treino", "preciso de um treino", "ajusta", "ajuste", "slot")

        return keywords.any { p.contains(it) }

    }

    

    private suspend fun callFirebaseAiLogic(
        uid: String,
        prompt: String,
        contextJson: JSONObject,
        modelName: String
    ): JSONObject {
        val db = FirebaseFirestore.getInstance()
        val quotaRef = db.collection("users").document(uid).collection("aiQuota").document("daily")

        val isEvaluation = isEvaluationPrompt(prompt)

        // 1. Chat livre (ex.: "oi") nao gasta a avaliacao; trava de 24h so para avaliacao/plano
        val quotaSnap = if (!isEvaluation) null else try {
            quotaRef.get().await()
        } catch (e: Exception) {
            return JSONObject().apply {
                put("ok", false)
                put("code", "UNAVAILABLE")
                put("error", "Não consegui verificar seu limite diário no Firestore. Verifique a conexão e as regras.")
            }
        }
        val currentCount = quotaSnap?.getLong("count") ?: 0L
        if (quotaSnap != null && quotaSnap.exists()) {
            val lastMs = quotaSnap.getTimestamp("lastUsedAt")?.toDate()?.time ?: 0L
            val elapsed = System.currentTimeMillis() - lastMs
            if (isEvaluation && lastMs >= QUOTA_RESET_CUTOFF_MS && elapsed < COOLDOWN_MS) {
                return JSONObject().apply {
                    put("ok", false)
                    put("code", "QUOTA_24H")
                    put("error", "Você já usou sua avaliação da noos nas últimas 24h.")
                    put("retryAfterText", formatRemaining(COOLDOWN_MS - elapsed))
                }
            }
        }

        // 2. Cota so e consumida DEPOIS de resposta com sucesso (ver abaixo); erro/rede nao consome.         // 3. Chama Firebase AI Logic (Gemini Developer API protegida por App Check)
        return try {
            val systemPrompt = """
                Você é NOESIS, a treinadora de IA do app VIRTIUS. Responda SEMPRE em português do Brasil, de forma direta, acolhedora e segura.
                Respeite estritamente limitações/lesões do usuário (joelho, coluna/escoliose, ombro, punho) e nunca substitua avaliação médica.
                Nunca invente dados de login ou mencione chaves/tokens.
                Retorne EXCLUSIVAMENTE um JSON válido (sem markdown, sem ```json) com esta estrutura:
                {
                  "title": "título curto (até 40 caracteres)",
                  "subtitle": "subtítulo curto (até 60 caracteres)",
                  "reply": "resposta clara e objetiva (até 500 caracteres)",
                  "action": "create_plan | adjust_load | advice",
                  "plan": null ou {
                    "title": "nome curto do slot (ex: Viagem, Casa, Hipertrofia, até 20 chars)",
                    "kind": "extra" ou "calistenia",
                    "badge": "etiqueta curta (ex: Viagem, Casa, NOESIS)",
                    "context": "resumo curto (ex: sem equipamentos · quarto/hotel)",
                    "levelLabel": "Iniciante | Intermediário | Veterano",
                    "rest": 60,
                    "adaptNote": "nota opcional sobre adaptações para limitações",
                    "days": [
                      {
                        "sub": "foco do dia (ex: Corpo todo no hotel)",
                        "ex": [
                          { "name": "Nome do exercício em PT-BR", "sets": 3, "repMin": 10, "repMax": 15 }
                        ]
                      }
                    ]
                  }
                }
                Preencha "plan" sempre que o usuário pedir para montar, criar ou gerar um treino/plano/slot (2 a 5 dias, 4 a 6 exercícios por dia). Para calistenia iniciante em casa, use exercícios sem equipamentos acessíveis.
            """.trimIndent()

            val model = Firebase.ai(backend = GenerativeBackend.googleAI()).generativeModel(
                modelName = modelName,
                generationConfig = generationConfig {
                    temperature = 0.6f
                    maxOutputTokens = 2048
                    responseMimeType = "application/json"
                },
                systemInstruction = content { text(systemPrompt) }
            )

            val userMessage = "Contexto do usuário (apenas dados de treino/perfil): $contextJson\n\nPedido do usuário: ${prompt.take(1200)}"
            val response = withTimeout(REQUEST_TIMEOUT_MS) {
                model.generateContent(userMessage)
            }
            val rawText = response.text?.trim().orEmpty()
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
            parsed.put("model", modelName)
            if (isEvaluation) {
                try {
                    quotaRef.set(mapOf("lastUsedAt" to FieldValue.serverTimestamp(), "count" to currentCount + 1, "lastModel" to modelName)).await()
                    parsed.put("quotaMessage", "Avaliação de hoje registrada (limite: 1 avaliação a cada 24h).")
                } catch (e: Exception) {
                    parsed.put("quotaMessage", "Avaliação concluída.")
                }
            }
            parsed
        } catch (e: Exception) {
            val detail = e.message.orEmpty(); val shortDetail = if (detail.contains("400") || detail.contains("JsonDecoding", true) || detail.contains("Unexpected JSON", true)) "o servidor de IA recusou a requisição (erro 400)" else detail.replace(Regex("<[^>]*>"), " ").split(" ", "
", "	", "
").filter { it.isNotBlank() }.joinToString(" ").take(140)
            val friendly = when {
                detail.contains("App Check", true) || detail.contains("403") ->
                    "App Check recusou a requisição. Confira o token de debug ou SHA no console do Firebase."
                detail.contains("PERMISSION_DENIED", true) ->
                    "Firebase AI Logic não está ativado neste projeto Firebase. Ative em AI > Firebase AI Logic."
                detail.contains("404") || detail.contains("NOT_FOUND", true) -> "Modelo de IA não encontrado (" + modelName + "). Detalhe: " + shortDetail.ifBlank { e.javaClass.simpleName }
                detail.contains("429") || detail.contains("quota", true) ->
                    "Limite temporário da API Gemini atingido. Tente novamente mais tarde."
                else ->
                    "A noos está indisponível agora (modelo " + modelName + "). Detalhe: " + shortDetail.ifBlank { e.javaClass.simpleName }
            }
            JSONObject().apply {
                put("ok", false)
                put("code", "UNAVAILABLE")
                put("error", friendly)
            }
        }
    }

    private fun jsonToMap(obj: JSONObject): Map<String, Any?> {
        val out = mutableMapOf<String, Any?>()
        val keys = obj.keys()
        while (keys.hasNext()) {
            val k = keys.next()
            val v = obj.opt(k)
            out[k] = when (v) {
                is JSONObject -> jsonToMap(v)
                is org.json.JSONArray -> (0 until v.length()).map { i ->
                    val item = v.opt(i)
                    if (item is JSONObject) jsonToMap(item) else item
                }
                JSONObject.NULL -> null
                else -> v
            }
        }
        return out
    }

    private fun anyToJson(value: Any?): Any? = when (value) {
        null -> JSONObject.NULL
        is Map<*, *> -> JSONObject().apply {
            value.forEach { (k, v) -> if (k != null) put(k.toString(), anyToJson(v)) }
        }
        is List<*> -> org.json.JSONArray().apply {
            value.forEach { item -> put(anyToJson(item)) }
        }
        else -> value
    }
}
