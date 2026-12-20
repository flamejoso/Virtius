# VIRTIUS

Aplicativo Android do **VIRTIUS** (interface Liquid Glass + **NOESIS** online via Firebase AI Logic / Cloud Functions + Firebase Auth E-mail/Google via Credential Manager + Firestore/Storage por usuário + App Check + Android Health Connect).

## Estado da configuração Firebase

O projeto Firebase **Virtius** (`virtius-d28b5`) está no plano gratuito (Spark). O app Android `com.virtius.app` foi registrado; Authentication está habilitado para e-mail/senha e Google; e o Cloud Firestore foi criado em `southamerica-east1` (São Paulo), em modo de produção. `.firebaserc` seleciona esse projeto como `default` para Firebase CLI.

Storage e Cloud Functions exigem upgrade para Blaze neste projeto; não há upgrade configurado. Portanto, upload de avatar no Storage e a opção NOESIS via Cloud Function não ficam prontos apenas com as mudanças deste repositório. Nenhum `google-services.json`, SHA, token App Check, chave Gemini ou credencial de assinatura foi fornecido ou commitado.

### Passos manuais restantes

1. No Console Firebase de `virtius-d28b5`, abra **Configurações do projeto > Seus apps > Android (`com.virtius.app`)**, baixe `google-services.json` e coloque-o em `android/app/google-services.json` (arquivo local ignorado pelo Git).
2. Gere/obtenha os certificados de assinatura e registre os SHA-1 e SHA-256 do app Android em **Configurações do projeto > Seus apps > `com.virtius.app`**. O SHA de debug pode ser obtido com `cd android && ./gradlew signingReport`; o SHA de release depende do keystore de produção. Depois de registrar as impressões, baixe novamente o `google-services.json` atualizado e substitua o arquivo local.
3. Configure `GOOGLE_WEB_CLIENT_ID` com o ID do cliente OAuth do tipo Web do projeto: como variável `GOOGLE_WEB_CLIENT_ID` no GitHub Actions e/ou em `android/local.properties` para builds locais. O Google Sign-In também depende do provedor Google habilitado e dos SHA registrados.
4. Para testes locais de App Check, rode o app debug configurado, obtenha o token de debug no Logcat e registre-o em **App Check > Apps > `com.virtius.app` > Gerenciar tokens de depuração**. O token é de desenvolvimento: não o commit, não o inclua no `google-services.json` nem o publique.
5. Em **App Check**, registre/configure Play Integrity para o app de produção e associe o projeto Google Play quando solicitado. Teste primeiro builds debug e release com seus certificados; só então habilite enforcement dos serviços usados. Release requer o certificado SHA-256 correspondente.
6. Publique somente as regras do Firestore, sem tentar implantar Storage ou Functions: `firebase deploy --only firestore:rules`. `.firebaserc` define o projeto default; confirme o projeto de destino antes de implantar.
7. Para habilitar avatar no Storage ou a NOESIS via Cloud Function, faça upgrade do projeto para Blaze e configure faturamento. Depois crie o bucket do Storage e implante suas regras com `firebase deploy --only storage`. Para a Function opcional, cadastre `GEMINI_API_KEY` diretamente no Firebase Secret Manager (por exemplo, `firebase functions:secrets:set GEMINI_API_KEY`) e implante com `firebase deploy --only functions`. Não coloque a chave no app, no repositório ou em arquivos de configuração.
8. Para release assinado, configure o keystore de produção e registre no GitHub Actions os secrets `VIRTIUS_KEYSTORE_BASE64`, `VIRTIUS_KEYSTORE_PASSWORD`, `VIRTIUS_KEY_ALIAS` e `VIRTIUS_KEY_PASSWORD`. Não versione o keystore nem suas senhas. Sem esses secrets, o CI compila apenas o APK debug e ignora o release.

## Estrutura do projeto

- `web/` — Interface fiel à simulação (`index.html`, `virtius-bridge.js`, fontes locais offline em `assets/fonts/` e imagem de fundo `assets/img/bg-athlete.jpg`), gerada e espelhada em `android/app/src/main/assets/www/` por `scripts/build_web.py`.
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

Com `google-services.json` e os SHA configurados, compile o app e publique as regras do Firestore. Storage e Cloud Functions são opcionais e, neste projeto, dependem do upgrade para Blaze descrito acima:

```bash
npx -y firebase-tools@latest deploy --only firestore:rules
```
