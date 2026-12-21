package com.virtius.app

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.util.Log
import java.security.MessageDigest
import androidx.credentials.CredentialManager
import androidx.credentials.CustomCredential
import androidx.credentials.GetCredentialRequest
import androidx.credentials.exceptions.GetCredentialCancellationException
import com.google.android.libraries.identity.googleid.GetGoogleIdOption
import com.google.android.libraries.identity.googleid.GetSignInWithGoogleOption
import com.google.android.libraries.identity.googleid.GoogleIdTokenCredential
import com.google.firebase.Firebase
import com.google.firebase.FirebaseApp
import com.google.firebase.ai.GenerativeModel
import com.google.firebase.ai.ai
import com.google.firebase.ai.type.GenerativeBackend
import com.google.firebase.ai.type.ThinkingLevel
import com.google.firebase.ai.type.content
import com.google.firebase.ai.type.generationConfig
import com.google.firebase.ai.type.thinkingConfig
import com.google.firebase.appcheck.AppCheckProviderFactory
import com.google.firebase.appcheck.FirebaseAppCheck
import com.google.firebase.appcheck.playintegrity.PlayIntegrityAppCheckProviderFactory
import com.google.firebase.auth.FirebaseAuth
import com.google.firebase.firestore.FirebaseFirestore
import com.google.firebase.remoteconfig.FirebaseRemoteConfig
import com.google.firebase.remoteconfig.FirebaseRemoteConfigSettings
import org.json.JSONObject
import java.util.concurrent.ConcurrentHashMap

/**
 * Camada unificada Firebase do VIRTIUS (100% plano gratuito Spark — sem Blaze / sem custo / sem chaves expostas).
 * Centraliza Auth (Google Credential Manager + E-mail/senha), Firestore (banco nomeado no AI Studio ou
 * default no APK Antigravity/GitHub), App Check (Debug / Play Integrity) e IA noos (Firebase AI Logic).
 */
object VirtiusFirebase {

    private const val TAG = "VirtiusFirebase"
    private const val APP_CHECK_TAG = "VirtiusAppCheck"
    private const val DEBUG_TOKEN_EXTRA = "FIREBASE_APPCHECK_DEBUG_TOKEN"
    private const val DEBUG_STORE_PREFIX = "com.google.firebase.appcheck.debug.store."
    private const val DEBUG_SECRET_KEY = "com.google.firebase.appcheck.debug.DEBUG_SECRET"

    const val DEFAULT_NOOS_MODEL = "gemini-3.5-flash-lite"
    const val DAILY_EVALUATION_LIMIT = 3L

    @Volatile
    var isReady: Boolean = false
        private set

    @Volatile
    var isAppCheckReady: Boolean = false
        private set

    @Volatile
    private var remoteConfigInitialized: Boolean = false

    @Volatile
    private var appContextRef: Context? = null

    @Volatile
    private var cachedDbId: String? = null

    @Volatile
    private var cachedWebClientId: String? = null

    private val modelCache = ConcurrentHashMap<String, GenerativeModel>()

    @Volatile
    private var authDataInstance: FirebaseService? = null

    @Volatile
    private var noosInstance: NoesisService? = null

    fun authData(): FirebaseService {
        return authDataInstance ?: synchronized(this) {
            authDataInstance ?: FirebaseService().also { authDataInstance = it }
        }
    }

    fun noos(context: Context): NoesisService {
        val appCtx = context.applicationContext
        appContextRef = appCtx
        return noosInstance ?: synchronized(this) {
            noosInstance ?: NoesisService(appCtx).also { noosInstance = it }
        }
    }

    fun ensureInitialized(context: Context): Boolean {
        val appContext = context.applicationContext
        appContextRef = appContext
        if (isReady) return true
        return synchronized(this) {
            if (isReady) return@synchronized true
            try {
                val apps = FirebaseApp.getApps(appContext)
                val app = if (apps.isNotEmpty()) apps.first() else FirebaseApp.initializeApp(appContext)
                if (app == null) {
                    isReady = false
                    Log.i(TAG, "Firebase não configurado neste build (sem google-services.json). Modo local/teste ativo.")
                    false
                } else {
                    isReady = true
                    initRemoteConfigIfNeeded()
                    true
                }
            } catch (e: Exception) {
                isReady = false
                Log.w(TAG, "Firebase não inicializado: ${e.javaClass.simpleName}")
                false
            }
        }
    }

