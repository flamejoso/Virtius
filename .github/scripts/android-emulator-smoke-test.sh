#!/usr/bin/env bash
# Smoke test básico do APK debug do VIRTIUS em emulador Android.
# Executado pelo workflow .github/workflows/android-emulator.yml já com o
# emulador ligado. Instala o APK, abre o app, verifica que o processo
# permanece vivo e sem crash, simula rolagem e salva screenshot, logcat e
# hierarquia de UI em $ARTIFACTS_DIR (publicados como artefatos do Actions).
set -euo pipefail

PACKAGE_NAME="${PACKAGE_NAME:-com.virtius.app}"
APK_PATH="${APK_PATH:-android/app/build/outputs/apk/debug/app-debug.apk}"
ARTIFACTS_DIR="${ARTIFACTS_DIR:-artifacts/emulator}"

mkdir -p "$ARTIFACTS_DIR"

log() { echo "==> $*"; }
fail() {
  echo "::error::$*" >&2
  exit 1
}

# O uiautomator às vezes imprime "ERROR: null root node returned by
# UiTestAutomationBridge" e sai com código 0 sem criar o arquivo (janela
# ainda não pronta para acessibilidade). Por isso a hierarquia de UI é
# coletada com retentativas e tratada como evidência opcional: quem decide
# o sucesso do smoke test é processo vivo, activity e ausência de crash,
# com screenshot/logcat sempre salvos.
dump_ui_hierarchy() {
  local attempt
  for attempt in 1 2 3 4 5; do
    adb shell rm -f /sdcard/window_dump.xml >/dev/null 2>&1 || true
    adb shell uiautomator dump /sdcard/window_dump.xml >/dev/null 2>&1 || true
    if adb pull /sdcard/window_dump.xml "$ARTIFACTS_DIR/ui-hierarchy.xml" >/dev/null 2>&1 && [ -s "$ARTIFACTS_DIR/ui-hierarchy.xml" ]; then
      return 0
    fi
    sleep 2
  done
  return 1
}

# Coleta evidências mesmo quando alguma verificação falha, para o artefato
# do Actions sempre trazer screenshot/logcat do momento do problema.
collect_artifacts() {
  adb exec-out screencap -p > "$ARTIFACTS_DIR/screenshot-final.png" 2>/dev/null || true
  adb logcat -d > "$ARTIFACTS_DIR/logcat.txt" 2>/dev/null || true
  adb logcat -d -b crash > "$ARTIFACTS_DIR/logcat-crash.txt" 2>/dev/null || true
  adb shell dumpsys activity activities > "$ARTIFACTS_DIR/activity-dump.txt" 2>/dev/null || true
  adb shell dumpsys window windows 2>/dev/null | grep -E "mCurrentFocus|mFocusedApp" > "$ARTIFACTS_DIR/window-focus.txt" || true
  if [ ! -s "$ARTIFACTS_DIR/ui-hierarchy.xml" ]; then
    dump_ui_hierarchy || true
  fi
}
trap collect_artifacts EXIT

[ -f "$APK_PATH" ] || fail "APK debug não encontrado em $APK_PATH"

log "Aguardando o emulador concluir o boot"
adb wait-for-device
BOOT_COMPLETED=""
for _ in $(seq 1 60); do
  BOOT_COMPLETED="$(adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r' || true)"
  [ "$BOOT_COMPLETED" = "1" ] && break
  sleep 2
done
[ "$BOOT_COMPLETED" = "1" ] || fail "Emulador não concluiu o boot (sys.boot_completed=$BOOT_COMPLETED)"

{
  echo "model=$(adb shell getprop ro.product.model | tr -d '\r')"
  echo "android=$(adb shell getprop ro.build.version.release | tr -d '\r')"
  echo "api=$(adb shell getprop ro.build.version.sdk | tr -d '\r')"
  echo "abi=$(adb shell getprop ro.product.cpu.abi | tr -d '\r')"
  adb shell wm size | tr -d '\r'
} > "$ARTIFACTS_DIR/device-info.txt"
cat "$ARTIFACTS_DIR/device-info.txt"

adb logcat -c || true

# -g concede as permissões de runtime na instalação, para diálogos de
# permissão não bloquearem a tela inicial durante o smoke test.
log "Instalando APK debug: $APK_PATH"
if ! adb install -r -g "$APK_PATH" | tee "$ARTIFACTS_DIR/install.txt"; then
  fail "adb install falhou"
fi
grep -q "Success" "$ARTIFACTS_DIR/install.txt" || fail "adb install não retornou Success"
adb shell pm path "$PACKAGE_NAME" | tee "$ARTIFACTS_DIR/package-path.txt"
grep -q "package:" "$ARTIFACTS_DIR/package-path.txt" || fail "Pacote $PACKAGE_NAME não encontrado após a instalação"

