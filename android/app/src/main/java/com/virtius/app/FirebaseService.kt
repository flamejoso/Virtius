package com.virtius.app

import android.util.Base64
import com.google.firebase.auth.FirebaseAuth
import com.google.firebase.auth.EmailAuthProvider
import com.google.firebase.auth.FirebaseAuthRecentLoginRequiredException
import com.google.firebase.auth.FirebaseAuthException
import com.google.firebase.auth.FirebaseUser
import com.google.firebase.auth.GoogleAuthProvider
import com.google.firebase.auth.UserProfileChangeRequest
import com.google.firebase.firestore.FieldValue
import com.google.firebase.firestore.FirebaseFirestore
import com.google.firebase.firestore.SetOptions
import com.google.firebase.storage.FirebaseStorage
import com.google.firebase.storage.StorageMetadata
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.tasks.await
import org.json.JSONArray
import org.json.JSONObject
import java.util.Collections

class FirebaseService {

    private val knownProfileUids = Collections.synchronizedSet(HashSet<String>())

    private fun ensureReady(): Boolean = VirtiusFirebase.isReady

    private fun notConfigured(action: String): JSONObject = JSONObject().apply {
        put("ok", false)
        put("code", "NOT_CONFIGURED")
        put(
            "error",
            "Firebase ainda não configurado neste build para $action. Adicione o google-services.json seguindo a lista de configurações."
        )
    }

    private fun friendlyAuthError(e: Exception): String {
        val code = (e as? FirebaseAuthException)?.errorCode ?: ""
        return when (code) {
            "ERROR_INVALID_EMAIL" -> "Confira o formato do e-mail digitado."
            "ERROR_WRONG_PASSWORD", "ERROR_INVALID_CREDENTIAL" -> "E-mail ou senha incorretos."
            "ERROR_USER_NOT_FOUND" -> "Não encontramos uma conta com esse e-mail."
            "ERROR_EMAIL_ALREADY_IN_USE" -> "Já existe uma conta VIRTIUS com esse e-mail."
            "ERROR_WEAK_PASSWORD" -> "Crie uma senha mais forte (pelo menos 6 caracteres)."
            "ERROR_TOO_MANY_REQUESTS" -> "Muitas tentativas seguidas. Aguarde alguns minutos e tente novamente."
            "ERROR_NETWORK_REQUEST_FAILED" -> "Sem conexão com a internet. Verifique sua rede."
            else -> "Não foi possível autenticar agora (${code.ifBlank { e.javaClass.simpleName }}). Tente novamente."
        }
    }

    private suspend fun buildUserJson(user: FirebaseUser): JSONObject {
        val db = VirtiusFirebase.firestore()
        val snap = try {
            db.collection("users").document(user.uid).get().await()
        } catch (_: Exception) {
            null
        }
        val onboardingDone = snap?.getBoolean("onboardingCompleted") == true
        val provider = if (user.providerData.any { it.providerId == GoogleAuthProvider.PROVIDER_ID }) {
            "google"
        } else {
            "email"
        }
        return JSONObject().apply {
            put("signedIn", true)
            put("uid", user.uid)
            put("email", user.email ?: "")
            put("displayName", snap?.getString("name") ?: user.displayName ?: "")
            put("photoUrl", snap?.getString("avatarUrl") ?: user.photoUrl?.toString() ?: "")
            put("provider", provider)
            put("onboardingCompleted", onboardingDone)
            put("firebaseConfigured", true)
        }
    }

    suspend fun getAuthState(): JSONObject {
        if (!ensureReady()) {
            return JSONObject().apply {
                put("signedIn", false)
                put("onboardingCompleted", false)
                put("firebaseConfigured", false)
            }
        }
        val user = VirtiusFirebase.auth().currentUser
            ?: return JSONObject().apply {
                put("signedIn", false)
                put("onboardingCompleted", false)
                put("firebaseConfigured", true)
            }
        return buildUserJson(user)
    }

