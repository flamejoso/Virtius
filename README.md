# VIRTIUS

Aplicativo Android do **VIRTIUS** (interface Liquid Glass + **NOESIS** online via Firebase AI Logic / Cloud Functions + Firebase Auth E-mail/Google via Credential Manager + Firestore/Storage por usuário + App Check + Android Health Connect).

## Estrutura do projeto

- `web/` — Interface fiel à simulação (`index.html` + `virtius-bridge.js`), gerada por `scripts/build_web.py`.
- `android/` — App Android nativo (`com.virtius.app`, Kotlin, WebViewAssetLoader, Credential Manager, Health Connect, Firebase BoM 35.3.0, App Check).
  - Build `debug` (`assembleDebug`): inclui o botão **"Pular login e testar"** (`ALLOW_TEST_SKIP_LOGIN = true`) e App Check Debug.
  - Build `release` (`assembleRelease`): remove completamente **"Pular login e testar"** (`ALLOW_TEST_SKIP_LOGIN = false`) e usa App Check Play Integrity.
- `firestore.rules` — Regras estritas por usuário (`users/{uid}`) e trava server-side de **1 avaliação da NOESIS a cada 24h por usuário** (`users/{uid}/aiQuota/daily`).
- `storage.rules` — Regras estritas por usuário para foto de perfil (`users/{uid}/avatar.jpg`, máx. 5 MB, apenas imagem).
- `functions/` — Cloud Function opcional (`noesisChat`, callable com `enforceAppCheck: true`, Secret Manager `GEMINI_API_KEY` e trava atômica 1 avaliação/24h).
- `.github/workflows/android-build.yml` — Pipeline de CI para compilar APKs de teste e produção.
- `.env.example` — Apenas placeholders de configuração (nenhum secret real no repositório).

`scripts/build_web.py` usa como fonte a simulação externa `/home/antigravity/upload/virtius-simulacao-2.html`; ela não é versionada neste repositório. Se essa fonte não estiver disponível, altere `web/index.html` e `android/app/src/main/assets/www/index.html` em conjunto e confira que permaneçam idênticos. O script calcula a raiz do repositório a partir do próprio arquivo.

## Build local

```bash
cd android
./gradlew assembleDebug
# APK gerado em: android/app/build/outputs/apk/debug/app-debug.apk
```

Para ativar Firebase Auth, Google Login, Firestore, Storage, App Check e NOESIS online, coloque o arquivo `google-services.json` (baixado do Console do Firebase) em `android/app/google-services.json` (ignorado pelo `.gitignore`) e faça o deploy das regras:

```bash
npx -y firebase-tools@latest deploy --only firestore:rules,storage
```
