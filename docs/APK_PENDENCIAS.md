# APK — estado atual e checklist (`2.0.3-test`, `versionCode 6`)

## 1. Mídia dos exercícios — concluída e sincronizada (142 + 142)

- `web/assets/exgif/<id>.webp` — **142 WebP animados** sincronizados em `android/app/src/main/assets/www/assets/exgif/`.
- `web/assets/exthumb/<id>.webp` — **142 miniaturas WebP** sincronizadas em `android/app/src/main/assets/www/assets/exthumb/`.
- O script `node scripts/sync_exercise_media.mjs` mantém `BUNDLED_EXGIF` e `BUNDLED_EXTHUMB` idênticos em `web/index.html` e `android/app/src/main/assets/www/index.html`, e o workflow `.github/workflows/android-build.yml` valida no APK gerado a paridade byte a byte de `index.html` e `virtius-bridge.js` além dos `142` `exgif` e `142` `exthumb`.

## 2. Assinatura debug estável e secrets por referência (Spark gratuito)

Nenhum secret, chave ou keystore fica salvo no código ou no Git. Todos são lidos exclusivamente por referência:

- **Keystore debug estável (alias `androiddebugkey`, pacote `com.virtius.app`, projeto Firebase Spark `virtius-d28b5`):**
  - `SHA-1`: `B6:24:B3:07:09:B7:E2:35:7A:AC:5E:51:C9:DC:36:77:70:A2:B9:EF`
  - `SHA-256`: `FF:2D:C5:29:B5:33:E2:9D:F1:62:EF:76:EB:86:58:48:B4:5A:E1:F2:B3:5C:4D:20:8B:E2:4E:AB:2F:CC:38:74`
  - O conteúdo em Base64 fica **apenas** no `.env` local gitignored (`VIRTIUS_DEBUG_KEYSTORE_BASE64`) e deve ser cadastrado no secret homônimo do repositório `flamejoso/Virtius` para que o APK do GitHub Actions tenha exatamente esse mesmo SHA-1/SHA-256.
  - Se `VIRTIUS_DEBUG_KEYSTORE_BASE64` estiver ausente no CI: o workflow entra em **fallback documentado** com `::warning::` explícito (ou falha com erro claro ao acionar `workflow_dispatch` com `strict_debug_keystore = true`) e imprime o **SHA-1 / SHA-256** do certificado do APK no log, no resumo do Actions e nas notas da Release.
- **Secrets/vars por referência no GitHub Actions (`flamejoso/Virtius`):**
  - `secrets.GOOGLE_SERVICES_JSON_BASE64` — `google-services.json` do projeto Spark `virtius-d28b5` codificado em Base64.
  - `secrets.VIRTIUS_DEBUG_KEYSTORE_BASE64` — keystore debug estável (alias `androiddebugkey`) em Base64 para SHA fixo.
  - `vars.GOOGLE_WEB_CLIENT_ID` — ID do cliente OAuth Web (também resolvido automaticamente via `default_web_client_id` do `google-services.json` quando presente).
  - `vars.NOESIS_MODEL` *(opcional, padrão `gemini-3.5-flash-lite`)*.
  - Release opcional (`assembleRelease`): `secrets.VIRTIUS_KEYSTORE_BASE64`, `secrets.VIRTIUS_KEYSTORE_PASSWORD`, `secrets.VIRTIUS_KEY_ALIAS` e `secrets.VIRTIUS_KEY_PASSWORD`.

## 3. Camada Unificada Firebase Spark e correções `2.0.3-test`

- **Camada única (`VirtiusFirebase.kt` + `window.VirtiusBackend` em `virtius-bridge.js`):** compartilhada entre o preview do **AI Studio**, a **Web** e o **APK Antigravity**, 100% no plano gratuito **Firebase Spark** (sem Cloud Functions / sem Blaze).
- **Abertura sem tela preta breve:** `launch_screen.xml` + overlay nativo com o emblema **V** em `MainActivity.kt` até `onPageCommitVisible`, cache do WebView mantido entre aberturas da mesma versão e remoção da trava de 1s de fontes no boot web.
- **Card Semana (calendário) na Home sem truncamento:** altura flexível (`height: auto`, `overflow: visible`) e tipografia/círculos responsivos para os 7 dias (`SEG`–`DOM`).
- **IA `noos` (3 avaliações/dia + modo Tester local):** online via Firebase AI Logic (3 avaliações/dia no fuso local do usuário) quando autenticado; no fluxo **Pular → Tester: pular** (`debug`), responde localmente com aviso claro de simulação offline e atalho direto para login.
- **Login Google com diagnóstico de SHA/package:** `NoCredentialException` exibe o `packageName` (`com.virtius.app`) e os hashes `SHA-1` e `SHA-256` reais do APK instalado.

## 4. Roteiro rápido de validação no aparelho

1. Instalar `virtius-v2-test-debug.apk` (`v2.0.3-test`, `versionCode 6`) e conferir abertura imediata com emblema **V** e marcador `v2.0.3-test` na tela de login.
2. Conferir o card **Semana** na Home em telas compactas e normais (todos os 7 dias e bordas inferiores íntegros, sem corte).
3. Testar **Pular → noos → Tester: pular**: conferir resposta local da simulação com aviso explícito de modo Tester e botão **Entrar na conta**.
4. Testar **Login Google** (e confirmar diagnóstico `com.virtius.app` + `SHA-1`/`SHA-256` caso o aparelho não tenha conta Google ou SHA cadastrado) e **E-mail/senha**.
5. Logado, pedir um novo treino na **noos**: conferir pergunta sobre cardio/alongamentos, ordenação **Cardio → Alongamentos/Aquecimentos → Exercícios** e contagem `Avaliação X de 3 usada hoje` no fuso local.

Veja o relatório detalhado função por função em `docs/RELATORIO_SIMULACAO_2.0.3.md`.