    suspend fun signInWithEmail(email: String, password: String): JSONObject {
        if (!ensureReady()) return notConfigured("entrar com e-mail")
        return try {
            val res = VirtiusFirebase.auth().signInWithEmailAndPassword(email, password).await()
            val user = res.user ?: throw IllegalStateException("Usuário ausente")
            JSONObject().apply {
                put("ok", true)
                put("user", buildUserJson(user))
            }
        } catch (e: Exception) {
            JSONObject().apply {
                put("ok", false)
                put("error", friendlyAuthError(e))
            }
        }
    }

    suspend fun signUpWithEmail(email: String, password: String, name: String): JSONObject {
        if (!ensureReady()) return notConfigured("criar conta")
        return try {
            val res = VirtiusFirebase.auth().createUserWithEmailAndPassword(email, password).await()
            val user = res.user ?: throw IllegalStateException("Usuário ausente")
            if (name.isNotBlank()) {
                val update = UserProfileChangeRequest.Builder().setDisplayName(name).build()
                runCatching { user.updateProfile(update).await() }
            }
            JSONObject().apply {
                put("ok", true)
                put("user", buildUserJson(user))
            }
        } catch (e: Exception) {
            JSONObject().apply {
                put("ok", false)
                put("error", friendlyAuthError(e))
            }
        }
    }

    suspend fun signInWithGoogleIdToken(idToken: String): JSONObject {
        if (!ensureReady()) return notConfigured("entrar com Google")
        return try {
            val cred = GoogleAuthProvider.getCredential(idToken, null)
            val res = VirtiusFirebase.auth().signInWithCredential(cred).await()
            val user = res.user ?: throw IllegalStateException("Usuário Google ausente")
            JSONObject().apply {
                put("ok", true)
                put("user", buildUserJson(user))
            }
        } catch (e: Exception) {
            JSONObject().apply {
                put("ok", false)
                put("error", friendlyAuthError(e))
            }
        }
    }

    suspend fun sendPasswordReset(email: String): JSONObject {
        if (!ensureReady()) return notConfigured("recuperar senha")
        return try {
            VirtiusFirebase.auth().sendPasswordResetEmail(email).await()
            JSONObject().put("ok", true)
        } catch (e: Exception) {
            JSONObject().apply {
                put("ok", false)
                put("error", friendlyAuthError(e))
            }
        }
    }

    /**
   * Exclui a conta e todos os dados do usuário (Spark, sem Cloud Functions).
   * Reautentica se o Firebase exigir login recente; sem credencial e com login
   * antigo retorna code=REQUIRES_REAUTH sem apagar nada, para a interface pedir
   * a senha (e-mail) ou a confirmação da conta Google. Apaga Firestore e Storage
   * antes do usuário do Auth, pois depois não há permissão para apagar os dados.
   */
  suspend fun deleteAccount(password: String?, googleIdToken: String?): JSONObject {
      if (!ensureReady()) return notConfigured("excluir a conta")
      val user = VirtiusFirebase.auth().currentUser
          ?: return JSONObject().put("ok", false)
              .put("code", "NOT_SIGNED_IN")
              .put("error", "Não autenticado.")
      val providers = user.providerData.map { it.providerId }
      val isGoogle = providers.contains(GoogleAuthProvider.PROVIDER_ID)
      val isPassword = providers.contains(EmailAuthProvider.PROVIDER_ID)
      val provider = if (isGoogle && !isPassword) "google" else "password"
      val lastSignIn = user.metadata?.lastSignInTimestamp ?: 0L
      val recentLogin = System.currentTimeMillis() - lastSignIn < 5 * 60 * 1000L
      val hasCredential = !password.isNullOrEmpty() || !googleIdToken.isNullOrEmpty()
      if (!recentLogin && !hasCredential) {
          return JSONObject().put("ok", false)
              .put("code", "REQUIRES_REAUTH")
              .put("provider", provider)
              .put("error", "Confirme sua identidade para excluir a conta.")
      }
      return try {
          if (hasCredential) {
              val credential = if (!googleIdToken.isNullOrEmpty()) {
                  GoogleAuthProvider.getCredential(googleIdToken, null)
              } else {
                  EmailAuthProvider.getCredential(user.email ?: "", password ?: "")
              }
              user.reauthenticate(credential).await()
          }
          deleteUserData(user.uid)
          try {
              user.delete().await()
          } catch (e: FirebaseAuthRecentLoginRequiredException) {
              // Login recente expirou no meio do fluxo: a nova tentativa
              // com reautenticação é idempotente e conclui apagando o Auth.
              return JSONObject().put("ok", false)
                  .put("code", "REQUIRES_REAUTH")
                  .put("provider", provider)
                  .put("error", "Confirme sua identidade para concluir a exclusão.")
          }
          JSONObject().put("ok", true)
      } catch (e: Exception) {
          JSONObject().put("ok", false)
              .put("code", "DELETE_FAILED")
              .put("error", friendlyAuthError(e))
      }
  }