    fun configureAppCheck(context: Context, intent: Intent?) {
        if (!ensureInitialized(context)) return
        try {
            if (BuildConfig.DEBUG) {
                val debugToken = intent?.getStringExtra(DEBUG_TOKEN_EXTRA)
                if (!debugToken.isNullOrBlank()) {
                    val persistenceKey = FirebaseApp.getInstance().persistenceKey
                    val prefs = context.getSharedPreferences(
                        "$DEBUG_STORE_PREFIX$persistenceKey",
                        Context.MODE_PRIVATE
                    )
                    // commit() síncrono garante leitura imediata pelo DebugAppCheckProviderFactory
                    prefs.edit()
                        .putString(DEBUG_SECRET_KEY, debugToken)
                        .commit()
                    Log.d(APP_CHECK_TAG, "App Check debug token aplicado via Intent.")
                }
            }
            if (isAppCheckReady) return
            synchronized(this) {
                if (isAppCheckReady) return
                val appCheck = FirebaseAppCheck.getInstance()
                if (BuildConfig.DEBUG) {
                    try {
                        val debugFactoryClass = Class.forName(
                            "com.google.firebase.appcheck.debug.DebugAppCheckProviderFactory"
                        )
                        val factory = debugFactoryClass.getMethod("getInstance")
                            .invoke(null) as AppCheckProviderFactory
                        appCheck.installAppCheckProviderFactory(factory)
                        Log.i(APP_CHECK_TAG, "App Check (Debug) ativo.")
                    } catch (e: Exception) {
                        Log.w(APP_CHECK_TAG, "DebugAppCheckProviderFactory indisponível; usando Play Integrity.", e)
                        appCheck.installAppCheckProviderFactory(PlayIntegrityAppCheckProviderFactory.getInstance())
                    }
                } else {
                    appCheck.installAppCheckProviderFactory(PlayIntegrityAppCheckProviderFactory.getInstance())
                    Log.i(APP_CHECK_TAG, "App Check (Play Integrity) ativo.")
                }
                isAppCheckReady = true
            }
        } catch (e: Exception) {
            Log.e(APP_CHECK_TAG, "Falha ao configurar Firebase App Check", e)
        }
    }

    private fun initRemoteConfigIfNeeded() {
        if (remoteConfigInitialized) return
        remoteConfigInitialized = true
        try {
            val rc = FirebaseRemoteConfig.getInstance()
            val settings = FirebaseRemoteConfigSettings.Builder()
                .setMinimumFetchIntervalInSeconds(if (BuildConfig.DEBUG) 60 else 3600)
                .build()
            rc.setConfigSettingsAsync(settings)
            rc.setDefaultsAsync(
                mapOf(
                    "noesis_model" to BuildConfig.NOESIS_DEFAULT_MODEL,
                    "noesis_backend" to "ai_logic",
                    "noesis_daily_limit" to DAILY_EVALUATION_LIMIT
                )
            )
            rc.fetchAndActivate()
        } catch (e: Exception) {
            Log.w(TAG, "Remote Config indisponível: ${e.javaClass.simpleName}")
        }
    }

    fun auth(): FirebaseAuth = FirebaseAuth.getInstance()

    fun resolveDatabaseId(): String {
        cachedDbId?.let { return it }
        val ctx = appContextRef ?: return ""
        val resolved = runCatching {
            val resId = ctx.resources.getIdentifier("firestore_database_id", "string", ctx.packageName)
            if (resId != 0) ctx.getString(resId).trim() else ""
        }.getOrDefault("")
        cachedDbId = resolved
        return resolved
    }

    fun firestore(): FirebaseFirestore {
        val dbId = resolveDatabaseId()
        return if (dbId.isNotBlank()) FirebaseFirestore.getInstance(dbId) else FirebaseFirestore.getInstance()
    }

    fun resolveWebClientId(context: Context): String {
        cachedWebClientId?.let { if (it.isNotEmpty()) return it }
        val appCtx = context.applicationContext
        val fromBuildConfig = BuildConfig.GOOGLE_WEB_CLIENT_ID.trim()
        if (fromBuildConfig.isNotBlank()) {
            cachedWebClientId = fromBuildConfig
            return fromBuildConfig
        }
        val resId = appCtx.resources.getIdentifier("default_web_client_id", "string", appCtx.packageName)
        val fromRes = if (resId != 0) appCtx.getString(resId).trim() else ""
        cachedWebClientId = fromRes
        return fromRes
    }

    fun resolveNoosModel(): String {
        val fromRc = runCatching {
            if (isReady) FirebaseRemoteConfig.getInstance().getString("noesis_model") else ""
        }.getOrDefault("")
        return fromRc
            .ifBlank { BuildConfig.NOESIS_DEFAULT_MODEL }
            .ifBlank { DEFAULT_NOOS_MODEL }
    }

    fun getOrCreateNoosModel(modelName: String, systemPrompt: String): GenerativeModel {
        val cacheKey = "$modelName::${systemPrompt.hashCode()}"
        return modelCache.getOrPut(cacheKey) {
            val level = if (modelName.lowercase().contains("flash-lite")) {
                ThinkingLevel.MINIMAL
            } else {
                ThinkingLevel.LOW
            }
            Firebase.ai(backend = GenerativeBackend.googleAI()).generativeModel(
                modelName = modelName,
                generationConfig = generationConfig {
                    temperature = 0.6f
                    maxOutputTokens = 4096
                    responseMimeType = "application/json"
                    thinkingConfig = thinkingConfig {
                        thinkingLevel = level
                    }
                },
                systemInstruction = content { text(systemPrompt) }
            )
        }
    }