LAUNCHER_ACTIVITY="$(adb shell cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.LAUNCHER "$PACKAGE_NAME" | tr -d '\r' | tail -n 1)"
log "Activity principal resolvida: $LAUNCHER_ACTIVITY"
if [[ "$LAUNCHER_ACTIVITY" == */* ]]; then
  if ! adb shell am start -W -n "$LAUNCHER_ACTIVITY" | tee "$ARTIFACTS_DIR/launch.txt"; then
    log "am start falhou; tentando abrir via monkey"
    adb shell monkey -p "$PACKAGE_NAME" -c android.intent.category.LAUNCHER 1 | tee -a "$ARTIFACTS_DIR/launch.txt"
  fi
else
  adb shell monkey -p "$PACKAGE_NAME" -c android.intent.category.LAUNCHER 1 | tee "$ARTIFACTS_DIR/launch.txt"
fi

log "Aguardando o app abrir"
sleep 10

APP_PID=""
for _ in $(seq 1 15); do
  APP_PID="$(adb shell pidof "$PACKAGE_NAME" 2>/dev/null | tr -d '\r' || true)"
  [ -n "$APP_PID" ] && break
  sleep 2
done
[ -n "$APP_PID" ] || fail "App $PACKAGE_NAME não permaneceu em execução após a abertura (possível crash)"
log "App em execução (pid $APP_PID)"

adb exec-out screencap -p > "$ARTIFACTS_DIR/screenshot.png"
[ -s "$ARTIFACTS_DIR/screenshot.png" ] || fail "Screenshot inicial ficou vazio"

if dump_ui_hierarchy; then
  if grep -q "package=\"$PACKAGE_NAME\"" "$ARTIFACTS_DIR/ui-hierarchy.xml"; then
    log "Tela do app detectada na hierarquia de UI"
  else
    echo "::warning::Hierarquia de UI não mostra $PACKAGE_NAME (pode ser tela do sistema/permissão); confira screenshot.png e ui-hierarchy.xml"
  fi
else
  echo "::warning::Hierarquia de UI indisponível neste emulador (uiautomator sem root node); seguindo com screenshot, activity e logcat"
fi

adb shell dumpsys activity activities | grep -E "topResumedActivity|ResumedActivity" > "$ARTIFACTS_DIR/foreground-activity.txt" || true
cat "$ARTIFACTS_DIR/foreground-activity.txt" || true
if grep -q "$PACKAGE_NAME" "$ARTIFACTS_DIR/foreground-activity.txt"; then
  log "Activity do app em primeiro plano"
else
  echo "::warning::Activity em primeiro plano não é de $PACKAGE_NAME; confira foreground-activity.txt e screenshot.png"
fi

# Interação básica: rolar para cima e voltar, sem depender de textos da UI.
SIZE="$(adb shell wm size | tr -d '\r' | sed -n 's/.*: \([0-9]*\)x\([0-9]*\).*/\1 \2/p' | tail -n 1)"
if [[ "$SIZE" =~ ^[0-9]+\ [0-9]+$ ]]; then
  read -r WIDTH HEIGHT <<< "$SIZE"
  log "Rolando a tela (${WIDTH}x${HEIGHT}) e voltando"
  adb shell input swipe $((WIDTH / 2)) $((HEIGHT * 3 / 4)) $((WIDTH / 2)) $((HEIGHT / 4)) 400
  sleep 2
  adb shell input swipe $((WIDTH / 2)) $((HEIGHT / 4)) $((WIDTH / 2)) $((HEIGHT * 3 / 4)) 400
  sleep 2
  adb exec-out screencap -p > "$ARTIFACTS_DIR/screenshot-after-scroll.png"
  [ -s "$ARTIFACTS_DIR/screenshot-after-scroll.png" ] || fail "Screenshot após rolagem ficou vazio"
fi

APP_PID="$(adb shell pidof "$PACKAGE_NAME" 2>/dev/null | tr -d '\r' || true)"
[ -n "$APP_PID" ] || fail "App $PACKAGE_NAME encerrou durante o smoke test (possível crash)"

adb logcat -d -b crash > "$ARTIFACTS_DIR/logcat-crash.txt" || true
if grep -q "$PACKAGE_NAME" "$ARTIFACTS_DIR/logcat-crash.txt"; then
  cat "$ARTIFACTS_DIR/logcat-crash.txt"
  fail "Crash detectado no logcat para $PACKAGE_NAME"
fi

log "Smoke test do emulador concluído com sucesso"
ls -lh "$ARTIFACTS_DIR"