  /** Apaga users/{uid}, suas subcoleções conhecidas e o avatar. */
  private suspend fun deleteUserData(uid: String) {
      val firestore = VirtiusFirebase.firestore()
      val userRef = firestore.collection("users").document(uid)
      val batch = firestore.batch()
      // O Firestore não apaga subcoleções junto com o documento pai.
      listOf("plans" to "state", "history" to "state",
          "health" to "state", "aiQuota" to "daily").forEach { (col, doc) ->
          batch.delete(userRef.collection(col).document(doc))
      }
      batch.delete(userRef)
      batch.commit().await()
      try {
          FirebaseStorage.getInstance().reference
              .child("users/$uid/avatar.jpg").delete().await()
      } catch (_: Exception) {
          // Sem avatar ou sem Storage habilitado no plano Spark não deve impedir a exclusão da conta.
      }
  }

  fun signOut(): JSONObject {
        if (ensureReady()) {
            runCatching { VirtiusFirebase.auth().signOut() }
        }
        return JSONObject().put("ok", true)
    }

    suspend fun loadUserBundle(): JSONObject {
        if (!ensureReady()) return notConfigured("carregar dados")
        val uid = VirtiusFirebase.auth().currentUser?.uid
            ?: return JSONObject().put("ok", false).put("error", "Não autenticado.")
        return try {
            val db = VirtiusFirebase.firestore()
            val userRef = db.collection("users").document(uid)
            coroutineScope {
                val profileDeferred = async { userRef.get().await() }
                val plansDeferred = async { userRef.collection("plans").document("state").get().await() }
                val historyDeferred = async { userRef.collection("history").document("state").get().await() }
                val healthDeferred = async { userRef.collection("health").document("state").get().await() }

                val profileSnap = profileDeferred.await()
                val plansSnap = plansDeferred.await()
                val historySnap = historyDeferred.await()
                val healthSnap = healthDeferred.await()

                if (profileSnap.exists()) knownProfileUids.add(uid)

                JSONObject().apply {
                    put("ok", true)
                    if (profileSnap.exists()) put("profile", mapToJson(profileSnap.data))
                    if (plansSnap.exists()) put("plans", mapToJson(plansSnap.data))
                    if (historySnap.exists()) put("history", mapToJson(historySnap.data))
                    if (healthSnap.exists()) put("health", mapToJson(healthSnap.data))
                }
            }
        } catch (e: Exception) {
            JSONObject().put("ok", false).put("error", "Falha ao sincronizar seus dados.")
        }
    }

