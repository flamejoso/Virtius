# APK — estado atual e checklist (`2.0.2-test` → `2.0.3`)

## 1. Mídia dos exercícios — concluída e sincronizada (142 + 142)

- `web/assets/exgif/<id>.webp` — **142 WebP animados** sincronizados em `android/app/src/main/assets/www/assets/exgif/`.
- `web/assets/exthumb/<id>.webp` — **142 miniaturas WebP** sincronizadas em `android/app/src/main/assets/www/assets/exthumb/`.
- O script `node scripts/sync_exercise_media.mjs` mantém `BUNDLED_EXGIF` e `BUNDLED_EXTHUMB` idênticos em `web/index.html` e `android/app/src/main/assets/www/index.html`, e o workflow `.github/workflows/android-build.yml` valida no APK gerado que o HTML bate byte a byte e que os `142` `exgif` e `142` `exthumb` estão embutidos.

## 2. Secrets por referência e assinatura (Spark gratuito, zero valores no repositório)

Nenhum secret, chave ou keystore fica salvo no código ou no Git. Todos são lidos exclusivamente por referência:

- **Para o APK `assembleDebug` (`v2.0.2-test` e `v2.0.3-test`) no GitHub Actions (`flamejoso/Virtius`):**
  - `secrets.GOOGLE_SERVICES_JSON_BASE64` — `google-services.json` do projeto Spark `virtius-d28b5` codificado em Base64.
  - `secrets.VIRTIUS_DEBUG_KEYSTORE_BASE64` *(recomendado para SHA-1 fixo no debug)* — mantém a mesma assinatura debug entre builds do CI para que o Google Sign-In funcione direto no `virtius-v2-test-debug.apk` e permita atualizar o APK por cima sem desinstalar.
  - `vars.GOOGLE_WEB_CLIENT_ID` — ID do cliente OAuth Web (também resolvido automaticamente via `default_web_client_id` do `google-services.json` quando presente).
  - `vars.NOESIS_MODEL` *(opcional, padrão `gemini-3.5-flash-lite`)*.
- **Para o APK `assembleRelease` opcional (`virtius-release.apk`):**
  - `secrets.VIRTIUS_KEYSTORE_BASE64`, `secrets.VIRTIUS_KEYSTORE_PASSWORD`, `secrets.VIRTIUS_KEY_ALIAS` e `secrets.VIRTIUS_KEY_PASSWORD`. Sem eles, o workflow gera normalmente o artifact gratuito `virtius-v2-test-debug-apk` e ignora apenas a etapa de release.

Caso queira gerar um keystore de release localmente (sempre fora do repositório):

```bash
mkdir -p ~/virtius-secrets
keytool -genkeypair -v -keystore ~/virtius-secrets/virtius-release.keystore -alias virtius -keyalg RSA -keysize 2048 -validity 10000
base64 -w0 ~/virtius-secrets/virtius-release.keystore > ~/virtius-secrets/keystore.base64
gh secret set VIRTIUS_KEYSTORE_BASE64 --repo flamejoso/Virtius < ~/virtius-secrets/keystore.base64
gh secret set VIRTIUS_KEY_ALIAS --repo flamejoso/Virtius --body virtius
read -rsp "Senha do keystore: " PW; printf %s "$PW" | gh secret set VIRTIUS_KEYSTORE_PASSWORD --repo flamejoso/Virtius; unset PW; echo
read -rsp "Senha da chave: " PW; printf %s "$PW" | gh secret set VIRTIUS_KEY_PASSWORD --repo flamejoso/Virtius; unset PW; echo
```

Depois, registre os certificados SHA-1/SHA-256 (`keytool -list -v -keystore ~/virtius-secrets/virtius-release.keystore -alias virtius`) em **Configurações do projeto > Seus apps > Android (`com.virtius.app`)** no Console Firebase (`virtius-d28b5`), baixe o `google-services.json` atualizado e atualize `GOOGLE_SERVICES_JSON_BASE64` via `gh secret set`.

## 3. Camada Unificada Firebase Spark e IA `noos` (`2.0.2-test` e evolução `2.0.3`)

- **Camada única (`VirtiusFirebase.kt` + `window.VirtiusBackend` em `virtius-bridge.js`):** compartilhada entre o preview do **AI Studio**, a **Web** e o **APK Antigravity**, 100% no plano gratuito **Firebase Spark** (sem Cloud Functions / sem Blaze).
- **Login Google e E-mail/senha:** Google Sign-In via Jetpack `CredentialManager` (`GetSignInWithGoogleOption` com fallback compatível) e autenticação por e-mail/senha + recuperação de senha + exclusão completa de conta e dados no Spark. *(Confirme no Console Firebase > Authentication > Sign-in method que **Google** e **E-mail/senha** estão ativados.)*
- **IA `noos` (3 avaliações/dia no fuso do usuário):** usa Firebase AI Logic (`gemini-3.5-flash-lite` com failover e App Check), com cota de **3 avaliações diárias no fuso horário da região do usuário** (renovando à meia-noite local) validada no cliente e nas regras `firestore.rules` (`users/{uid}/aiQuota/daily`).
- **Evolução para `2.0.3`:** o workflow `.github/workflows/android-build.yml` lê `versionName` e `versionCode` automaticamente do `output-metadata.json`; ao alterar `versionCode = 6` e `versionName = "2.0.3"` em `android/app/build.gradle.kts`, o push para `flamejoso/Virtius` gera o artifact e publica a release `v2.0.3-test` sem nenhuma mudança manual extra.

## 4. Roteiro rápido de validação no aparelho

1. Instalar `virtius-v2-test-debug.apk` (`v2.0.2-test`) e conferir o marcador `v2.0.2-test` na tela de login.
2. Entrar com **Google** e testar também cadastro/login/recuperação por **e-mail/senha**.
3. Fechar e reabrir o app para confirmar persistência de sessão e carregamento paralelo do perfil/planos/saúde.
4. Na aba **noos**, pedir um novo treino: conferir que a **noos** pergunta sobre cardio e alongamentos/aquecimentos simples, gera o plano ordenado em **Cardio → Alongamentos/Aquecimentos → Exercícios** e contabiliza `Avaliação X de 3 usada hoje` no fuso local (bloqueando na 4ª avaliação do mesmo dia com contagem até meia-noite).
5. Conferir fluidez na rolagem, abertura do catálogo (miniaturas WebP) e prévia de demonstração (GIFs WebP animados).
