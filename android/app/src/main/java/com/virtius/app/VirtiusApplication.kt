package com.virtius.app

import android.app.Application
import android.util.Log
import com.google.firebase.FirebaseApp
import com.google.firebase.appcheck.FirebaseAppCheck
import com.google.firebase.appcheck.playintegrity.PlayIntegrityAppCheckProviderFactory
import com.google.firebase.remoteconfig.FirebaseRemoteConfig
import com.google.firebase.remoteconfig.FirebaseRemoteConfigSettings

class VirtiusApplication : Application() {

    companion object {
        private const val TAG = "VirtiusApp"
        @Volatile
        var isFirebaseReady: Boolean = false
            private set
    }

    override fun onCreate() {
        super.onCreate()
        initFirebaseIfConfigured()
    }

    private fun initFirebaseIfConfigured() {
        try {
            val apps = FirebaseApp.getApps(this)
            val app = if (apps.isNotEmpty()) apps.first() else FirebaseApp.initializeApp(this)
            if (app == null) {
                isFirebaseReady = false
                Log.i(TAG, "Firebase não configurado ainda (sem google-services.json). Modo offline/teste ativo.")
                return
            }
            isFirebaseReady = true

            // App Check: Debug provider apenas em builds de debug; Play Integrity em produção
            val appCheck = FirebaseAppCheck.getInstance()
            if (BuildConfig.DEBUG) {
                try {
                    val debugFactoryClass = Class.forName(
                        "com.google.firebase.appcheck.debug.DebugAppCheckProviderFactory"
                    )
                    val getInstance = debugFactoryClass.getMethod("getInstance")
                    val factory = getInstance.invoke(null) as com.google.firebase.appcheck.AppCheckProviderFactory
                    appCheck.installAppCheckProviderFactory(factory)
                    Log.i(TAG, "App Check (Debug) instalado. Verifique o Logcat por 'DebugAppCheckProvider' para o token.")
                } catch (e: Exception) {
                    Log.w(TAG, "DebugAppCheckProviderFactory indisponível, usando PlayIntegrity.", e)
                    appCheck.installAppCheckProviderFactory(PlayIntegrityAppCheckProviderFactory.getInstance())
                }
            } else {
                appCheck.installAppCheckProviderFactory(PlayIntegrityAppCheckProviderFactory.getInstance())
            }

            // Remote Config: permite trocar modelo e backend da NOESIS sem publicar nova versão
            val rc = FirebaseRemoteConfig.getInstance()
            val settings = FirebaseRemoteConfigSettings.Builder()
                .setMinimumFetchIntervalInSeconds(if (BuildConfig.DEBUG) 60 else 3600)
                .build()
            rc.setConfigSettingsAsync(settings)
            rc.setDefaultsAsync(
                mapOf(
                    "noesis_model" to BuildConfig.NOESIS_DEFAULT_MODEL,
                    "noesis_backend" to BuildConfig.NOESIS_BACKEND_MODE,
                    "noesis_cooldown_hours" to 24L
                )
            )
            rc.fetchAndActivate()
        } catch (e: Exception) {
            isFirebaseReady = false
            Log.w(TAG, "Firebase não inicializado: ${e.javaClass.simpleName}")
        }
    }
}
