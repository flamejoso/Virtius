import { onCall, HttpsError } from "firebase-functions/v2/https";
import { defineSecret, defineString } from "firebase-functions/params";
import { initializeApp } from "firebase-admin/app";
import { getFirestore, FieldValue, Timestamp } from "firebase-admin/firestore";
import { GoogleGenAI } from "@google/genai";

initializeApp();

// Secret gerenciado exclusivamente no Firebase Secret Manager (nunca no código/repositório)
const GEMINI_API_KEY = defineSecret("GEMINI_API_KEY");

// Configuráveis no servidor sem lançar nova versão do app
const NOESIS_MODEL = defineString("NOESIS_MODEL", {
  default: "gemini-4-hydrogen",
});
const NOESIS_COOLDOWN_HOURS = defineString("NOESIS_COOLDOWN_HOURS", {
  default: "24",
});

const SYSTEM_PROMPT = `Você é NOESIS, a treinadora de IA do app VIRTIUS.
Responda SEMPRE em português do Brasil, de forma direta, acolhedora e segura.
Respeite estritamente limitações/lesões do usuário (joelho, coluna/escoliose, ombro, punho).
Nunca substitua orientação médica e nunca mencione tokens ou chaves.
Retorne EXCLUSIVAMENTE um JSON válido com esta estrutura:
{
  "title": "título curto (até 40 chars)",
  "subtitle": "subtítulo curto (até 60 chars)",
  "reply": "resposta clara (até 500 chars)",
  "action": "create_plan | adjust_load | advice",
  "plan": null ou {
    "title": "nome curto do slot (até 20 chars)",
    "kind": "extra" ou "calistenia",
    "badge": "etiqueta curta",
    "context": "resumo curto",
    "levelLabel": "Iniciante | Intermediário | Veterano",
    "rest": 60,
    "adaptNote": "adaptações de limitações",
    "days": [
      {
        "sub": "foco do dia",
        "ex": [{ "name": "Exercício", "sets": 3, "repMin": 10, "repMax": 15 }]
      }
    ]
  }
}`;

export const noesisChat = onCall(
  {
    region: "southamerica-east1",
    timeoutSeconds: 45,
    memory: "256MiB",
    enforceAppCheck: true,
    secrets: [GEMINI_API_KEY],
  },
  async (request) => {
    if (!request.auth?.uid) {
      throw new HttpsError("unauthenticated", "Faça login para usar a NOESIS online.");
    }

    const uid = request.auth.uid;
    const rawPrompt = typeof request.data?.prompt === "string" ? request.data.prompt.trim() : "";
    if (!rawPrompt || rawPrompt.length > 1200) {
      throw new HttpsError("invalid-argument", "Envie uma mensagem válida para a NOESIS.");
    }

    // Filtra apenas contexto necessário (sem senha, e-mail ou token)
    const ctx = request.data?.context && typeof request.data.context === "object"
      ? {
          profile: request.data.context.profile ?? {},
          currentSlot: request.data.context.currentSlot ?? {},
          principalUnedited: Boolean(request.data.context.principalUnedited),
          currentWorkout: request.data.context.currentWorkout ?? {},
          week: request.data.context.week ?? {},
        }
      : {};

    const cooldownHours = Math.max(1, Number(NOESIS_COOLDOWN_HOURS.value()) || 24);
    const cooldownMs = cooldownHours * 60 * 60 * 1000;
    const modelName = NOESIS_MODEL.value() || "gemini-4-hydrogen";

    const db = getFirestore();
    const quotaRef = db.collection("users").doc(uid).collection("aiQuota").doc("daily");

    // Trava atômica no servidor: 1 avaliação da IA por 24h por usuário
    await db.runTransaction(async (tx) => {
      const snap = await tx.get(quotaRef);
      const nowMs = Date.now();
      let count = 0;
      if (snap.exists) {
        const lastUsed = snap.get("lastUsedAt") as Timestamp | undefined;
        count = Number(snap.get("count") || 0);
        if (lastUsed) {
          const elapsed = nowMs - lastUsed.toMillis();
          if (elapsed < cooldownMs) {
            const remMs = cooldownMs - elapsed;
            const hrs = Math.floor(remMs / 3600000);
            const mins = Math.ceil((remMs % 3600000) / 60000);
            throw new HttpsError(
              "resource-exhausted",
              `Você já usou sua avaliação da NOESIS nas últimas ${cooldownHours}h. Libera novamente em ${hrs}h ${mins}min.`
            );
          }
        }
      }
      tx.set(quotaRef, {
        lastUsedAt: FieldValue.serverTimestamp(),
        count: count + 1,
        lastModel: modelName.slice(0, 64),
      });
    });

    try {
      const ai = new GoogleGenAI({ apiKey: GEMINI_API_KEY.value() });
      const response = await ai.models.generateContent({
        model: modelName,
        contents: `Contexto do treino/perfil: ${JSON.stringify(ctx)}\n\nPedido do usuário: ${rawPrompt}`,
        config: {
          systemInstruction: SYSTEM_PROMPT,
          temperature: 0.6,
          maxOutputTokens: 2048,
          responseMimeType: "application/json",
        },
      });

      const text = (response.text || "").trim();
      if (!text) {
        throw new HttpsError("unavailable", "A NOESIS não retornou resposta agora. Tente novamente.");
      }

      const clean = text.replace(/^```json\s*/i, "").replace(/^```\s*/i, "").replace(/\s*```$/i, "").trim();
      const parsed = JSON.parse(clean);
      return {
        ok: true,
        title: String(parsed.title || "NOESIS").slice(0, 50),
        subtitle: String(parsed.subtitle || "Resposta online").slice(0, 80),
        reply: String(parsed.reply || "").slice(0, 800),
        action: String(parsed.action || "advice"),
        plan: parsed.plan ?? null,
        model: modelName,
        quotaMessage: `✓ Avaliação de hoje registrada (limite: 1 avaliação a cada ${cooldownHours}h).`,
      };
    } catch (err) {
      if (err instanceof HttpsError) throw err;
      // Registra apenas tipo de erro, nunca dados sensíveis
      console.error("noesisChat failed:", err instanceof Error ? err.name : "UnknownError");
      throw new HttpsError(
        "unavailable",
        "A NOESIS online está indisponível no momento. Tente novamente em instantes."
      );
    }
  }
);
