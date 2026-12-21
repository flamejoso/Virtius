# APK — pendências exatas (mídia, keystore, testes)

## 1. GIFs/miniaturas dos exercícios — enviados (142+142)

Atualizado em 2026-12-21: mídia enviada para `web/assets/exgif/` e `web/assets/exthumb/` (142 `.webp` cada, extraídos de `virtius-exercise-media.zip` pelo workflow Extract exercise media; zip removido do repo). Histórico em 2026-12-20: não existiam `web/assets/exgif/` nem `web/assets/exthumb/` (só `fonts/` e `img/`), nem em `android/app/src/main/assets/www/assets/`. O `asset-manifest.json` registra `exgifCount: 0` e `exthumbCount: 0`. Por isso o APK sai com 0 GIFs — não é só o HTML exportado.

O que falta enviar (142 + 142, da simulação):

- `web/assets/exgif/<id>.webp` — 142 WebP animados, nome = id do exercício (o mesmo id usado em `EX_GIF`/`assets/exgif/<id>.webp`).
- `web/assets/exthumb/<id>.webp` — 142 miniaturas WebP, mesmo id.

Atenção: o app carrega `.webp`, não `.gif`. Se a origem for `.gif`, converta para WebP animado antes de enviar; `.gif` na pasta é ignorado e gera aviso no build.

Como enviar: GitHub → pasta `web/assets` → Add file → Upload files (ou git), só em `web/`. Não precisa duplicar em `www/` nem editar o HTML: o workflow roda `scripts/sync_exercise_media.mjs`, que copia para `android/.../assets/www/assets/`, reescreve os guards `BUNDLED_EXGIF`/`BUNDLED_EXTHUMB` nos dois `index.html`, atualiza o manifesto e avisa se a contagem for 0. Depois do build, o log da etapa de verificação mostra `exgif no APK: 142 (esperado 142)` e idem `exthumb`, e o build falha se a contagem no APK divergir.

## 2. Keystore de release + SHA-1/SHA-256 — gerar localmente (nunca no repo)

Hoje só existe o secret `GOOGLE_SERVICES_JSON_BASE64`. Faltam `VIRTIUS_KEYSTORE_BASE64`, `VIRTIUS_KEYSTORE_PASSWORD`, `VIRTIUS_KEY_ALIAS` e `VIRTIUS_KEY_PASSWORD`. O workflow e o `build.gradle.kts` já leem esses secrets e, quando presentes, geram e publicam `virtius-release.apk` (+ `.sha256`) na release `v2.0.1-test` e no artefato. Sem eles, só sai o APK debug.

Gere no seu computador (fora do repo; JDK + GitHub CLI, tudo gratuito), sem colar senha em chat:

```bash
mkdir -p ~/virtius-secrets
keytool -genkeypair -v -keystore ~/virtius-secrets/virtius-release.keystore -alias virtius -keyalg RSA -keysize 2048 -validity 10000
```

O `keytool` pede as senhas no terminal — guarde-as num gerenciador de senhas e faça backup offline do keystore. Perder o keystore/senhas = não conseguir atualizar o app com a mesma assinatura.

```bash
base64 -w0 ~/virtius-secrets/virtius-release.keystore > ~/virtius-secrets/keystore.base64
gh secret set VIRTIUS_KEYSTORE_BASE64 --repo flamejoso/Virtius < ~/virtius-secrets/keystore.base64
gh secret set VIRTIUS_KEY_ALIAS --repo flamejoso/Virtius --body virtius
read -rsp "Senha do keystore: " PW; printf %s "$PW" | gh secret set VIRTIUS_KEYSTORE_PASSWORD --repo flamejoso/Virtius; unset PW; echo
read -rsp "Senha da chave: " PW; printf %s "$PW" | gh secret set VIRTIUS_KEY_PASSWORD --repo flamejoso/Virtius; unset PW; echo
```

No macOS, troque o `base64 -w0 ... >` por `base64 -i ~/virtius-secrets/virtius-release.keystore -o ~/virtius-secrets/keystore.base64`.

SHA-1/SHA-256 de release (impressões públicas, podem ser compartilhadas):

```bash
keytool -list -v -keystore ~/virtius-secrets/virtius-release.keystore -alias virtius
```

Cadastre SHA-1 e SHA-256 no Firebase Console → projeto `virtius-d28b5` → Configurações do projeto → Seus apps → Android `com.virtius.app` → Adicionar impressão digital. Baixe o novo `google-services.json`, atualize o secret `GOOGLE_SERVICES_JSON_BASE64` a partir do arquivo (base64 via stdin, como acima) e não commite o JSON. O workflow também imprime SHA-1/SHA-256 do certificado de cada APK (debug e release) no log, para conferência.

Importante: o APK debug do CI é assinado com um debug keystore efêmero do runner, então o SHA-1 muda a cada execução. Login Google no APK debug pode falhar (`DEVELOPER_ERROR`) e instalar por cima de uma versão anterior pode exigir desinstalar. A assinatura estável é a de release acima.

## 3. Login Google/e-mail e Noesis — verificado no código, não no aparelho

- `applicationId com.virtius.app`; Firebase Auth (e-mail/senha, cadastro, reset) e Google via Credential Manager em `FirebaseService.kt`; `GOOGLE_WEB_CLIENT_ID` vem da variável do Actions (já cadastrada) para o `BuildConfig`; `google-services.json` vem do secret já salvo.
- Noesis usa Firebase AI Logic (`NoesisService.kt`, modelo padrão `gemini-3.5-flash-lite`, backend `google-ai`), com limites e mensagens de erro; exige login e rede.
- Nada disso foi afirmado como funcionando no aparelho: falta teste físico.

Testar no aparelho, nesta ordem:

1. Instalar o APK novo (se der conflito de assinatura, desinstalar o anterior) e abrir até a tela de login (glass).
2. Entrar com Google; se der `DEVELOPER_ERROR`, é SHA-1 não cadastrado (ver seção 2) — usar o APK release com SHA cadastrado.
3. Criar conta por e-mail, sair, entrar de novo e testar "esqueci a senha".
4. Fechar e reabrir o app logado (sessão persiste) e sair.
5. Noesis: enviar uma pergunta logado e com rede; repetir sem rede e conferir a mensagem de erro.
6. Catálogo de exercícios: depois de enviar a mídia (seção 1), conferir miniatura no catálogo e GIF animado na prévia.
7. Instalar a próxima versão por cima (mesma assinatura release) sem desinstalar.
