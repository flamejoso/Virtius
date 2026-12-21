# VIRTIUS

Aplicativo Android e Web do **VIRTIUS** (interface Liquid Glass + treinadora de IA **noos** online via Firebase AI Logic + Firebase Auth E-mail/Google via Credential Manager + Firestore por usuário + App Check + Android Health Connect), operando **100% no plano gratuito Firebase Spark** (zero Blaze, zero custo).

- **Versão atual:** `2.0.3-test` (`versionName = "2.0.3"`, `versionCode = 6`)
- **Pacote Android:** `com.virtius.app`
- **Projeto Firebase Spark:** `virtius-d28b5`
- **Repositório oficial:** `flamejoso/Virtius` (`main`)

## Camada Unificada Firebase Spark (AI Studio + Web + APK Antigravity)

Toda integração Firebase do VIRTIUS passa por uma **camada única** compartilhada entre o preview do **AI Studio**, a versão **Web** (`web/`) e o **APK Antigravity / GitHub Actions** (`com.virtius.app`):

1. **Cliente JS unificado (`window.VirtiusBackend` em `web/virtius-bridge.js`):**
   - Contrato único para `getAuthState`, `signInWithEmail`, `signUpWithEmail`, `signInWithGoogle`, `sendPasswordReset`, `signOut`, `deleteAccount`, `loadUserBundle`, `saveProfile`, `savePlans`, `saveHistory`, `saveHealth`, `askNoesis` e `getNoesisQuotaStatus`.
   - No **Android (AI Studio e APK Antigravity)**, delega diretamente para a ponte nativa `VirtiusNative` sem overhead de rede.
   - Na **Web**, detecta configuração Firebase por referência (`window.VIRTIUS_FIREBASE_WEB_CONFIG` ou `/__/firebase/init.json` no Firebase Hosting) e carrega sob demanda o Firebase Modular SDK v11 ESM com as mesmas regras, schema e cota diária.
2. **Gateway Android unificado (`VirtiusFirebase.kt`):**
   - Centraliza inicialização segura do `FirebaseApp`, **App Check** (`DebugAppCheckProviderFactory` com suporte a token via Intent no debug e `PlayIntegrityAppCheckProviderFactory` no release), **Auth** (E-mail/senha + Google Sign-In via Jetpack `CredentialManager` `GetSignInWithGoogleOption` com diagnóstico automático de `packageName`, `SHA-1` e `SHA-256` em `NoCredentialException`), **Firestore** (resolve automaticamente banco nomeado no AI Studio ou `(default)` no APK do GitHub) e **IA `noos`** (`Firebase.ai` com `GenerativeBackend.googleAI()`, modelo padrão `gemini-3.5-flash-lite` e cache lazy).
3. **IA `noos` com cota de 3 avaliações/dia no fuso do usuário + modo Tester local:**
   - Limite de **3 avaliações diárias por dia civil no fuso horário da região do usuário** (`ZoneId.systemDefault()` no Android / `Intl.DateTimeFormat().resolvedOptions().timeZone` na Web), renovando à meia-noite local.
   - Conversas rápidas/saudações não consomem avaliação diária, e erros de rede não descontam cota.
   - Validada também no servidor pelas regras do Firestore em `users/{uid}/aiQuota/daily` (`dayKey`, `dailyCount` `1..3`, `tzId` e `tzOffsetMinutes`).
   - Em builds `-test` (`debug`), quando o usuário entra via **Pular** e toca em **Tester: pular**, a **noos** executa a resposta local da simulação com aviso explícito de modo Tester offline e botão para fazer login na conta real.

## Segurança e Secrets (Apenas por Referência)

Nenhum `google-services.json`, keystore, senha, token de App Check, ID OAuth ou chave de API é versionado ou exposto no código:

- `.env.example` lista apenas os nomes/placeholders vazios das variáveis.
- `.env`, `google-services.json`, `firebase_applet_config.xml`, `*.keystore` e `debug.keystore.base64` estão bloqueados no `.gitignore`.
- No **GitHub Actions** (`.github/workflows/android-build.yml`), tudo é lido exclusivamente por referência (`${{ secrets.GOOGLE_SERVICES_JSON_BASE64 }}`, `${{ secrets.VIRTIUS_DEBUG_KEYSTORE_BASE64 }}`, `${{ vars.GOOGLE_WEB_CLIENT_ID }}`, `${{ vars.NOESIS_MODEL }}` e secrets opcionais de release `VIRTIUS_KEYSTORE_*`), imprimindo o **SHA-1 / SHA-256** do certificado do APK no log, no resumo do workflow e nas notas da release.

## Estrutura do projeto

- `web/` — Interface completa da simulação **2.0.3** (`index.html`, `virtius-bridge.js`, fontes locais offline em `assets/fonts/`, 142 GIFs WebP em `assets/exgif/` e 142 miniaturas WebP em `assets/exthumb/`), sincronizada byte a byte com `android/app/src/main/assets/www/` por `scripts/sync_exercise_media.mjs`.
  - Lista de treino organizada em 3 grupos na ordem exata: **Cardio → Alongamentos/Aquecimentos → Exercícios**.
  - Abertura instantânea com splash nativa do emblema **V** (sem tela preta breve) e card **Semana** da Home ajustado para nunca truncar dias/bordas.
- `android/` — App Android nativo (`com.virtius.app`, Kotlin, `VirtiusFirebase.kt`, `FirebaseService.kt`, `NoesisService.kt`, `MainActivity.kt`, `WebViewAssetLoader`, `CredentialManager`, `HealthConnect`, Firebase BoM 35.3.0, App Check).
  - Build `debug` (`assembleDebug`): `versionName` `2.0.3-test` (`versionCode 6`), inclui **"Pular login e testar"** (`ALLOW_TEST_SKIP_LOGIN = true`) e App Check Debug.
  - Build `release` (`assembleRelease`): oculta completamente **"Pular login e testar"** (`ALLOW_TEST_SKIP_LOGIN = false`) e usa App Check Play Integrity.
- `firestore.rules` — Regras zero-trust por usuário (`users/{uid}`) e trava server-side de **3 avaliações/dia da `noos` no fuso horário local do usuário** (`users/{uid}/aiQuota/daily`), além de exclusão completa dos dados pelo próprio dono no plano Spark.
- `docs/RELATORIO_SIMULACAO_2.0.3.md` — Relatório técnico função por função da validação **2.0.3-test**.
- `.github/workflows/android-build.yml` — Pipeline gratuito do GitHub Actions que sincroniza as 142+142 mídias, compila `assembleDebug`, valida paridade SHA-256 do HTML/bridge e contagem das mídias dentro do APK, imprime **SHA-1/SHA-256** do certificado do APK no log/resumo/release, publica o artifact `virtius-v2-test-debug-apk` e cria/atualiza a release `v2.0.3-test`.

## Build local

```bash
# 1. Sincronizar mídias (142 exgif + 142 exthumb) e validar paridade web/ <-> assets/www/
cp web/virtius-bridge.js android/app/src/main/assets/www/virtius-bridge.js
cp web/index.html android/app/src/main/assets/www/index.html
node scripts/sync_exercise_media.mjs && diff -qr web android/app/src/main/assets/www

# 2. Compilar APK debug (2.0.3-test, versionCode 6)
./gradlew assembleDebug
```

Para publicar apenas as regras atualizadas do Firestore no projeto Spark (`virtius-d28b5`, sem tocar em Storage ou Functions):

```bash
npx -y firebase-tools@latest deploy --only firestore:rules
```