    /**
     * Solicita o Google ID Token via Jetpack Credential Manager:
     * 1) Fluxo interativo explícito (GetSignInWithGoogleOption) — 1 opção por requisição para API 36.
     * 2) Fallback compatível (GetGoogleIdOption) caso o dispositivo não suporte o fluxo primário.
     */
    suspend fun requestGoogleIdToken(activity: Activity, webClientId: String): String? {
        val cleanClientId = webClientId.trim()
        if (cleanClientId.isBlank()) return null
        val credentialManager = CredentialManager.create(activity)
        val signInOption = GetSignInWithGoogleOption.Builder(cleanClientId).build()
        val primaryRequest = GetCredentialRequest.Builder()
            .addCredentialOption(signInOption)
            .build()
        val result = try {
            credentialManager.getCredential(activity, primaryRequest)
        } catch (e: GetCredentialCancellationException) {
            throw e
        } catch (_: Exception) {
            val fallbackOption = GetGoogleIdOption.Builder()
                .setFilterByAuthorizedAccounts(false)
                .setServerClientId(cleanClientId)
                .setAutoSelectEnabled(false)
                .build()
            val fallbackRequest = GetCredentialRequest.Builder()
                .addCredentialOption(fallbackOption)
                .build()
            credentialManager.getCredential(activity, fallbackRequest)
        }
        val credential = result.credential
        return if (credential is CustomCredential &&
            credential.type == GoogleIdTokenCredential.TYPE_GOOGLE_ID_TOKEN_CREDENTIAL
        ) {
            GoogleIdTokenCredential.createFrom(credential.data).idToken
        } else {
            null
        }
    }

    data class SigningDiagnostics(
        val packageName: String,
        val sha1: String,
        val sha256: String
    )

    @Volatile
    private var cachedSigningDiagnostics: SigningDiagnostics? = null

    private fun digestHex(bytes: ByteArray, algorithm: String): String {
        return runCatching {
            MessageDigest.getInstance(algorithm)
                .digest(bytes)
                .joinToString(":") { b -> "%02X".format(b.toInt() and 0xFF) }
        }.getOrDefault("indisponível")
    }

    @Suppress("DEPRECATION")
    fun getAppSigningDiagnostics(context: Context): SigningDiagnostics {
        cachedSigningDiagnostics?.let { return it }
        val appCtx = context.applicationContext
        val pkg = appCtx.packageName
        val certBytes = runCatching {
            val pm = appCtx.packageManager
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                val info = pm.getPackageInfo(pkg, PackageManager.GET_SIGNING_CERTIFICATES)
                val signingInfo = info.signingInfo
                val sigs = if (signingInfo != null) {
                    if (signingInfo.hasMultipleSigners()) signingInfo.apkContentsSigners
                    else signingInfo.signingCertificateHistory
                } else {
                    null
                }
                sigs?.firstOrNull()?.toByteArray()
            } else {
                val info = pm.getPackageInfo(pkg, PackageManager.GET_SIGNATURES)
                info.signatures?.firstOrNull()?.toByteArray()
            }
        }.getOrNull()
        val diag = SigningDiagnostics(
            packageName = pkg,
            sha1 = certBytes?.let { digestHex(it, "SHA-1") } ?: "indisponível",
            sha256 = certBytes?.let { digestHex(it, "SHA-256") } ?: "indisponível"
        )
        cachedSigningDiagnostics = diag
        return diag
    }

    fun buildRuntimeConfig(context: Context): JSONObject {
        val webClientId = resolveWebClientId(context)
        val diag = getAppSigningDiagnostics(context)
        return JSONObject().apply {
            put("allowTestSkipLogin", BuildConfig.ALLOW_TEST_SKIP_LOGIN)
            put("isNativeAndroid", true)
            put("transport", "native")
            put("sparkOnly", true)
            put("firebaseConfigured", isReady)
            put("appCheckConfigured", isAppCheckReady)
            put("googleSignInConfigured", webClientId.isNotBlank())
            put("noosBackend", "ai_logic")
            put("noosModel", resolveNoosModel())
            put("noosDailyLimit", DAILY_EVALUATION_LIMIT)
            put("packageName", diag.packageName)
            put("signingSha1", diag.sha1)
            put("signingSha256", diag.sha256)
            put("appVersion", BuildConfig.VERSION_NAME)
            put("versionCode", BuildConfig.VERSION_CODE)
            put("gitCommit", if (BuildConfig.DEBUG) BuildConfig.GIT_COMMIT_SHORT else "")
            put("buildType", BuildConfig.BUILD_TYPE)
        }
    }
}
