package com.virtius.app

import android.annotation.SuppressLint
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.net.Uri
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.webkit.JavascriptInterface
import android.widget.FrameLayout
import android.widget.ImageView
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.FileProvider
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.credentials.CredentialManager
import androidx.credentials.CustomCredential
import androidx.credentials.GetCredentialRequest
import androidx.credentials.exceptions.GetCredentialCancellationException
import androidx.credentials.exceptions.NoCredentialException
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.PermissionController
import androidx.lifecycle.lifecycleScope
import androidx.webkit.WebViewAssetLoader
import com.google.android.libraries.identity.googleid.GetGoogleIdOption
import com.google.android.libraries.identity.googleid.GetSignInWithGoogleOption
import com.google.android.libraries.identity.googleid.GoogleIdTokenCredential
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File

class MainActivity : AppCompatActivity() {

    private lateinit var webView: WebView
    private val firebaseService: FirebaseService
        get() = VirtiusFirebase.authData()
    private lateinit var noesisService: NoesisService
    private lateinit var healthConnectManager: HealthConnectManager

    private var filePathCallback: ValueCallback<Array<Uri>>? = null
    private var pendingHealthConnectCallbackId: String? = null
    private var lastTopDp: Int = 0
    private var lastBottomDp: Int = 0
    private var lastLeftDp: Int = 0
    private var lastRightDp: Int = 0

    private val openDocumentLauncher = registerForActivityResult(
        ActivityResultContracts.OpenDocument()
    ) { uri: Uri? ->
        val cb = filePathCallback
        filePathCallback = null
        cb?.onReceiveValue(if (uri != null) arrayOf(uri) else null)
    }