    suspend fun saveProfile(profileJson: JSONObject): JSONObject {
        if (!ensureReady()) return JSONObject().put("ok", false)
        val uid = VirtiusFirebase.auth().currentUser?.uid ?: return JSONObject().put("ok", false)
        return try {
            val data = hashMapOf<String, Any?>(
                "name" to profileJson.optString("name", "Atleta").take(80),
                "provider" to if (profileJson.optString("provider") == "google") "google" else "email",
                "onboardingCompleted" to profileJson.optBoolean("onboardingCompleted", true),
                "updatedAt" to FieldValue.serverTimestamp()
            )
            val email = profileJson.optString("email", "").trim().take(160)
            if (email.isNotEmpty()) data["email"] = email

            if (!profileJson.isNull("age")) {
                val ageVal = profileJson.optDouble("age", Double.NaN)
                if (!ageVal.isNaN() && ageVal in 0.0..130.0) data["age"] = ageVal
            }
            val objective = profileJson.optString("objective", "").trim().take(60)
            if (objective.isNotEmpty()) data["objective"] = objective

            profileJson.optJSONArray("modalities")?.let { arr ->
                data["modalities"] = (0 until arr.length().coerceAtMost(5)).map { arr.optString(it).take(40) }
            }
            val level = profileJson.optString("level", "").trim().take(30)
            if (level.isNotEmpty()) data["level"] = level
            val levelLabel = profileJson.optString("levelLabel", "").trim().take(40)
            if (levelLabel.isNotEmpty()) data["levelLabel"] = levelLabel

            val weeklyGoal = profileJson.optInt("weeklyGoal", 3).coerceIn(1, 7)
            data["weeklyGoal"] = weeklyGoal
            val division = profileJson.optInt("division", 3).coerceIn(2, 5)
            data["division"] = division

            profileJson.optJSONObject("routineTimes")?.let { rt ->
                val map = hashMapOf<String, String>()
                listOf("training", "sleep", "wake").forEach { k ->
                    val v = rt.optString(k, "")
                    if (v.isNotEmpty()) map[k] = v.take(10)
                }
                if (map.isNotEmpty()) data["routineTimes"] = map
            }

            if (!profileJson.isNull("weightKg")) {
                val w = profileJson.optDouble("weightKg", Double.NaN)
                if (!w.isNaN() && w > 0.0 && w <= 500.0) data["weightKg"] = w
            } else {
                data["weightKg"] = null
            }
            if (!profileJson.isNull("heightCm")) {
                val h = profileJson.optDouble("heightCm", Double.NaN)
                if (!h.isNaN() && h > 0.0 && h <= 300.0) data["heightCm"] = h
            } else {
                data["heightCm"] = null
            }
            if (!profileJson.isNull("goalWeightKg")) {
                val g = profileJson.optDouble("goalWeightKg", Double.NaN)
                if (!g.isNaN() && g > 0.0 && g <= 500.0) data["goalWeightKg"] = g
            } else {
                data["goalWeightKg"] = null
            }

            profileJson.optJSONArray("limits")?.let { arr ->
                data["limits"] = (0 until arr.length().coerceAtMost(10)).map { arr.optString(it).take(80) }
            }
            data["limitText"] = profileJson.optString("limitText", "").take(100)

            val avatarUrl = profileJson.optString("avatarUrl", "").trim().take(1024)
            if (avatarUrl.startsWith("https://") || avatarUrl.startsWith("http://")) {
                data["avatarUrl"] = avatarUrl
            } else {
                data["avatarUrl"] = null
            }

            profileJson.optJSONObject("uiPrefs")?.let { prefs ->
                val map = hashMapOf<String, Boolean>()
                val keys = prefs.keys()
                var count = 0
                while (keys.hasNext() && count < 25) {
                    val k = keys.next()
                    map[k] = prefs.optBoolean(k, true)
                    count++
                }
                data["uiPrefs"] = map
            }

            val ref = VirtiusFirebase.firestore().collection("users").document(uid)
            if (!knownProfileUids.contains(uid)) {
                val existing = runCatching { ref.get().await() }.getOrNull()
                if (existing == null || !existing.exists()) {
                    data["createdAt"] = FieldValue.serverTimestamp()
                }
                knownProfileUids.add(uid)
            }
            ref.set(data, SetOptions.merge()).await()
            JSONObject().put("ok", true)
        } catch (e: Exception) {
            JSONObject().put("ok", false).put("error", e.javaClass.simpleName)
        }
    }

