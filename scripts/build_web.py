#!/usr/bin/env python3
"""
Builds web/index.html and android/app/src/main/assets/www/{index.html,virtius-bridge.js}
from the single source of truth virtius-simulacao-2.html without redesigning the UI.
"""
import base64
import hashlib
from pathlib import Path
import re
import shutil
import sys

SRC = Path("/home/antigravity/upload/virtius-simulacao-2.html")
ROOT = Path(__file__).resolve().parents[1]
WEB_DIR = ROOT / "web"
ANDROID_WWW = ROOT / "android/app/src/main/assets/www"


def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise RuntimeError(f"[{label}] Expected exactly 1 match, found {count}")
    return text.replace(old, new, 1)


def replace_rule_declaration(
    text: str, selector: str, old: str, new: str, label: str
) -> str:
    if text.count(selector) != 1:
        raise RuntimeError(f"[{label}] Expected exactly 1 selector, found {text.count(selector)}")
    start = text.index(selector)
    end = text.index("}", start)
    rule = text[start:end]
    if rule.count(old) != 1:
        raise RuntimeError(f"[{label}] Expected exactly 1 declaration, found {rule.count(old)}")
    return text[:start] + rule.replace(old, new, 1) + text[end:]


def extract_bg_photo(html: str, web_dir: Path) -> str:
    m = re.search(r'src="data:image/jpeg;base64,([A-Za-z0-9+/=]+)"', html)
    if not m:
        raise RuntimeError("[bg-photo] Expected embedded JPEG background data URI in source HTML")
    img_bytes = base64.b64decode(m.group(1))
    img_path = web_dir / "assets/img/bg-athlete.jpg"
    img_path.parent.mkdir(parents=True, exist_ok=True)
    img_path.write_bytes(img_bytes)
    return html[: m.start()] + 'src="assets/img/bg-athlete.jpg"' + html[m.end() :]


def sync_web_to_android(web_dir: Path, android_www: Path) -> list[Path]:
    android_www.mkdir(parents=True, exist_ok=True)
    web_files: list[Path] = sorted(p for p in web_dir.rglob("*") if p.is_file())
    expected_rel = {p.relative_to(web_dir) for p in web_files}

    # Remove stale files in Android assets/www not present in web/
    for existing in sorted(p for p in android_www.rglob("*") if p.is_file()):
        rel = existing.relative_to(android_www)
        if rel not in expected_rel:
            existing.unlink()

    for src_file in web_files:
        rel = src_file.relative_to(web_dir)
        dst_file = android_www / rel
        dst_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_file, dst_file)
        if hashlib.sha256(src_file.read_bytes()).digest() != hashlib.sha256(dst_file.read_bytes()).digest():
            raise RuntimeError(f"[sync] SHA-256 mismatch after copying {rel}")
    return web_files


def audit_relative_references(root_dir: Path) -> None:
    index_html = (root_dir / "index.html").read_text(encoding="utf-8")
    refs = set(re.findall(r'(?:src|href)=["\']([^"\']+)["\']', index_html))
    local_refs = sorted(
        r for r in refs
        if not r.startswith(("data:", "http://", "https://", "#", "javascript:", "mailto:"))
    )
    missing = [r for r in local_refs if not (root_dir / r).is_file()]
    if missing:
        raise RuntimeError(f"[audit:{root_dir}] Missing local references in index.html: {missing}")

    # Also verify CSS url(...) references (e.g., fonts.css -> .woff2)
    for css_file in root_dir.rglob("*.css"):
        css_text = css_file.read_text(encoding="utf-8")
        for u in re.findall(r"url\(([^)]+)\)", css_text):
            cleaned = u.strip().strip("'\"")
            if cleaned.startswith(("data:", "http://", "https://")):
                continue
            target = (css_file.parent / cleaned).resolve()
            if not target.is_file():
                raise RuntimeError(f"[audit:{css_file}] Missing CSS asset: {cleaned}")


