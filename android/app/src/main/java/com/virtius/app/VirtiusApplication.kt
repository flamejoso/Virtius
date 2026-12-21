package com.virtius.app

import android.app.Application
import android.content.Context
import android.content.Intent
import com.google.firebase.firestore.FirebaseFirestore

/**
 * Atalho top-level chamado em MainActivity.onCreate(this, intent) antes de WebView/Firebase,
 * delegando para a camada unificada VirtiusFirebase (App Check Debug com token via Intent ou Play Integrity).
 */
fun configureAppCheck(context: Context, intent: Intent?) {
    VirtiusFirebase.configureAppCheck(context, intent)
}

class VirtiusApplication : Application() {

    companion object {
        val isFirebaseReady: Boolean
            get() = VirtiusFirebase.isReady

        fun firestore(): FirebaseFirestore = VirtiusFirebase.firestore()

        fun ensureFirebaseInitialized(context: Context): Boolean =
            VirtiusFirebase.ensureInitialized(context)
    }

    override fun onCreate() {
        super.onCreate()
        // App Check é configurado em MainActivity.onCreate(this, intent)
        // para preservar o token de debug via Intent antes das chamadas de IA.
        VirtiusFirebase.ensureInitialized(this)
    }
}