    suspend fun savePlans(payload: String, slotsCount: Int): JSONObject {
        if (!ensureReady()) return JSONObject().put("ok", false)
        val uid = VirtiusFirebase.auth().currentUser?.uid ?: return JSONObject().put("ok", false)
        return try {
            val data = hashMapOf(
                "payload" to payload.take(200_000),
                "slotsCount" to slotsCount.coerceIn(1, 10),
                "updatedAt" to FieldValue.serverTimestamp()
            )
            VirtiusFirebase.firestore()
                .collection("users").document(uid)
                .collection("plans").document("state")
                .set(data)
                .await()
            JSONObject().put("ok", true)
        } catch (e: Exception) {
            JSONObject().put("ok", false)
        }
    }

    suspend fun saveHistory(logsJson: String, feelingsJson: String): JSONObject {
        if (!ensureReady()) return JSONObject().put("ok", false)
        val uid = VirtiusFirebase.auth().currentUser?.uid ?: return JSONObject().put("ok", false)
        return try {
            val data = hashMapOf(
                "logsJson" to logsJson.take(200_000),
                "feelingsJson" to feelingsJson.take(100_000),
                "updatedAt" to FieldValue.serverTimestamp()
            )
            VirtiusFirebase.firestore()
                .collection("users").document(uid)
                .collection("history").document("state")
                .set(data)
                .await()
            JSONObject().put("ok", true)
        } catch (e: Exception) {
            JSONObject().put("ok", false)
        }
    }

    suspend fun saveHealth(payload: String): JSONObject {
        if (!ensureReady()) return JSONObject().put("ok", false)
        val uid = VirtiusFirebase.auth().currentUser?.uid ?: return JSONObject().put("ok", false)
        return try {
            val data = hashMapOf(
                "payload" to payload.take(100_000),
                "updatedAt" to FieldValue.serverTimestamp()
            )
            VirtiusFirebase.firestore()
                .collection("users").document(uid)
                .collection("health").document("state")
                .set(data)
                .await()
            JSONObject().put("ok", true)
        } catch (e: Exception) {
            JSONObject().put("ok", false)
        }
    }

    suspend fun uploadAvatar(dataUrl: String): JSONObject {
        if (!ensureReady()) return JSONObject().put("ok", false)
        val uid = VirtiusFirebase.auth().currentUser?.uid ?: return JSONObject().put("ok", false)
        return try {
            val base64Part = dataUrl.substringAfter("base64,", "")
            if (base64Part.isBlank()) return JSONObject().put("ok", false).put("error", "Imagem inválida.")
            val bytes = Base64.decode(base64Part, Base64.DEFAULT)
            val storageRef = FirebaseStorage.getInstance().reference.child("users/$uid/avatar.jpg")
            val metadata = StorageMetadata.Builder().setContentType("image/jpeg").build()
            storageRef.putBytes(bytes, metadata).await()
            val url = storageRef.downloadUrl.await().toString()
            JSONObject().put("ok", true).put("avatarUrl", url)
        } catch (e: Exception) {
            JSONObject().put("ok", false).put("error", "Não foi possível salvar a foto na nuvem agora.")
        }
    }

    suspend fun deleteAvatar(): JSONObject {
        if (!ensureReady()) return JSONObject().put("ok", false)
        val uid = VirtiusFirebase.auth().currentUser?.uid ?: return JSONObject().put("ok", false)
        runCatching {
            FirebaseStorage.getInstance().reference.child("users/$uid/avatar.jpg").delete().await()
        }
        return JSONObject().put("ok", true)
    }

    private fun mapToJson(map: Map<String, Any>?): JSONObject {
        val obj = JSONObject()
        if (map == null) return obj
        for ((k, v) in map) {
            when (v) {
                null -> obj.put(k, JSONObject.NULL)
                is Map<*, *> -> {
                    @Suppress("UNCHECKED_CAST")
                    obj.put(k, mapToJson(v as? Map<String, Any>))
                }
                is List<*> -> {
                    val arr = JSONArray()
                    v.forEach { item -> arr.put(item) }
                    obj.put(k, arr)
                }
                is com.google.firebase.Timestamp -> obj.put(k, v.toDate().time)
                else -> obj.put(k, v)
            }
        }
        return obj
    }
}