def main() -> None:
    html = SRC.read_text(encoding="utf-8")

    # 0. Offline fonts & extracted background image (zero external dependency in Android WebView)
    html = replace_once(
        html,
        """  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Barlow+Condensed:ital,wght@1,800;1,900&family=DotGothic16&family=Instrument+Serif:ital@1&family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">""",
        """  <link rel="stylesheet" href="assets/fonts/fonts.css">""",
        "offline-fonts-link",
    )
    html = extract_bg_photo(html, WEB_DIR)

    # 1. Safe area insets for Android edge-to-edge WebView
    html = replace_once(
        html,
        "padding: max(16px, env(safe-area-inset-top, 0px)) max(16px, env(safe-area-inset-right, 0px)) max(16px, env(safe-area-inset-bottom, 0px), var(--bottom-padding, 0px)) max(16px, env(safe-area-inset-left, 0px));",
        "padding: max(16px, env(safe-area-inset-top, 0px), var(--native-sat, 0px)) max(16px, env(safe-area-inset-right, 0px), var(--native-sar, 0px)) max(16px, env(safe-area-inset-bottom, 0px), var(--native-sab, 0px), var(--bottom-padding, 0px)) max(16px, env(safe-area-inset-left, 0px), var(--native-sal, 0px));",
        "safe-area-insets",
    )
    html = replace_rule_declaration(
        html,
        ".spatial-modal-backdrop {",
        "padding: max(16px, env(safe-area-inset-top, 0px)) max(12px, env(safe-area-inset-right, 0px)) max(18px, env(safe-area-inset-bottom, 0px), var(--bottom-padding, 0px)) max(12px, env(safe-area-inset-left, 0px));",
        "padding: max(16px, env(safe-area-inset-top, 0px), var(--native-sat, 0px)) max(12px, env(safe-area-inset-right, 0px), var(--native-sar, 0px)) max(18px, env(safe-area-inset-bottom, 0px), var(--native-sab, 0px), var(--bottom-padding, 0px)) max(12px, env(safe-area-inset-left, 0px), var(--native-sal, 0px));",
        "modal-safe-area",
    )
    html = replace_rule_declaration(
        html,
        ".spatial-window { position:",
        "max-height: calc(100dvh - 32px - env(safe-area-inset-top, 0px) - env(safe-area-inset-bottom, 0px));",
        "max-height: calc(100dvh - 32px - max(env(safe-area-inset-top, 0px), var(--native-sat, 0px)) - max(env(safe-area-inset-bottom, 0px), var(--native-sab, 0px)));",
        "modal-max-height-safe-area",
    )
    html = replace_rule_declaration(
        html,
        ".live-pill { position: absolute;",
        "top: calc(64px + env(safe-area-inset-top, 0px));",
        "top: calc(64px + max(env(safe-area-inset-top, 0px), var(--native-sat, 0px)));",
        "live-pill-safe-area",
    )
    html = replace_rule_declaration(
        html,
        ".end-confirm-backdrop {",
        "padding: max(24px, env(safe-area-inset-top, 0px)) 24px max(24px, env(safe-area-inset-bottom, 0px), var(--bottom-padding, 0px));",
        "padding: max(24px, env(safe-area-inset-top, 0px), var(--native-sat, 0px)) max(24px, env(safe-area-inset-right, 0px), var(--native-sar, 0px)) max(24px, env(safe-area-inset-bottom, 0px), var(--native-sab, 0px), var(--bottom-padding, 0px)) max(24px, env(safe-area-inset-left, 0px), var(--native-sal, 0px));",
        "end-confirm-safe-area",
    )
    html = replace_rule_declaration(
        html,
        ".feel-prompt-backdrop {",
        "padding: max(24px, env(safe-area-inset-top, 0px)) 24px max(24px, env(safe-area-inset-bottom, 0px), var(--bottom-padding, 0px));",
        "padding: max(24px, env(safe-area-inset-top, 0px), var(--native-sat, 0px)) max(24px, env(safe-area-inset-right, 0px), var(--native-sar, 0px)) max(24px, env(safe-area-inset-bottom, 0px), var(--native-sab, 0px), var(--bottom-padding, 0px)) max(24px, env(safe-area-inset-left, 0px), var(--native-sal, 0px));",
        "feel-prompt-safe-area",
    )

    # 2. Login screen brand header: iconmark only (user explicit update: remove slogan + wordmark)
    html = replace_once(
        html,
        """    .auth-brand { display: flex; align-items: center; gap: 10px; z-index: 3; }
    .auth-brand svg { width: 30px; height: 30px; filter: drop-shadow(0 2px 8px rgba(0,0,0,0.45)); }
    .auth-wordmark { font-family: "Barlow Condensed", sans-serif; font-style: italic; font-weight: 900; font-size: 30px; letter-spacing: 0.06em; line-height: 1; text-shadow: 0 3px 14px rgba(0,0,0,0.45); }""",
        """    .auth-brand { display: flex; align-items: center; justify-content: center; padding: 14px 0 6px; z-index: 3; }
    .auth-brand svg { width: 46px; height: 46px; filter: drop-shadow(0 4px 14px rgba(0,0,0,0.52)); }
    .auth-scroll.is-setup .auth-brand { justify-content: flex-start; padding: 2px 0; }
    .auth-scroll.is-setup .auth-brand svg { width: 30px; height: 30px; }""",
        "auth-brand-css",
    )

    html = replace_once(
        html,
        """        <header class="auth-brand">
          <svg viewBox="0 0 739 762" fill="none" aria-hidden="true"><path d="M 704 2 L 445 100 L 507 139 L 267 570 L 213 292 L 3 291 L 153 758 L 319 758 L 666 239 L 736 276 Z" fill="#FFFFFF"></path></svg>
          <span class="auth-wordmark">VIRTIUS</span>
        </header>
        <section class="auth-hero">
          <h1 class="hero-title">VÁ ALÉM<br>DO LIMITE</h1>
          <p class="hero-sub">seu treino, do seu jeito.</p>
        </section>""",
        """        <header class="auth-brand" aria-label="VIRTIUS">
          <svg viewBox="0 0 739 762" fill="none" role="img" aria-label="VIRTIUS"><path d="M 704 2 L 445 100 L 507 139 L 267 570 L 213 292 L 3 291 L 153 758 L 319 758 L 666 239 L 736 276 Z" fill="#FFFFFF"></path></svg>
        </header>""",
        "auth-brand-html",
    )

    # 3. Auth legal text updated for real app
    html = replace_once(
        html,
        """<p class="auth-legal">Ao continuar, você aceita os Termos e a Política de Privacidade.<br>Simulação: nenhum dado sai deste aparelho.</p>""",
        """<p class="auth-legal">Ao continuar, você aceita os Termos e a Política de Privacidade.<br>Seus dados ficam protegidos na sua conta VIRTIUS.</p>""",
        "auth-legal-text",
    )

    # 4. Load virtius-bridge.js before main inline script
    html = replace_once(
        html,
        "  <script>\n    (function () {",
        "  <script src=\"virtius-bridge.js\"></script>\n  <script>\n    (function () {",
        "bridge-script-tag",
    )

    # 5. Wire real Android Health Connect metrics into renderHealthData & #healthConnectBtn
    html = replace_once(
        html,
        """      let healthConnected = false;""",
        """      let healthConnected = false;
      let hcNativeMetrics = null;""",
        "hc-metrics-var",
    )

    html = replace_once(
        html,
        """      function renderHealthData() {
        const on = healthConnected;
        const watch = firstSourceLabel('watch');
        const app = firstSourceLabel('app');
        const main = watch || app;
        document.getElementById('healthRecoveryValue').textContent = on ? '86%' : '0%';
        document.getElementById('healthRecoveryBar').style.width = on ? '86%' : '0%';
        document.getElementById('healthRecoverySub').textContent = on ? 'Pronto pra treinar' : 'Sem dados';
        document.querySelectorAll('.health-week-bar').forEach((b) => { b.style.height = on ? b.dataset.h + 'px' : '4px'; });
        if (manualSleepHours) {
          document.getElementById('healthSleepValue').textContent = fmtSleepHours(manualSleepHours);
          document.getElementById('healthSleepSub').textContent = 'Registrado por você · meta ' + sleepDurationText();
        } else {
          document.getElementById('healthSleepValue').textContent = on ? '7h24' : '0h00';
          document.getElementById('healthSleepSub').textContent = on ? 'Meta ' + sleepDurationText() + ' · dormiu 23:41' : 'Sem dados';
        }
        document.getElementById('healthStepsValue').textContent = on ? '8.432' : '0';
        document.getElementById('healthStepsSub').textContent = on ? 'Meta 10.000' : 'Sem dados';
        document.getElementById('healthHrValue').textContent = on ? '58' : '0';
        document.getElementById('healthHrSub').textContent = on ? 'Média da semana: 60' : 'Sem dados';
        // Peso editado no widget vale mais que o sincronizado; apagar o
        // manual volta a mostrar o da fonte (ou zero, sem fonte).
        if (manualWeightKg) {
          document.getElementById('healthWeightValue').textContent = manualWeightKg.toFixed(1).replace('.', ',');
          document.getElementById('healthWeightSub').textContent = 'Registrado por você';
        } else if (on) {
          document.getElementById('healthWeightValue').textContent = '72,4';
          document.getElementById('healthWeightSub').textContent = 'Hoje';
        } else {
          document.getElementById('healthWeightValue').textContent = '0,0';
          document.getElementById('healthWeightSub').textContent = 'Sem registro ainda';
        }
      }""",
        """      function renderHealthData() {
        const on = healthConnected;
        const nativeApp = window.VirtiusBackend && window.VirtiusBackend.isNative();
        const m = hcNativeMetrics;
        const recPct = nativeApp
          ? (on && m && typeof m.recoveryPct === 'number' ? m.recoveryPct : 0)
          : (on ? 86 : 0);
        document.getElementById('healthRecoveryValue').textContent = recPct + '%';
        document.getElementById('healthRecoveryBar').style.width = recPct + '%';
        document.getElementById('healthRecoverySub').textContent = recPct > 0 ? 'Pronto pra treinar' : 'Sem dados';
        document.querySelectorAll('.health-week-bar').forEach((b) => { b.style.height = (recPct > 0) ? b.dataset.h + 'px' : '4px'; });
        if (manualSleepHours) {
          document.getElementById('healthSleepValue').textContent = fmtSleepHours(manualSleepHours);
          document.getElementById('healthSleepSub').textContent = 'Registrado por você · meta ' + sleepDurationText();
        } else if (on && nativeApp) {
          if (m && m.sleepHours > 0) {
            document.getElementById('healthSleepValue').textContent = fmtSleepHours(m.sleepHours);
            document.getElementById('healthSleepSub').textContent = 'Meta ' + sleepDurationText() + (m.sleepBedtime ? ' · dormiu ' + m.sleepBedtime : ' · Health Connect');
          } else {
            document.getElementById('healthSleepValue').textContent = '0h00';
            document.getElementById('healthSleepSub').textContent = 'Sem registro no Health Connect';
          }
        } else {
          document.getElementById('healthSleepValue').textContent = on ? '7h24' : '0h00';
          document.getElementById('healthSleepSub').textContent = on ? 'Meta ' + sleepDurationText() + ' · dormiu 23:41' : 'Sem dados';
        }
        const stepsVal = nativeApp ? (on && m && m.steps > 0 ? m.steps : 0) : (on ? 8432 : 0);
        document.getElementById('healthStepsValue').textContent = stepsVal > 0 ? stepsVal.toLocaleString('pt-BR') : '0';
        document.getElementById('healthStepsSub').textContent = stepsVal > 0 ? 'Meta 10.000' : 'Sem dados';
        const hrVal = nativeApp ? (on && m && m.heartRateBpm > 0 ? Math.round(m.heartRateBpm) : 0) : (on ? 58 : 0);
        document.getElementById('healthHrValue').textContent = String(hrVal);
        document.getElementById('healthHrSub').textContent = hrVal > 0
          ? (m && m.heartRateWeekAvg > 0 ? 'Média da semana: ' + Math.round(m.heartRateWeekAvg) : 'Health Connect')
          : 'Sem dados';
        // Peso editado no widget vale mais que o sincronizado; apagar o
        // manual volta a mostrar o da fonte (ou zero, sem fonte).
        if (manualWeightKg) {
          document.getElementById('healthWeightValue').textContent = manualWeightKg.toFixed(1).replace('.', ',');
          document.getElementById('healthWeightSub').textContent = 'Registrado por você';
        } else if (on && nativeApp && m && m.weightKg > 0) {
          document.getElementById('healthWeightValue').textContent = Number(m.weightKg).toFixed(1).replace('.', ',');
          document.getElementById('healthWeightSub').textContent = 'Health Connect';
        } else if (on && !nativeApp) {
          document.getElementById('healthWeightValue').textContent = '72,4';
          document.getElementById('healthWeightSub').textContent = 'Hoje';
        } else {
          document.getElementById('healthWeightValue').textContent = '0,0';
          document.getElementById('healthWeightSub').textContent = 'Sem registro ainda';
        }
      }""",
        "render-health-data",
    )

    html = replace_once(
        html,
        """      document.getElementById('healthConnectBtn').addEventListener('click', () => {
        if (connectedSources.has('health-connect')) connectedSources.delete('health-connect');
        else connectedSources.set('health-connect', { id: 'health-connect', kind: 'app', label: 'Health Connect', provider: 'google', scopes: ['sleep', 'steps', 'heart-rate', 'weight', 'workouts'], oauthState: 'authorized' });
        healthConnected = connectedSources.size > 0;
        renderSyncStatus();
        renderHealthData();
        renderWeightGoal();
      });""",
        """      document.getElementById('healthConnectBtn').addEventListener('click', async () => {
        if (window.VirtiusBackend && window.VirtiusBackend.isNative()) {
          if (connectedSources.has('health-connect')) {
            await window.VirtiusBackend.healthConnectDisconnect();
            connectedSources.delete('health-connect');
            hcNativeMetrics = null;
          } else {
            const res = await window.VirtiusBackend.healthConnectRequest();
            if (res && res.connected) {
              hcNativeMetrics = res.metrics || null;
              connectedSources.set('health-connect', { id: 'health-connect', kind: 'app', label: 'Health Connect', provider: 'google', scopes: ['sleep', 'steps', 'heart-rate', 'weight', 'workouts'], oauthState: 'authorized' });
              if (!heightCm && hcNativeMetrics && hcNativeMetrics.heightCm >= 100 && hcNativeMetrics.heightCm <= 250) {
                heightCm = Math.round(hcNativeMetrics.heightCm);
              }
            } else {
              document.getElementById('healthSyncSummary').textContent = (res && (res.message || res.error)) || 'Permissão do Health Connect não concedida.';
            }
          }
          healthConnected = connectedSources.size > 0;
          renderSyncStatus();
          renderHealthData();
          renderWeightGoal();
          if (typeof scheduleCloudSync === 'function') scheduleCloudSync('health');
          return;
        }
        if (connectedSources.has('health-connect')) connectedSources.delete('health-connect');
        else connectedSources.set('health-connect', { id: 'health-connect', kind: 'app', label: 'Health Connect', provider: 'google', scopes: ['sleep', 'steps', 'heart-rate', 'weight', 'workouts'], oauthState: 'authorized' });
        healthConnected = connectedSources.size > 0;
        renderSyncStatus();
        renderHealthData();
        renderWeightGoal();
      });""",
        "health-connect-btn",
    )

    html = replace_once(
        html,
        """      function currentWeightKg() {
        if (manualWeightKg) return manualWeightKg;
        if (healthConnected) return 72.4;
        return null;
      }""",
        """      function currentWeightKg() {
        if (manualWeightKg) return manualWeightKg;
        if (window.VirtiusBackend && window.VirtiusBackend.isNative()) {
          if (healthConnected && hcNativeMetrics && hcNativeMetrics.weightKg > 0) return Number(hcNativeMetrics.weightKg);
          return null;
        }
        if (healthConnected) return 72.4;
        return null;
      }""",
        "current-weight-kg",
    )

    # 6. Native Share & File Download & Clipboard
    html = replace_once(
        html,
        """        if (navigator.share) {
          try { await navigator.share({ title: 'VIRTIUS', text }); return; }
          catch (e) { if (e && e.name === 'AbortError') return; }
        }""",
        """        if (window.VirtiusBackend && window.VirtiusBackend.isNative()) {
          await window.VirtiusBackend.shareText('VIRTIUS', text);
          return;
        }
        if (navigator.share) {
          try { await navigator.share({ title: 'VIRTIUS', text }); return; }
          catch (e) { if (e && e.name === 'AbortError') return; }
        }""",
        "native-share-workout",
    )

    html = replace_once(
        html,
        """        try {
          await navigator.clipboard.writeText(textEl.value.trim());
          sharePlanNote('Código copiado ✓ Mande pra um amigo ou poste onde quiser.');
        } catch (e) {
          textEl.focus();
          textEl.select();
          sharePlanNote('Selecionei o código: copie manualmente.');
        }""",
        """        try {
          if (window.VirtiusBackend && window.VirtiusBackend.isNative()) {
            const r = await window.VirtiusBackend.copyText(textEl.value.trim());
            if (r && r.ok) { sharePlanNote('Código copiado ✓ Mande pra um amigo ou poste onde quiser.'); return; }
          }
          await navigator.clipboard.writeText(textEl.value.trim());
          sharePlanNote('Código copiado ✓ Mande pra um amigo ou poste onde quiser.');
        } catch (e) {
          textEl.focus();
          textEl.select();
          sharePlanNote('Selecionei o código: copie manualmente.');
        }""",
        "native-copy-plan",
    )

    html = replace_once(
        html,
        """      document.getElementById('downloadPlanBtn').addEventListener('click', () => {
        const data = exportPlanData(noesisSlot);
        const slug = data.title.toLowerCase().normalize('NFD').replace(/[\\u0300-\\u036f]/g, '')
          .replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '') || 'plano';
        const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });""",
        """      document.getElementById('downloadPlanBtn').addEventListener('click', async () => {
        const data = exportPlanData(noesisSlot);
        const slug = data.title.toLowerCase().normalize('NFD').replace(/[\\u0300-\\u036f]/g, '')
          .replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '') || 'plano';
        const filename = 'virtius-plano-' + slug + '.json';
        const jsonStr = JSON.stringify(data, null, 2);
        if (window.VirtiusBackend && window.VirtiusBackend.isNative()) {
          const res = await window.VirtiusBackend.exportPlanFile(filename, jsonStr);
          sharePlanNote((res && res.message) || ('Arquivo "' + filename + '" pronto para compartilhar ou salvar.'));
          return;
        }
        const blob = new Blob([jsonStr], { type: 'application/json' });""",
        "native-export-plan-file",
    )

    # 7. Avatar upload/delete sync to Firebase Storage
    html = replace_once(
        html,
        """            setAvatar(canvas.toDataURL('image/jpeg', 0.85));
            document.getElementById('avatarNote').textContent = 'Foto salva neste aparelho ✓';""",
        """            const jpegUrl = canvas.toDataURL('image/jpeg', 0.85);
            setAvatar(jpegUrl);
            document.getElementById('avatarNote').textContent = 'Foto salva ✓';
            if (typeof syncAvatarToCloud === 'function') syncAvatarToCloud(jpegUrl);""",
        "avatar-upload-hook",
    )

    html = replace_once(
        html,
        """      document.getElementById('avatarRemoveBtn').addEventListener('click', () => {
        setAvatar(null);
        document.getElementById('avatarNote').textContent = 'Foto removida.';
      });""",
        """      document.getElementById('avatarRemoveBtn').addEventListener('click', () => {
        setAvatar(null);
        document.getElementById('avatarNote').textContent = 'Foto removida.';
        if (typeof deleteAvatarFromCloud === 'function') deleteAvatarFromCloud();
      });""",
        "avatar-remove-hook",
    )

    # 8. Real online NOESIS AI in ask(q) — honest error, 1/24h lock, no fake AI
    html = replace_once(
        html,
        """      function ask(q) {
        if (!q.trim()) return;
        bubble(q, true);
        const typing = bubble('…', false);
        setTimeout(() => { typing.remove(); replyCard(q); thread.scrollTop = thread.scrollHeight; }, 500);
      }""",
        """      function buildNoesisContext() {
        const w = noesisWorkout();
        const name = document.getElementById('profileNameInput').value.trim() || 'Atleta';
        return {
          profile: {
            name,
            objective: selectedObjective || '',
            modalities: selectedModalities.slice(),
            level: npLevel,
            weeklyGoal,
            division: slotDays('main').length,
            trainingTime: routineTimes.training,
            limitations: limitationsLabel() || 'Nenhuma'
          },
          currentSlot: {
            id: slotOf(currentWorkout),
            title: slotMeta(slotOf(currentWorkout)).title,
            kind: slotMeta(slotOf(currentWorkout)).kind,
            slotsUsed: SLOTS.length,
            maxFreeSlots: 3,
            slots: SLOTS.map((s) => ({ id: s.id, title: s.title, kind: s.kind }))
          },
          principalUnedited: principalUnedited(),
          currentWorkout: {
            key: currentWorkout,
            title: w.title,
            sub: w.sub,
            exercises: w.ex.map((e) => ({
              name: e.name, sets: e.sets, repMin: e.repMin, repMax: e.repMax, weight: e.weight || 0, rest: e.rest || 60
            }))
          },
          week: { progress: document.getElementById('semanaGoalLed').textContent }
        };
      }
      function renderNoesisErrorCard(res, originalPrompt) {
        const card = aiCard();
        const code = (res && res.code) || 'UNAVAILABLE';
        if (code === 'QUOTA_24H') {
          aiHead(card, 'Avaliação de hoje já usada', 'Limite: 1 avaliação da NOESIS a cada 24h');
          card.appendChild(aiEl('div', 'ai-note',
            (res.error || 'Você já usou sua avaliação da NOESIS nas últimas 24h.')
            + (res.retryAfterText ? ' Libera novamente em ' + res.retryAfterText + '.' : '')));
          const actions = aiActions(card);
          actions.appendChild(aiAction('Abrir Planos', true, () => openPlans()));
          actions.appendChild(aiAction('Ver Treinos', false, () => { setDock('workouts'); openWorkout(currentWorkout); }));
        } else if (code === 'AUTH_REQUIRED') {
          aiHead(card, 'Entre na sua conta', 'NOESIS online precisa de login ativo');
          card.appendChild(aiEl('div', 'ai-note',
            res.error || 'Você entrou pelo modo de teste sem conta. Faça login com e-mail ou Google para usar a NOESIS online.'));
          const actions = aiActions(card);
          actions.appendChild(aiAction('Ir para o login', true, () => { closeModal(); showAuthLogin(); }));
        } else {
          aiHead(card, 'NOESIS indisponível agora', 'Não fingimos resposta sem a IA online');
          card.appendChild(aiEl('div', 'ai-note',
            (res && res.error) || 'Não consegui falar com a NOESIS online. Confira sua internet ou a configuração do Firebase e tente de novo.'));
          const actions = aiActions(card);
          actions.appendChild(aiAction('Tentar de novo', true, () => ask(originalPrompt)));
        }
        thread.scrollTop = thread.scrollHeight;
        return card;
      }
      function renderOnlineNoesisResponse(res) {
        if (res && res.plan && Array.isArray(res.plan.days) && res.plan.days.length) {
          const safeDays = res.plan.days.slice(0, 5).map((d) => ({
            sub: String((d && d.sub) || 'Treino NOESIS').slice(0, 60),
            ex: (Array.isArray(d && d.ex) ? d.ex : []).slice(0, 10).map((e) => ({
              name: String((e && e.name) || 'Exercício').slice(0, 60),
              sets: Math.min(8, Math.max(1, Number(e && e.sets) || 3)),
              repMin: Math.min(120, Math.max(1, Number(e && e.repMin) || 10)),
              repMax: Math.min(180, Math.max(1, Number(e && e.repMax) || 12))
            })).filter((e) => e.name)
          })).filter((d) => d.ex.length);
          if (safeDays.length) {
            if (res.reply) bubble(res.reply, false);
            const req = {
              title: String(res.plan.title || 'Plano NOESIS').slice(0, 24),
              kind: res.plan.kind === 'calistenia' ? 'calistenia' : 'extra',
              badge: String(res.plan.badge || 'NOESIS').slice(0, 14),
              context: String(res.plan.context || 'montado pela NOESIS online').slice(0, 50),
              levelLabel: String(res.plan.levelLabel || (HOME_PATTERNS[npLevel] && HOME_PATTERNS[npLevel].label) || 'Personalizado'),
              plan: {
                rest: Math.min(240, Math.max(20, Number(res.plan.rest) || 60)),
                days: safeDays,
                adaptNote: res.plan.adaptNote ? String(res.plan.adaptNote).slice(0, 220) : ''
              }
            };
            const planCard = showAiPlanCard(req);
            if (res.quotaMessage) planCard.appendChild(aiEl('div', 'ai-note', res.quotaMessage));
            return planCard;
          }
        }
        const card = aiCard();
        aiHead(card, String((res && res.title) || 'NOESIS'), String((res && res.subtitle) || 'Resposta online'));
        if (res && res.reply) card.appendChild(aiEl('div', 'ai-note', String(res.reply)));
        if (res && res.quotaMessage) card.appendChild(aiEl('div', 'ai-note', String(res.quotaMessage)));
        const actions = aiActions(card);
        const w = noesisWorkout();
        if (w && w.ex.length) {
          actions.appendChild(aiAction('Ajustar carga', true, () => showExerciseCard(w.ex.find((e) => e.weight > 0) || w.ex[0], currentWorkout)));
        }
        actions.appendChild(aiAction('Ver semana', false, () => showWeekCard()));
        actions.appendChild(aiAction('Abrir Planos', false, () => openPlans()));
        thread.scrollTop = thread.scrollHeight;
        return card;
      }
      async function ask(q) {
        const prompt = String(q || '').trim();
        if (!prompt) return;
        bubble(prompt, true);
        const typing = bubble('Pensando…', false);
        try {
          if (window.VirtiusBackend && window.VirtiusBackend.isNative()) {
            const res = await window.VirtiusBackend.askNoesis(prompt, buildNoesisContext());
            typing.remove();
            if (res && res.ok) renderOnlineNoesisResponse(res);
            else renderNoesisErrorCard(res, prompt);
            thread.scrollTop = thread.scrollHeight;
            return;
          }
          typing.remove();
          renderNoesisErrorCard({
            ok: false,
            code: 'NOT_CONFIGURED',
            error: 'A NOESIS online funciona no app Android conectado ao Firebase (Firebase AI Logic / Cloud Function). Nenhuma resposta simulada foi gerada.'
          }, prompt);
        } catch (err) {
          typing.remove();
          renderNoesisErrorCard({
            ok: false,
            code: 'UNAVAILABLE',
            error: 'Falha de comunicação com a NOESIS online. Tente novamente.'
          }, prompt);
        }
        thread.scrollTop = thread.scrollHeight;
      }""",
        "noesis-online-ask",
    )

    # 9. Real Firebase Auth, Google Credential Manager, Test-Only Skip Button, Firestore Sync
    auth_old = """      document.getElementById('authContinueBtn').addEventListener('click', enterApp);
      // Pular login (só teste): mesmo enterApp de quem já tem conta,
      // sem criar conta, sem personalizar e sem apagar dados atuais.
      document.getElementById('authSkipLoginBtn').addEventListener('click', enterApp);
      document.getElementById('authGoogleBtn').addEventListener('click', () => {
        // Google não pula a personalização de quem ainda não tem conta:
        // conta existente entra direto, conta nova personaliza primeiro.
        syncAuthContinue();
        authLoginCard.hidden = true;
        authSetupCard.hidden = true;
        authGoogleCard.hidden = false;
        document.querySelector('.auth-scroll').classList.add('is-setup');
        document.querySelector('.auth-scroll').scrollTop = 0;
      });
      document.getElementById('authGoogleBackBtn').addEventListener('click', showAuthLogin);
      document.getElementById('authGoogleExistingBtn').addEventListener('click', enterApp);
      document.getElementById('authGoogleNewBtn').addEventListener('click', () => openAuthSetup('google'));
      document.getElementById('authLoginForm').addEventListener('submit', (e) => {
        e.preventDefault();
        const email = document.getElementById('authLoginEmail');
        const pass = document.getElementById('authLoginPassword');
        email.classList.toggle('is-invalid', !validEmail(email.value));
        pass.classList.toggle('is-invalid', pass.value.length < 6);
        if (!validEmail(email.value)) { authError('authLoginError', 'Confira o e-mail: falta algo depois do @.'); email.focus(); return; }
        if (pass.value.length < 6) { authError('authLoginError', 'A senha tem pelo menos 6 caracteres.'); pass.focus(); return; }
        authError('authLoginError', '');
        enterApp();
      });
      document.getElementById('authForgotBtn').addEventListener('click', () => {
        const email = document.getElementById('authLoginEmail');
        const note = document.getElementById('authLoginNote');
        if (!validEmail(email.value)) {
          authError('authLoginError', 'Digite seu e-mail acima pra recuperar a senha.');
          note.hidden = true;
          email.focus();
          return;
        }
        authError('authLoginError', '');
        note.textContent = 'Na versão final, o link de recuperação vai pra ' + email.value.trim() + '. Na simulação, entre com Google ou crie uma conta.';
        note.hidden = false;
      });
      document.getElementById('logoutBtn').addEventListener('click', () => {
        closeModal();
        showAuthLogin();
      });"""

    auth_new = """      let activeAuthUser = null;
      let pendingAvatarDataUrl = null;
      let cloudSyncTimers = {};

      function collectProfilePayload(onboardingDone) {
        let personal = null;
        try { personal = JSON.parse(localStorage.getItem(ONBOARDING_KEY) || 'null'); } catch (e) {}
        return {
          name: document.getElementById('profileNameInput').value.trim() || (personal && personal.name) || 'Atleta',
          email: (activeAuthUser && activeAuthUser.email) || (personal && personal.email) || '',
          provider: (activeAuthUser && activeAuthUser.provider) || (personal && personal.provider) || 'email',
          age: (personal && personal.age) ? Number(personal.age) || null : null,
          objective: selectedObjective || null,
          modalities: selectedModalities.slice(),
          level: npLevel || (personal && personal.level) || 'intermediario',
          levelLabel: (personal && personal.levelLabel) || (HOME_PATTERNS[npLevel] && HOME_PATTERNS[npLevel].label) || 'Intermediário',
          weeklyGoal,
          division: slotDays('main').length || 3,
          routineTimes: Object.assign({}, routineTimes),
          weightKg: manualWeightKg,
          heightCm: heightCm,
          goalWeightKg: goalWeightKg,
          limits: selectedLimits.slice(),
          limitText: limitText || '',
          avatarUrl: (activeAuthUser && activeAuthUser.photoUrl) || null,
          onboardingCompleted: onboardingDone !== false,
          uiPrefs: Object.assign({}, uiPrefs.widgets)
        };
      }

      function collectHealthPayload() {
        return JSON.stringify({
          manualWeightKg, goalWeightKg, heightCm, manualSleepHours,
          healthWaterMl, waterGoalMl, waterCupMl, waterBottleMl,
          waterHistory: waterHistory.slice(-20),
          waterAlert, routineTimes
        });
      }

      function scheduleCloudSync(scope) {
        if (!activeAuthUser || !window.VirtiusBackend || !window.VirtiusBackend.isNative()) return;
        clearTimeout(cloudSyncTimers[scope]);
        cloudSyncTimers[scope] = setTimeout(() => {
          if (!activeAuthUser) return;
          if (scope === 'profile' || scope === 'all') {
            window.VirtiusBackend.saveProfile(collectProfilePayload(true));
          }
          if (scope === 'plans' || scope === 'all') {
            window.VirtiusBackend.savePlans(JSON.stringify(snapshotProgress(false)), SLOTS.length);
          }
          if (scope === 'history' || scope === 'all') {
            window.VirtiusBackend.saveHistory(JSON.stringify(COMPLETED_LOGS), JSON.stringify(FEELINGS));
          }
          if (scope === 'health' || scope === 'all') {
            window.VirtiusBackend.saveHealth(collectHealthPayload());
          }
        }, 600);
      }

      async function syncAvatarToCloud(jpegDataUrl) {
        pendingAvatarDataUrl = jpegDataUrl;
        if (!activeAuthUser || !window.VirtiusBackend || !window.VirtiusBackend.isNative()) return;
        const res = await window.VirtiusBackend.uploadAvatar(jpegDataUrl);
        if (res && res.ok && res.avatarUrl) {
          activeAuthUser.photoUrl = res.avatarUrl;
          document.getElementById('avatarNote').textContent = 'Foto salva na sua conta ✓';
          scheduleCloudSync('profile');
        }
      }

      async function deleteAvatarFromCloud() {
        pendingAvatarDataUrl = null;
        if (!activeAuthUser || !window.VirtiusBackend || !window.VirtiusBackend.isNative()) return;
        await window.VirtiusBackend.deleteAvatar();
        activeAuthUser.photoUrl = null;
        scheduleCloudSync('profile');
      }

      function applyCloudBundle(bundle) {
        if (!bundle || !bundle.ok) return;
        const p = bundle.profile;
        if (p) {
          if (p.name) {
            document.getElementById('profileNameInput').value = p.name;
            document.getElementById('topProfileName').textContent = p.name;
          }
          if (typeof p.weeklyGoal === 'number' && p.weeklyGoal >= 1 && p.weeklyGoal <= 7) {
            weeklyGoal = p.weeklyGoal;
            document.querySelectorAll('.goal-pill').forEach((x) =>
              x.classList.toggle('is-active', Number(x.dataset.goal) === weeklyGoal));
          }
          if (Array.isArray(p.modalities)) {
            selectedModalities = p.modalities.filter((m) => m === 'Musculação' || m === 'Calistenia');
            try { localStorage.setItem(MODALITY_KEY, JSON.stringify(selectedModalities)); } catch (e) {}
          }
          if (p.objective) selectedObjective = p.objective;
          renderModalityObjective();
          if (Array.isArray(p.limits)) selectedLimits = p.limits.filter((k) => LIMIT_LABELS[k]);
          if (typeof p.limitText === 'string') limitText = p.limitText.slice(0, 80);
          renderLimitations();
          if (p.routineTimes && typeof p.routineTimes === 'object') {
            if (/^\\d{2}:\\d{2}$/.test(p.routineTimes.training || '')) routineTimes.training = p.routineTimes.training;
            if (/^\\d{2}:\\d{2}$/.test(p.routineTimes.sleep || '')) routineTimes.sleep = p.routineTimes.sleep;
            if (/^\\d{2}:\\d{2}$/.test(p.routineTimes.wake || '')) routineTimes.wake = p.routineTimes.wake;
            renderRoutineTimes();
          }
          if (typeof p.weightKg === 'number') manualWeightKg = p.weightKg;
          if (typeof p.goalWeightKg === 'number') goalWeightKg = p.goalWeightKg;
          if (typeof p.heightCm === 'number') heightCm = Math.round(p.heightCm);
          if (p.level && HOME_PATTERNS[p.level]) { npLevel = p.level; npCustom.level = p.level; }
          if (p.avatarUrl) {
            if (activeAuthUser) activeAuthUser.photoUrl = p.avatarUrl;
            renderAvatar(p.avatarUrl);
          }
          if (p.uiPrefs && typeof p.uiPrefs === 'object') {
            Object.keys(uiPrefs.widgets).forEach((k) => {
              if (typeof p.uiPrefs[k] === 'boolean') uiPrefs.widgets[k] = p.uiPrefs[k];
            });
            applyUiPrefs();
          }
          const personal = {
            name: p.name || '', email: p.email || '', provider: p.provider || 'email',
            age: p.age ? String(p.age) : '', height: p.heightCm ? String(Math.round(p.heightCm)) : '',
            level: p.level || 'intermediario', levelLabel: p.levelLabel || '',
            goal: weeklyGoal, division: p.division || 3
          };
          try { localStorage.setItem(ONBOARDING_KEY, JSON.stringify(personal)); } catch (e) {}
          renderPersonalLine(personal);
        }
        if (bundle.plans && bundle.plans.payload) {
          try {
            applyProgress(JSON.parse(bundle.plans.payload), false);
            persistWorkouts();
            renderCarousel(slotDays(homeSlot)[0] || 'A');
          } catch (e) {}
        }
        if (bundle.history) {
          try {
            if (bundle.history.logsJson) {
              const parsedLogs = JSON.parse(bundle.history.logsJson);
              if (parsedLogs && typeof parsedLogs === 'object') {
                Object.keys(COMPLETED_LOGS).forEach((k) => delete COMPLETED_LOGS[k]);
                Object.assign(COMPLETED_LOGS, parsedLogs);
                localStorage.setItem(LOGS_KEY, JSON.stringify(COMPLETED_LOGS));
              }
            }
            if (bundle.history.feelingsJson) {
              const parsedFeel = JSON.parse(bundle.history.feelingsJson);
              if (parsedFeel && typeof parsedFeel === 'object') {
                Object.keys(FEELINGS).forEach((k) => delete FEELINGS[k]);
                Object.assign(FEELINGS, parsedFeel);
                localStorage.setItem(FEELINGS_KEY, JSON.stringify(FEELINGS));
              }
            }
          } catch (e) {}
        }
        if (bundle.health && bundle.health.payload) {
          try {
            const h = JSON.parse(bundle.health.payload);
            if (typeof h.manualWeightKg === 'number') manualWeightKg = h.manualWeightKg;
            if (typeof h.goalWeightKg === 'number') goalWeightKg = h.goalWeightKg;
            if (typeof h.heightCm === 'number') heightCm = Math.round(h.heightCm);
            if (typeof h.manualSleepHours === 'number') manualSleepHours = h.manualSleepHours;
            if (typeof h.healthWaterMl === 'number') healthWaterMl = h.healthWaterMl;
            if (typeof h.waterGoalMl === 'number') waterGoalMl = h.waterGoalMl;
            if (typeof h.waterCupMl === 'number') waterCupMl = h.waterCupMl;
            if (typeof h.waterBottleMl === 'number') waterBottleMl = h.waterBottleMl;
            if (Array.isArray(h.waterHistory)) { waterHistory.length = 0; h.waterHistory.forEach((x) => waterHistory.push(x)); }
            if (h.waterAlert && typeof h.waterAlert === 'object') Object.assign(waterAlert, h.waterAlert);
            renderHealthWater();
            renderWaterAlert();
          } catch (e) {}
        }
        renderHealthData();
        renderWeightGoal();
        renderSemana();
        renderNoesisContext();
      }

      // Remove completamente o botão "Pular login e testar" em builds de produção
      const skipBtnEl = document.getElementById('authSkipLoginBtn');
      const virtiusCfg = window.VirtiusBackend ? window.VirtiusBackend.getConfig() : { allowTestSkipLogin: false };
      if (!virtiusCfg.allowTestSkipLogin && skipBtnEl) {
        skipBtnEl.remove();
      } else if (skipBtnEl) {
        // Identificador discreto exclusivo do build de teste (removido em produção)
        const skipSubEl = skipBtnEl.querySelector('.auth-test-skip-sub');
        if (skipSubEl) {
          const ver = virtiusCfg.appVersion || '2.0.0-test';
          const sha = virtiusCfg.gitCommit ? ' • ' + virtiusCfg.gitCommit : '';
          skipSubEl.textContent = 'Entra direto sem conta · v' + ver + sha;
        }
        // Pular login (só build de teste): entra direto sem conta e sem apagar dados atuais
        skipBtnEl.addEventListener('click', enterApp);
      }

      document.getElementById('authContinueBtn').addEventListener('click', async () => {
        if (window.VirtiusBackend && window.VirtiusBackend.isNative()) {
          const st = await window.VirtiusBackend.getAuthState();
          if (st && st.signedIn) {
            activeAuthUser = st;
            if (st.onboardingCompleted) {
              const bundle = await window.VirtiusBackend.loadUserBundle();
              applyCloudBundle(bundle);
              enterApp();
            } else {
              openAuthSetup(st.provider || 'email');
            }
            return;
          }
          authError('authLoginError', 'Faça login com Google ou e-mail e senha para entrar na sua conta.');
          return;
        }
        enterApp();
      });

      document.getElementById('authGoogleBtn').addEventListener('click', async () => {
        authError('authLoginError', '');
        document.getElementById('authLoginNote').hidden = true;
        if (window.VirtiusBackend && window.VirtiusBackend.isNative()) {
          const btn = document.getElementById('authGoogleBtn');
          btn.disabled = true;
          try {
            const res = await window.VirtiusBackend.signInWithGoogle();
            if (!res || !res.ok) {
              if (!res || !res.cancelled) {
                authError('authLoginError', (res && res.error) || 'Não foi possível entrar com Google.');
              }
              return;
            }
            activeAuthUser = res.user;
            if (res.user && res.user.onboardingCompleted) {
              const bundle = await window.VirtiusBackend.loadUserBundle();
              applyCloudBundle(bundle);
              enterApp();
            } else {
              if (res.user && res.user.displayName) document.getElementById('authName').value = res.user.displayName;
              if (res.user && res.user.photoUrl) renderAvatar(res.user.photoUrl);
              openAuthSetup('google');
            }
          } finally {
            btn.disabled = false;
          }
          return;
        }
        // Fallback em navegador (fora do APK)
        syncAuthContinue();
        authLoginCard.hidden = true;
        authSetupCard.hidden = true;
        authGoogleCard.hidden = false;
        document.querySelector('.auth-scroll').classList.add('is-setup');
        document.querySelector('.auth-scroll').scrollTop = 0;
      });
      document.getElementById('authGoogleBackBtn').addEventListener('click', showAuthLogin);
      document.getElementById('authGoogleExistingBtn').addEventListener('click', enterApp);
      document.getElementById('authGoogleNewBtn').addEventListener('click', () => openAuthSetup('google'));

      document.getElementById('authLoginForm').addEventListener('submit', async (e) => {
        e.preventDefault();
        const email = document.getElementById('authLoginEmail');
        const pass = document.getElementById('authLoginPassword');
        email.classList.toggle('is-invalid', !validEmail(email.value));
        pass.classList.toggle('is-invalid', pass.value.length < 6);
        if (!validEmail(email.value)) { authError('authLoginError', 'Confira o e-mail: falta algo depois do @.'); email.focus(); return; }
        if (pass.value.length < 6) { authError('authLoginError', 'A senha tem pelo menos 6 caracteres.'); pass.focus(); return; }
        authError('authLoginError', '');
        if (window.VirtiusBackend && window.VirtiusBackend.isNative()) {
          const submitBtn = e.target.querySelector('button[type="submit"]');
          if (submitBtn) submitBtn.disabled = true;
          try {
            const res = await window.VirtiusBackend.signInWithEmail(email.value.trim(), pass.value);
            pass.value = '';
            if (!res || !res.ok) {
              authError('authLoginError', (res && res.error) || 'E-mail ou senha incorretos.');
              return;
            }
            activeAuthUser = res.user;
            if (res.user && res.user.onboardingCompleted) {
              const bundle = await window.VirtiusBackend.loadUserBundle();
              applyCloudBundle(bundle);
              enterApp();
            } else {
              if (res.user && res.user.displayName) document.getElementById('authName').value = res.user.displayName;
              openAuthSetup('email');
            }
          } finally {
            if (submitBtn) submitBtn.disabled = false;
          }
          return;
        }
        pass.value = '';
        enterApp();
      });

      document.getElementById('authForgotBtn').addEventListener('click', async () => {
        const email = document.getElementById('authLoginEmail');
        const note = document.getElementById('authLoginNote');
        if (!validEmail(email.value)) {
          authError('authLoginError', 'Digite seu e-mail acima pra recuperar a senha.');
          note.hidden = true;
          email.focus();
          return;
        }
        authError('authLoginError', '');
        if (window.VirtiusBackend && window.VirtiusBackend.isNative()) {
          const res = await window.VirtiusBackend.sendPasswordReset(email.value.trim());
          if (res && res.ok) {
            note.textContent = 'Enviamos um link de recuperação para ' + email.value.trim() + '. Confira sua caixa de entrada e spam.';
            note.hidden = false;
          } else {
            note.hidden = true;
            authError('authLoginError', (res && res.error) || 'Não foi possível enviar o e-mail de recuperação.');
          }
          return;
        }
        note.textContent = 'Link de recuperação disponível no app conectado ao Firebase.';
        note.hidden = false;
      });

      document.getElementById('logoutBtn').addEventListener('click', async () => {
        if (window.VirtiusBackend && window.VirtiusBackend.isNative()) {
          await window.VirtiusBackend.signOut();
        }
        activeAuthUser = null;
        closeModal();
        showAuthLogin();
      });"""

    html = replace_once(html, auth_old, auth_new, "auth-handlers")

    # 10. Real Firebase account creation + Firestore profile save inside finishAuthSetup
    finish_old = """      function finishAuthSetup() {
        const name = document.getElementById('authName').value.trim();
        const email = document.getElementById('authEmail').value.trim();
        const age = document.getElementById('authAge').value.trim();"""

    finish_new = """      async function finishAuthSetup() {
        const name = document.getElementById('authName').value.trim();
        const email = document.getElementById('authEmail').value.trim();
        const passInput = document.getElementById('authPassword');
        const passVal = passInput ? passInput.value : '';
        const age = document.getElementById('authAge').value.trim();
        if (window.VirtiusBackend && window.VirtiusBackend.isNative()) {
          const nextBtn = document.getElementById('authNextBtn');
          if (nextBtn) nextBtn.disabled = true;
          try {
            if (authSetup.provider === 'email' && !activeAuthUser) {
              const res = await window.VirtiusBackend.signUpWithEmail(email, passVal, name);
              if (passInput) passInput.value = '';
              if (!res || !res.ok) {
                authError('authSetupError', (res && res.error) || 'Não foi possível criar a conta agora.');
                return;
              }
              activeAuthUser = res.user;
            }
          } finally {
            if (nextBtn) nextBtn.disabled = false;
          }
        } else if (passInput) {
          passInput.value = '';
        }"""

    html = replace_once(html, finish_old, finish_new, "finish-auth-setup-start")

    finish_end_old = """        // Conta nova já cai na IA: o primeiro treino que ela montar
        // sincroniza no Principal (ainda não editado), sem slot extra.
        syncAuthContinue();
        showScreen('home');
        setDock('noesis');
        noesisReturn = null;
        syncBackBtn('noesisBackRow', 'noesisBackBtn', null);
        renderNoesisContext();
        openView('noesis');
      }"""

    finish_end_new = """        if (activeAuthUser && window.VirtiusBackend && window.VirtiusBackend.isNative()) {
          if (pendingAvatarDataUrl) {
            await syncAvatarToCloud(pendingAvatarDataUrl);
          }
          await window.VirtiusBackend.saveProfile(collectProfilePayload(true));
          await window.VirtiusBackend.savePlans(JSON.stringify(snapshotProgress(false)), SLOTS.length);
          await window.VirtiusBackend.saveHealth(collectHealthPayload());
        }
        // Conta nova já cai na IA: o primeiro treino que ela montar
        // sincroniza no Principal (ainda não editado), sem slot extra.
        syncAuthContinue();
        showScreen('home');
        setDock('noesis');
        noesisReturn = null;
        syncBackBtn('noesisBackRow', 'noesisBackBtn', null);
        renderNoesisContext();
        openView('noesis');
      }"""

    html = replace_once(html, finish_end_old, finish_end_new, "finish-auth-setup-end")

    # 11. Hook cloud sync into persistence functions and startup bootstrap
    html = replace_once(
        html,
        """      function persistWorkouts() {
        try { localStorage.setItem(WORKOUTS_KEY, JSON.stringify(snapshotProgress(false))); } catch (e) {}
      }""",
        """      function persistWorkouts() {
        try { localStorage.setItem(WORKOUTS_KEY, JSON.stringify(snapshotProgress(false))); } catch (e) {}
        if (typeof scheduleCloudSync === 'function') scheduleCloudSync('plans');
      }""",
        "persist-workouts-sync",
    )

    html = replace_once(
        html,
        """      function persistLogs() {
        try { localStorage.setItem(LOGS_KEY, JSON.stringify(COMPLETED_LOGS)); } catch (e) {}
      }""",
        """      function persistLogs() {
        try { localStorage.setItem(LOGS_KEY, JSON.stringify(COMPLETED_LOGS)); } catch (e) {}
        if (typeof scheduleCloudSync === 'function') scheduleCloudSync('history');
      }""",
        "persist-logs-sync",
    )

    html = replace_once(
        html,
        """      function persistFeelings() {
        try { localStorage.setItem(FEELINGS_KEY, JSON.stringify(FEELINGS)); } catch (e) {}
      }""",
        """      function persistFeelings() {
        try { localStorage.setItem(FEELINGS_KEY, JSON.stringify(FEELINGS)); } catch (e) {}
        if (typeof scheduleCloudSync === 'function') scheduleCloudSync('history');
      }""",
        "persist-feelings-sync",
    )

    html = replace_once(
        html,
        """      syncAuthContinue();
    })();""",
        """      // Sincronização automática de perfil/saúde quando usuário autenticado altera dados
      ['weightEditForm', 'sleepEditForm', 'waterEditForm'].forEach((fid) => {
        const el = document.getElementById(fid);
        if (el) el.addEventListener('submit', () => { scheduleCloudSync('health'); scheduleCloudSync('profile'); });
      });
      ['waterCupBtn', 'waterBottleBtn', 'healthWaterUndoBtn'].forEach((bid) => {
        const el = document.getElementById(bid);
        if (el) el.addEventListener('click', () => scheduleCloudSync('health'));
      });
      const profSaveBtn = document.getElementById('saveProfileBtn');
      if (profSaveBtn) profSaveBtn.addEventListener('click', () => scheduleCloudSync('profile'));

      syncAuthContinue();

      // Bootstrap de autenticação nativa (Firebase Auth + estado de personalização + Health Connect)
      (async function bootstrapNativeAuth() {
        if (!window.VirtiusBackend || !window.VirtiusBackend.isNative()) return;
        const contBtn = document.getElementById('authContinueBtn');
        try {
          const st = await window.VirtiusBackend.getAuthState();
          if (st && st.signedIn) {
            activeAuthUser = st;
            if (contBtn) contBtn.hidden = false;
            if (st.onboardingCompleted) {
              const bundle = await window.VirtiusBackend.loadUserBundle();
              applyCloudBundle(bundle);
              enterApp();
            } else {
              if (st.displayName) document.getElementById('authName').value = st.displayName;
              if (st.photoUrl) renderAvatar(st.photoUrl);
              openAuthSetup(st.provider || 'email');
            }
          } else {
            activeAuthUser = null;
            if (contBtn) contBtn.hidden = true;
            showAuthLogin();
          }
          // Restaura estado do Health Connect se já autorizado no sistema
          const hc = await window.VirtiusBackend.healthConnectStatus();
          if (hc && hc.connected) {
            hcNativeMetrics = hc.metrics || null;
            connectedSources.set('health-connect', { id: 'health-connect', kind: 'app', label: 'Health Connect', provider: 'google', scopes: ['sleep', 'steps', 'heart-rate', 'weight', 'workouts'], oauthState: 'authorized' });
            healthConnected = true;
            renderSyncStatus();
            renderHealthData();
            renderWeightGoal();
          }
        } catch (e) {}
      })();
    })();""",
        "bootstrap-native-auth",
    )

    WEB_DIR.mkdir(parents=True, exist_ok=True)
    ANDROID_WWW.mkdir(parents=True, exist_ok=True)
    (WEB_DIR / "index.html").write_text(html, encoding="utf-8")
    synced = sync_web_to_android(WEB_DIR, ANDROID_WWW)
    audit_relative_references(WEB_DIR)
    audit_relative_references(ANDROID_WWW)

    import json
    src_bytes = SRC.read_bytes()
    files_manifest = []
    for p in synced:
        rel = p.relative_to(WEB_DIR).as_posix()
        b = p.read_bytes()
        sha = hashlib.sha256(b).hexdigest()
        android_sha = hashlib.sha256((ANDROID_WWW / rel).read_bytes()).hexdigest()
        if sha != android_sha:
            raise RuntimeError(f"[manifest] Parity mismatch for {rel}")
        files_manifest.append({"path": rel, "bytes": len(b), "sha256": sha})

    gifs = [p for p in synced if p.suffix.lower() == ".gif"]
    fonts = [p for p in synced if p.suffix.lower() in (".woff2", ".woff", ".ttf")]
    imgs = [p for p in synced if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".svg")]
    manifest = {
        "source": {
            "name": SRC.name,
            "bytes": len(src_bytes),
            "sha256": hashlib.sha256(src_bytes).hexdigest(),
        },
        "counts": {
            "totalFiles": len(synced),
            "html": sum(1 for p in synced if p.suffix.lower() == ".html"),
            "js": sum(1 for p in synced if p.suffix.lower() == ".js"),
            "css": sum(1 for p in synced if p.suffix.lower() == ".css"),
            "fonts": len(fonts),
            "images": len(imgs),
            "gifs": len(gifs),
        },
        "totalBytes": sum(p.stat().st_size for p in synced),
        "parityWebAndroidVerified": True,
        "files": files_manifest,
    }
    (ROOT / "ASSETS_MANIFEST.sha256.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    total_kb = manifest["totalBytes"] / 1024.0
    print(
        f"OK: Synced {len(synced)} files ({total_kb:.1f} KB) to {ANDROID_WWW} "
        f"[fonts={len(fonts)}, images={len(imgs)}, gifs={len(gifs)}] + ASSETS_MANIFEST.sha256.json"
    )


if __name__ == "__main__":
    main()
