package com.virtius.app

import android.graphics.Color
import android.os.Bundle
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity

/**
 * Tela obrigatória pelo Android Health Connect para exibir o motivo e a política
 * de privacidade das permissões de saúde solicitadas pelo VIRTIUS.
 */
class PermissionsRationaleActivity : AppCompatActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val scroll = ScrollView(this).apply {
            setBackgroundColor(Color.parseColor("#051334"))
        }
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            val pad = (24 * resources.displayMetrics.density).toInt()
            setPadding(pad, pad * 2, pad, pad)
        }

        val title = TextView(this).apply {
            text = "VIRTIUS · Privacidade e Health Connect"
            textSize = 22f
            setTextColor(Color.WHITE)
        }
        val body = TextView(this).apply {
            text = """

                O VIRTIUS usa o Android Health Connect exclusivamente para exibir seus dados de saúde na aba Saúde do aplicativo:
                • Passos diários (agregados sem duplicidade)
                • Duração e horário de sono
                • Frequência cardíaca
                • Peso e altura (com cálculo de IMC)

                Seus dados ficam vinculados apenas à sua conta privada no Firebase (ou somente no seu aparelho) e nunca são vendidos nem compartilhados com terceiros. Você pode revogar as permissões a qualquer momento nas configurações do Health Connect.
            """.trimIndent()
            textSize = 15f
            setTextColor(Color.parseColor("#DCE4F7"))
            setLineSpacing(6f, 1.15f)
        }
        val closeBtn = Button(this).apply {
            text = "Entendi"
            setOnClickListener { finish() }
        }

        container.addView(title)
        container.addView(body)
        container.addView(closeBtn)
        scroll.addView(container)
        setContentView(scroll)
    }
}