    private val healthPermissionsLauncher = registerForActivityResult(
        PermissionController.createRequestPermissionResultContract()
    ) { granted ->
        val cbId = pendingHealthConnectCallbackId
        pendingHealthConnectCallbackId = null
        if (cbId != null) {
            lifecycleScope.launch {
                val res = if (granted.isNotEmpty()) {
                    healthConnectManager.readTodayMetrics()
                } else {
                    JSONObject().apply {
                        put("ok", true)
                        put("available", true)
                        put("connected", false)
                        put("message", "Permissão do Health Connect não concedida.")
                    }
                }
                resolveJs(cbId, res)
            }
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        // Configura Firebase App Check antes de qualquer operação Firebase/IA
        configureAppCheck(this, intent)

        WindowCompat.setDecorFitsSystemWindows(window, false)
        window.statusBarColor = Color.TRANSPARENT
        window.navigationBarColor = Color.TRANSPARENT
        WindowCompat.getInsetsController(window, window.decorView).apply {
            isAppearanceLightStatusBars = false
            isAppearanceLightNavigationBars = false
        }

        noesisService = VirtiusFirebase.noos(applicationContext)
        healthConnectManager = HealthConnectManager(applicationContext)

        val assetLoader = WebViewAssetLoader.Builder()
            .addPathHandler("/assets/", WebViewAssetLoader.AssetsPathHandler(this))
            .build()

        var splashOverlay: FrameLayout? = null
        var splashDismissed = false
        fun dismissSplashOverlay() {
            if (splashDismissed) return
            splashDismissed = true
            val overlay = splashOverlay ?: return
            overlay.animate()
                .alpha(0f)
                .setDuration(140L)
                .withEndAction {
                    (overlay.parent as? ViewGroup)?.removeView(overlay)
                    splashOverlay = null
                }
                .start()
        }

        webView = WebView(this).apply {
            setBackgroundColor(Color.BLACK)
            setLayerType(WebView.LAYER_TYPE_HARDWARE, null)
            settings.apply {
                javaScriptEnabled = true
                domStorageEnabled = true
                databaseEnabled = true
                allowFileAccess = false
                allowContentAccess = true
                mediaPlaybackRequiresUserGesture = false
                // WebViewAssetLoader serve assets locais do APK mesmo offline;
                // a URL versionada (?v=versionCode-commit) garante atualização limpa sem apagar cache a cada abertura.
                cacheMode = WebSettings.LOAD_DEFAULT
                mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            }
            addJavascriptInterface(VirtiusNativeBridge(), "VirtiusNative")
            webViewClient = object : WebViewClient() {
                override fun shouldInterceptRequest(
                    view: WebView,
                    request: WebResourceRequest
                ): WebResourceResponse? {
                    return assetLoader.shouldInterceptRequest(request.url)
                }

                override fun onPageCommitVisible(view: WebView, url: String?) {
                    super.onPageCommitVisible(view, url)
                    view.evaluateJavascript(
                        "document.documentElement.classList.add('is-native-android'); document.documentElement.classList.remove('is-booting'); window.__virtiusApplyInsets && window.__virtiusApplyInsets($lastTopDp, $lastBottomDp, $lastLeftDp, $lastRightDp);",
                        null
                    )
                    view.post { dismissSplashOverlay() }
                }

                override fun onPageFinished(view: WebView, url: String?) {
                    super.onPageFinished(view, url)
                    view.evaluateJavascript(
                        "document.documentElement.classList.add('is-native-android'); document.documentElement.classList.remove('is-booting'); window.__virtiusApplyInsets && window.__virtiusApplyInsets($lastTopDp, $lastBottomDp, $lastLeftDp, $lastRightDp);",
                        null
                    )
                    view.requestApplyInsets()
                    view.post { dismissSplashOverlay() }
                }
            }
            webChromeClient = object : WebChromeClient() {
                override fun onShowFileChooser(
                    webView: WebView?,
                    filePathCallback: ValueCallback<Array<Uri>>?,
                    fileChooserParams: FileChooserParams?
                ): Boolean {
                    this@MainActivity.filePathCallback?.onReceiveValue(null)
                    this@MainActivity.filePathCallback = filePathCallback
                    val acceptTypes = fileChooserParams?.acceptTypes?.filter { it.isNotBlank() }.orEmpty()
                    val mimeTypes = when {
                        acceptTypes.any { it.startsWith("image/") } -> arrayOf("image/*")
                        acceptTypes.any { it.contains("json") || it.contains("text") } ->
                            arrayOf("application/json", "text/plain", "*/*")
                        else -> arrayOf("*/*")
                    }
                    return try {
                        openDocumentLauncher.launch(mimeTypes)
                        true
                    } catch (_: Exception) {
                        this@MainActivity.filePathCallback = null
                        false
                    }
                }
            }
        }

        // Limpa cache de disco do WebView apenas quando versionCode/commit mudar,
        // evitando redecodificação fria e tela preta breve a cada reabertura do app.
        val prefs = getSharedPreferences("virtius_webview_meta", Context.MODE_PRIVATE)
        val buildSig = "${BuildConfig.VERSION_CODE}-${BuildConfig.VERSION_NAME}-${BuildConfig.GIT_COMMIT_SHORT}"
        val prevSig = prefs.getString("last_build_sig", null)
        if (prevSig != buildSig) {
            webView.clearCache(true)
            prefs.edit().putString("last_build_sig", buildSig).apply()
        }

        val densityPx = resources.displayMetrics.density
        val markView = ImageView(this).apply {
            setImageResource(R.drawable.ic_virtius_splash_mark)
            contentDescription = getString(R.string.app_name)
        }
        splashOverlay = FrameLayout(this).apply {
            setBackgroundColor(Color.BLACK)
            addView(
                markView,
                FrameLayout.LayoutParams(
                    (92 * densityPx).toInt(),
                    (95 * densityPx).toInt(),
                    Gravity.CENTER
                )
            )
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        }

        val rootContainer = FrameLayout(this).apply {
            setBackgroundColor(Color.BLACK)
            addView(
                webView,
                FrameLayout.LayoutParams(
                    FrameLayout.LayoutParams.MATCH_PARENT,
                    FrameLayout.LayoutParams.MATCH_PARENT
                )
            )
            addView(
                splashOverlay,
                FrameLayout.LayoutParams(
                    FrameLayout.LayoutParams.MATCH_PARENT,
                    FrameLayout.LayoutParams.MATCH_PARENT
                )
            )
        }
        setContentView(rootContainer)
        // Fallback de segurança para garantir que a camada de abertura nunca permaneça presa
        webView.postDelayed({ dismissSplashOverlay() }, 900L)

        ViewCompat.setOnApplyWindowInsetsListener(webView) { _, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout())
            val density = resources.displayMetrics.density.coerceAtLeast(1f)
            lastTopDp = (bars.top / density).toInt()
            lastBottomDp = (bars.bottom / density).toInt()
            lastLeftDp = (bars.left / density).toInt()
            lastRightDp = (bars.right / density).toInt()
            webView.post {
                webView.evaluateJavascript(
                    "window.__virtiusApplyInsets && window.__virtiusApplyInsets($lastTopDp, $lastBottomDp, $lastLeftDp, $lastRightDp);",
                    null
                )
            }
            insets
        }

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                webView.evaluateJavascript(
                    """
                    (function(){
                      var m = document.querySelector('#spatialModal.is-open');
                      if (m) {
                        var back = m.querySelector('.detail-back-btn:not([hidden]), #backFromPlansBtn:not([hidden])');
                        if (back && back.offsetParent !== null) { back.click(); return 'handled'; }
                        document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
                        return 'handled';
                      }
                      var cal = document.querySelector('#screenCalendar.is-active');
                      if (cal) {
                        var calClose = document.getElementById('calCloseBtn');
                        if (calClose) { calClose.click(); return 'handled'; }
                      }
                      return 'exit';
                    })()
                    """.trimIndent()
                ) { res ->
                    if (res == null || !res.contains("handled")) {
                        moveTaskToBack(true)
                    }
                }
            }
        })

        webView.loadUrl("https://appassets.androidplatform.net/assets/www/index.html?v=${BuildConfig.VERSION_CODE}-${BuildConfig.GIT_COMMIT_SHORT}")
    }

    private fun resolveWebClientId(): String = VirtiusFirebase.resolveWebClientId(this)

    private fun resolveJs(cbId: String, payload: JSONObject) {
        val safeCb = JSONObject.quote(cbId)
        val safeJson = JSONObject.quote(payload.toString())
        runOnUiThread {
            webView.evaluateJavascript(
                "window.__virtiusResolve && window.__virtiusResolve($safeCb, $safeJson);",
                null
            )
        }
    }

    inner class VirtiusNativeBridge {

        @JavascriptInterface
        fun getConfigSync(): String = VirtiusFirebase.buildRuntimeConfig(this@MainActivity).toString()

        @JavascriptInterface
        fun getAuthState(cbId: String, payloadJson: String) {
            lifecycleScope.launch {
                val res = withContext(Dispatchers.IO) { firebaseService.getAuthState() }
                resolveJs(cbId, res)
            }
        }

        @JavascriptInterface
        fun signInWithEmail(cbId: String, payloadJson: String) {
            lifecycleScope.launch {
                val req = runCatching { JSONObject(payloadJson) }.getOrDefault(JSONObject())
                val res = withContext(Dispatchers.IO) {
                    firebaseService.signInWithEmail(
                        req.optString("email", "").trim(),
                        req.optString("password", "")
                    )
                }
                resolveJs(cbId, res)
            }
        }

        @JavascriptInterface
        fun signUpWithEmail(cbId: String, payloadJson: String) {
            lifecycleScope.launch {
                val req = runCatching { JSONObject(payloadJson) }.getOrDefault(JSONObject())
                val res = withContext(Dispatchers.IO) {
                    firebaseService.signUpWithEmail(
                        req.optString("email", "").trim(),
                        req.optString("password", ""),
                        req.optString("name", "").trim()
                    )
                }
                resolveJs(cbId, res)
            }
        }

        @JavascriptInterface
        fun signInWithGoogle(cbId: String, payloadJson: String) {
            lifecycleScope.launch {
                if (!VirtiusApplication.isFirebaseReady) {
                    resolveJs(
                        cbId,
                        JSONObject().put("ok", false).put(
                            "error",
                            "Firebase ainda não configurado neste build. Adicione o google-services.json para ativar o login com Google."
                        )
                    )
                    return@launch
                }
                val webClientId = resolveWebClientId()
                if (webClientId.isBlank()) {
                    resolveJs(
                        cbId,
                        JSONObject().put("ok", false).put(
                            "error",
                            "ID do cliente OAuth da Web (GOOGLE_WEB_CLIENT_ID) ainda não configurado. Ative o provedor Google no Firebase Authentication e atualize o google-services.json."
                        )
                    )
                    return@launch
                }
                try {
                    val idToken = requestGoogleIdTokenForSignIn(webClientId)
                    if (!idToken.isNullOrBlank()) {
                        val authRes = withContext(Dispatchers.IO) {
                            firebaseService.signInWithGoogleIdToken(idToken)
                        }
                        resolveJs(cbId, authRes)
                    } else {
                        resolveJs(
                            cbId,
                            JSONObject().put("ok", false).put("error", "Credencial Google não reconhecida.")
                        )
                    }
                } catch (_: GetCredentialCancellationException) {
                    resolveJs(cbId, JSONObject().put("ok", false).put("cancelled", true))
                } catch (_: NoCredentialException) {
                    val diag = VirtiusFirebase.getAppSigningDiagnostics(this@MainActivity)
                    resolveJs(
                        cbId,
                        JSONObject()
                            .put("ok", false)
                            .put("code", "NO_CREDENTIAL")
                            .put("packageName", diag.packageName)
                            .put("sha1", diag.sha1)
                            .put("sha256", diag.sha256)
                            .put(
                                "error",
                                "Nenhuma conta Google disponível ou assinatura não reconhecida (NoCredentialException). " +
                                    "Adicione uma conta Google neste aparelho/emulador e confirme no Firebase (virtius-d28b5): " +
                                    "pacote ${diag.packageName} • SHA-1 ${diag.sha1} • SHA-256 ${diag.sha256}."
                            )
                    )
                } catch (e: Exception) {
                    val diag = VirtiusFirebase.getAppSigningDiagnostics(this@MainActivity)
                    resolveJs(
                        cbId,
                        JSONObject()
                            .put("ok", false)
                            .put("code", e.javaClass.simpleName)
                            .put("packageName", diag.packageName)
                            .put("sha1", diag.sha1)
                            .put("sha256", diag.sha256)
                            .put(
                                "error",
                                "Não foi possível concluir o login Google (${e.javaClass.simpleName}). " +
                                    "Diagnóstico: pacote ${diag.packageName} • SHA-1 ${diag.sha1} • confira o provedor Google no Firebase (virtius-d28b5)."
                            )
                    )
                }
            }
        }

        @JavascriptInterface
        fun sendPasswordReset(cbId: String, payloadJson: String) {
            lifecycleScope.launch {
                val req = runCatching { JSONObject(payloadJson) }.getOrDefault(JSONObject())
                val res = withContext(Dispatchers.IO) {
                    firebaseService.sendPasswordReset(req.optString("email", "").trim())
                }
                resolveJs(cbId, res)
            }
        }

        @JavascriptInterface
        fun deleteAccount(cbId: String, payloadJson: String) {
          lifecycleScope.launch {
            val req = runCatching { JSONObject(payloadJson) }.getOrDefault(JSONObject())
            val password = req.optString("password", "").ifEmpty { null }
            var res = withContext(Dispatchers.IO) {
              firebaseService.deleteAccount(password, null)
            }
            val needsGoogle = res.optString("code") == "REQUIRES_REAUTH" &&
                res.optString("provider") == "google"
            if (needsGoogle && req.optBoolean("reauthGoogle", false)) {
              val idToken = requestGoogleIdToken()
              res = if (idToken.isNullOrEmpty()) {
                JSONObject().put("ok", false).put("code", "REAUTH_CANCELLED")
                    .put("error", "Confirmação cancelada. A conta não foi excluída.")
              } else {
                withContext(Dispatchers.IO) {
                  firebaseService.deleteAccount(null, idToken)
                }
              }
            }
            if (res.optBoolean("ok")) clearLocalAccountData()
            resolveJs(cbId, res)
          }
        }

        /** Apaga dados locais: planos exportados, cache, cookies e storage. */
        private fun clearLocalAccountData() {
          runCatching { java.io.File(cacheDir, "plans").deleteRecursively() }
          runCatching {
            getSharedPreferences("virtius_webview_meta", MODE_PRIVATE)
                .edit().clear().apply()
          }
          runCatching { webView.clearCache(true) }
          runCatching { webView.clearHistory() }
          runCatching { webView.clearFormData() }
          runCatching {
            android.webkit.CookieManager.getInstance().removeAllCookies(null)
          }
          runCatching { android.webkit.WebStorage.getInstance().deleteAllData() }
        }

        /** Fluxo explícito de login com Google via camada unificada VirtiusFirebase (Credential Manager). */
        private suspend fun requestGoogleIdTokenForSignIn(webClientId: String): String? =
            VirtiusFirebase.requestGoogleIdToken(this@MainActivity, webClientId)

        /** Pede a confirmação da conta Google para reautenticar a exclusão. */
        private suspend fun requestGoogleIdToken(): String? {
            val webClientId = resolveWebClientId().ifBlank { return null }
            return try {
                VirtiusFirebase.requestGoogleIdToken(this@MainActivity, webClientId)
            } catch (_: Exception) {
                null
            }
        }

        @JavascriptInterface
        fun signOut(cbId: String, payloadJson: String) {
            lifecycleScope.launch {
                val res = withContext(Dispatchers.IO) { firebaseService.signOut() }
                resolveJs(cbId, res)
            }
        }

        @JavascriptInterface
        fun loadUserBundle(cbId: String, payloadJson: String) {
            lifecycleScope.launch {
                val res = withContext(Dispatchers.IO) { firebaseService.loadUserBundle() }
                resolveJs(cbId, res)
            }
        }

        @JavascriptInterface
        fun saveProfile(cbId: String, payloadJson: String) {
            lifecycleScope.launch {
                val req = runCatching { JSONObject(payloadJson) }.getOrDefault(JSONObject())
                val profile = req.optJSONObject("profile") ?: JSONObject()
                val res = withContext(Dispatchers.IO) { firebaseService.saveProfile(profile) }
                resolveJs(cbId, res)
            }
        }

        @JavascriptInterface
        fun savePlans(cbId: String, payloadJson: String) {
            lifecycleScope.launch {
                val req = runCatching { JSONObject(payloadJson) }.getOrDefault(JSONObject())
                val res = withContext(Dispatchers.IO) {
                    firebaseService.savePlans(req.optString("payload", "{}"), req.optInt("slotsCount", 1))
                }
                resolveJs(cbId, res)
            }
        }

        @JavascriptInterface
        fun saveHistory(cbId: String, payloadJson: String) {
            lifecycleScope.launch {
                val req = runCatching { JSONObject(payloadJson) }.getOrDefault(JSONObject())
                val res = withContext(Dispatchers.IO) {
                    firebaseService.saveHistory(
                        req.optString("logsJson", "{}"),
                        req.optString("feelingsJson", "{}")
                    )
                }
                resolveJs(cbId, res)
            }
        }

        @JavascriptInterface
        fun saveHealth(cbId: String, payloadJson: String) {
            lifecycleScope.launch {
                val req = runCatching { JSONObject(payloadJson) }.getOrDefault(JSONObject())
                val res = withContext(Dispatchers.IO) {
                    firebaseService.saveHealth(req.optString("payload", "{}"))
                }
                resolveJs(cbId, res)
            }
        }

        @JavascriptInterface
        fun uploadAvatar(cbId: String, payloadJson: String) {
            lifecycleScope.launch {
                val req = runCatching { JSONObject(payloadJson) }.getOrDefault(JSONObject())
                val res = withContext(Dispatchers.IO) {
                    firebaseService.uploadAvatar(req.optString("dataUrl", ""))
                }
                resolveJs(cbId, res)
            }
        }

        @JavascriptInterface
        fun deleteAvatar(cbId: String, payloadJson: String) {
            lifecycleScope.launch {
                val res = withContext(Dispatchers.IO) { firebaseService.deleteAvatar() }
                resolveJs(cbId, res)
            }
        }

        @JavascriptInterface
        fun askNoesis(cbId: String, payloadJson: String) {
            lifecycleScope.launch {
                val req = runCatching { JSONObject(payloadJson) }.getOrDefault(JSONObject())
                val prompt = req.optString("prompt", "")
                val ctx = req.optJSONObject("context") ?: JSONObject()
                val res = withContext(Dispatchers.IO) { noesisService.ask(prompt, ctx) }
                resolveJs(cbId, res)
            }
        }

        @JavascriptInterface
        fun getNoesisQuotaStatus(cbId: String, payloadJson: String) {
            lifecycleScope.launch {
                val res = withContext(Dispatchers.IO) { noesisService.getQuotaStatus() }
                resolveJs(cbId, res)
            }
        }

        @JavascriptInterface
        fun healthConnectStatus(cbId: String, payloadJson: String) {
            lifecycleScope.launch {
                val res = withContext(Dispatchers.IO) { healthConnectManager.readTodayMetrics() }
                resolveJs(cbId, res)
            }
        }

        @JavascriptInterface
        fun healthConnectRequest(cbId: String, payloadJson: String) {
            lifecycleScope.launch {
                val status = healthConnectManager.availabilityStatus()
                if (status != HealthConnectClient.SDK_AVAILABLE) {
                    val msg = if (status == HealthConnectClient.SDK_UNAVAILABLE_PROVIDER_UPDATE_REQUIRED) {
                        "Instale ou atualize o app Health Connect na Google Play para sincronizar."
                    } else {
                        "Health Connect não está disponível neste aparelho."
                    }
                    resolveJs(
                        cbId,
                        JSONObject().put("ok", true).put("available", false).put("connected", false).put("message", msg)
                    )
                    return@launch
                }
                if (healthConnectManager.hasGrantedPermissions()) {
                    val res = withContext(Dispatchers.IO) { healthConnectManager.readTodayMetrics() }
                    resolveJs(cbId, res)
                    return@launch
                }
                pendingHealthConnectCallbackId = cbId
                runOnUiThread {
                    healthPermissionsLauncher.launch(healthConnectManager.requiredPermissions)
                }
            }
        }

        @JavascriptInterface
        fun healthConnectDisconnect(cbId: String, payloadJson: String) {
            resolveJs(cbId, JSONObject().put("ok", true).put("connected", false))
        }

        @JavascriptInterface
        fun shareText(cbId: String, payloadJson: String) {
            val req = runCatching { JSONObject(payloadJson) }.getOrDefault(JSONObject())
            val title = req.optString("title", "VIRTIUS")
            val text = req.optString("text", "")
            runOnUiThread {
                val intent = Intent(Intent.ACTION_SEND).apply {
                    type = "text/plain"
                    putExtra(Intent.EXTRA_SUBJECT, title)
                    putExtra(Intent.EXTRA_TEXT, text)
                }
                startActivity(Intent.createChooser(intent, "Compartilhar via"))
            }
            resolveJs(cbId, JSONObject().put("ok", true))
        }

        @JavascriptInterface
        fun exportPlanFile(cbId: String, payloadJson: String) {
            val req = runCatching { JSONObject(payloadJson) }.getOrDefault(JSONObject())
            val rawName = req.optString("filename", "virtius-plano.json")
                .replace(Regex("[^a-zA-Z0-9._-]"), "-")
            val content = req.optString("jsonContent", "{}")
            try {
                val dir = File(cacheDir, "plans").apply { mkdirs() }
                val outFile = File(dir, rawName)
                outFile.writeText(content, Charsets.UTF_8)
                val uri = FileProvider.getUriForFile(
                    this@MainActivity,
                    "${BuildConfig.APPLICATION_ID}.fileprovider",
                    outFile
                )
                runOnUiThread {
                    val intent = Intent(Intent.ACTION_SEND).apply {
                        type = "application/json"
                        putExtra(Intent.EXTRA_STREAM, uri)
                        putExtra(Intent.EXTRA_SUBJECT, rawName)
                        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    }
                    startActivity(Intent.createChooser(intent, "Salvar ou compartilhar plano"))
                }
                resolveJs(
                    cbId,
                    JSONObject().put("ok", true)
                        .put("message", "Arquivo \"$rawName\" pronto para salvar ou enviar ✓")
                )
            } catch (_: Exception) {
                resolveJs(
                    cbId,
                    JSONObject().put("ok", false)
                        .put("message", "Não foi possível exportar o arquivo agora. Use o código copiado.")
                )
            }
        }

        @JavascriptInterface
        fun copyText(cbId: String, payloadJson: String) {
            val req = runCatching { JSONObject(payloadJson) }.getOrDefault(JSONObject())
            val text = req.optString("text", "")
            runOnUiThread {
                val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                cm.setPrimaryClip(ClipData.newPlainText("VIRTIUS", text))
            }
            resolveJs(cbId, JSONObject().put("ok", true))
        }
    }
}
