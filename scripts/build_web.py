#!/usr/bin/env python3
"""
Builds web/index.html and android/app/src/main/assets/www/* from ONLY the
verified current simulation HTML (virtius-simulacao-2.html), without redesigning
the UI, extracting/deduplicating embedded media and wiring native Android /
Firebase / Health Connect / NOESIS hooks cleanly.
"""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import shutil

DEFAULT_SRC = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/"
    "503aae5a-d8ce-4e4c-8991-34b50ccd5e84/scratch/virtius-html-src/virtius-simulacao-2.html"
)
EXPECTED_SRC_BYTES = 2973139
EXPECTED_SRC_SHA256 = "ba62e559834a022e9adaf4b7fc8d81b4baa783f18d3bfdf094604183c266b025"

ROOT = Path(__file__).resolve().parents[1]
WEB_DIR = ROOT / "web"
ANDROID_WWW = ROOT / "android/app/src/main/assets/www"

# Stable semantic names for the 3 unique binaries embedded in the current HTML
KNOWN_EMBEDDED_NAMES = {
    "1392e62031da": "noos-wordmark.png",
    "a7c631ac7a22": "dock-noos-logo.png",
    "91cf86f0458e": "muscle-fig.webp",
}

MIME_EXT = {
    "image/png": "png",
    "image/webp": "webp",
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "image/gif": "gif",
    "image/svg+xml": "svg",
}


def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise RuntimeError(f"[{label}] Expected exactly 1 match, found {count}")
    return text.replace(old, new, 1)


def extract_embedded_images(html: str, web_dir: Path) -> tuple[str, list[dict]]:
    """Extracts and deduplicates all embedded data:image/*;base64,... URIs into web/assets/img/."""
    img_dir = web_dir / "assets/img"
    if img_dir.exists():
        shutil.rmtree(img_dir)
    img_dir.mkdir(parents=True, exist_ok=True)

    extracted: dict[str, dict] = {}
    pattern = re.compile(r"data:(image/[a-zA-Z0-9.+_-]+);base64,([A-Za-z0-9+/=]+)")

    def repl(m: re.Match[str]) -> str:
        mime = m.group(1).lower()
        raw = base64.b64decode(m.group(2))
        sha = hashlib.sha256(raw).hexdigest()
        if sha not in extracted:
            ext = MIME_EXT.get(mime, "bin")
            fname = KNOWN_EMBEDDED_NAMES.get(sha[:12], f"embedded-{sha[:12]}.{ext}")
            out_path = img_dir / fname
            out_path.write_bytes(raw)
            extracted[sha] = {
                "path": f"assets/img/{fname}",
                "mime": mime,
                "bytes": len(raw),
                "sha256": sha,
                "occurrences": 0,
            }
        extracted[sha]["occurrences"] += 1
        return extracted[sha]["path"]

    new_html = pattern.sub(repl, html)
    if re.search(r"data:image/[a-zA-Z0-9.+_-]+;base64,", new_html):
        raise RuntimeError("[extract-images] Remaining base64 image URI after extraction")
    return new_html, list(extracted.values())


def inject_safe_area_vars(html: str) -> str:
    """Extends all env(safe-area-inset-*, 0px) declarations with native Android --native-sa* CSS vars."""
    mapping = [
        ("env(safe-area-inset-top, 0px)", "max(env(safe-area-inset-top, 0px), var(--native-sat, 0px))"),
        ("env(safe-area-inset-bottom, 0px)", "max(env(safe-area-inset-bottom, 0px), var(--native-sab, 0px))"),
        ("env(safe-area-inset-left, 0px)", "max(env(safe-area-inset-left, 0px), var(--native-sal, 0px))"),
        ("env(safe-area-inset-right, 0px)", "max(env(safe-area-inset-right, 0px), var(--native-sar, 0px))"),
    ]
    total = 0
    for old, new in mapping:
        c = html.count(old)
        total += c
        html = html.replace(old, new)
    if total == 0:
        raise RuntimeError("[safe-area] Expected safe-area-inset occurrences in HTML")
    return html


def collect_bundled_media_ids(web_dir: Path, subdir: str, exts: tuple[str, ...]) -> list[str]:
    folder = web_dir / "assets" / subdir
    if not folder.is_dir():
        return []
    ids = []
    for p in sorted(folder.iterdir()):
        if p.is_file() and p.suffix.lower() in exts:
            ids.append(p.stem)
    return ids


def sync_web_to_android(web_dir: Path, android_www: Path) -> list[Path]:
    android_www.mkdir(parents=True, exist_ok=True)
    web_files: list[Path] = sorted(p for p in web_dir.rglob("*") if p.is_file())
    expected_rel = {p.relative_to(web_dir) for p in web_files}

    # Remove stale files and empty directories in Android assets/www not present in web/
    for existing in sorted((p for p in android_www.rglob("*") if p.is_file()), reverse=True):
        rel = existing.relative_to(android_www)
        if rel not in expected_rel:
            existing.unlink()
    for d in sorted((p for p in android_www.rglob("*") if p.is_dir()), reverse=True):
        if not any(d.iterdir()):
            d.rmdir()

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
    if "fonts.googleapis.com" in index_html or "fonts.gstatic.com" in index_html:
        raise RuntimeError(f"[audit:{root_dir}] Found external Google Fonts URL in index.html")

    # Check static HTML attribute src/href references (outside JS string concatenation)
    refs = set(re.findall(r'(?:src|href)=["\']([^"\'+\s]+)["\']', index_html))
    local_refs = sorted(
        r
        for r in refs
        if not r.startswith(("data:", "http://", "https://", "#", "javascript:", "mailto:"))
        and not r.endswith("/")
    )
    missing = [r for r in local_refs if not (root_dir / r).is_file()]
    if missing:
        raise RuntimeError(f"[audit:{root_dir}] Missing local references in index.html: {missing}")

    # Verify CSS url(...) references (e.g., fonts.css -> .woff2)
    for css_file in root_dir.rglob("*.css"):
        css_text = css_file.read_text(encoding="utf-8")
        if "http://" in css_text or "https://" in css_text:
            raise RuntimeError(f"[audit:{css_file}] External URL found in CSS")
        for u in re.findall(r"url\(([^)]+)\)", css_text):
            cleaned = u.strip().strip("'\"")
            if cleaned.startswith(("data:", "http://", "https://")):
                continue
            target = (css_file.parent / cleaned).resolve()
            if not target.is_file():
                raise RuntimeError(f"[audit:{css_file}] Missing CSS asset: {cleaned}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build VIRTIUS web & Android assets from current HTML source")
    parser.add_argument("--source", type=Path, default=DEFAULT_SRC, help="Path to current virtius-simulacao-2.html")
    parser.add_argument("--skip-source-check", action="store_true", help="Skip strict size/SHA-256 check")
    args = parser.parse_args()

    src_path: Path = args.source
    if not src_path.is_file():
        raise RuntimeError(f"Source HTML not found: {src_path}")

    src_bytes = src_path.read_bytes()
    src_sha256 = hashlib.sha256(src_bytes).hexdigest()
    if not args.skip_source_check:
        if len(src_bytes) != EXPECTED_SRC_BYTES or src_sha256 != EXPECTED_SRC_SHA256:
            raise RuntimeError(
                f"Source HTML verification FAILED! Got bytes={len(src_bytes)} sha256={src_sha256}, "
                f"expected bytes={EXPECTED_SRC_BYTES} sha256={EXPECTED_SRC_SHA256}"
            )

    html = src_bytes.decode("utf-8")

    # 0. Offline fonts (all 8 families from current HTML, bundled locally in web/assets/fonts/)
    html = replace_once(
        html,
        """  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Orbitron:wght@700;800&family=Syncopate:wght@700&display=swap" rel="stylesheet">
  <link href="https://fonts.googleapis.com/css2?family=Barlow+Condensed:ital,wght@1,800;1,900&family=DotGothic16&family=Instrument+Serif:ital@1&family=Inter:wght@400;500;600;700&family=Caveat:wght@500;600;700&family=Audiowide&display=swap" rel="stylesheet">""",
        """  <link rel="stylesheet" href="assets/fonts/fonts.css">""",
        "offline-fonts-link",
    )

    # 1. Extract and deduplicate all embedded data:image/* base64 binaries into web/assets/img/
    html, extracted_imgs = extract_embedded_images(html, WEB_DIR)

    # 2. Safe-area insets for Android edge-to-edge WebView
    html = inject_safe_area_vars(html)

    # 3. Discreet debug-only version marker alongside #authSkipTestBtn (both removed in release)
    html = replace_once(
        html,
        """    #screenAuth .auth-skip-test-btn {
      position: absolute !important;
      top: 14px !important; right: 14px !important; z-index: 5 !important;
      min-height: 40px !important; padding: 8px 16px !important;
      font-size: 14px !important; font-weight: 650 !important;
    }""",
        """    #screenAuth .auth-skip-test-btn {
      position: absolute !important;
      top: 14px !important; right: 14px !important; z-index: 5 !important;
      min-height: 40px !important; padding: 8px 16px !important;
      font-size: 14px !important; font-weight: 650 !important;
    }
    #screenAuth .auth-debug-version {
      position: absolute !important;
      top: 12px !important; left: 16px !important; z-index: 5 !important;
      font-size: 9.5px !important; line-height: 1.2 !important;
      font-weight: 600 !important; letter-spacing: 0.02em !important;
      color: rgba(23, 25, 29, 0.56) !important;
      text-align: left !important; pointer-events: none !important;
      max-width: 118px !important; white-space: nowrap !important;
      overflow: hidden !important; text-overflow: ellipsis !important;
    }
    #screenAuth .auth-debug-version[hidden] { display: none !important; }""",
        "auth-debug-version-css",
    )

    html = replace_once(
        html,
        """          <button id="authSkipTestBtn" type="button" class="auth-skip-test-btn">Pular</button>""",
        """          <button id="authSkipTestBtn" type="button" class="auth-skip-test-btn">Pular</button>
          <span id="authDebugVersion" class="auth-debug-version" hidden></span>""",
        "auth-debug-version-html",
    )

    # 4. Guard optional external exercise media folders (exgif / exthumb / ex3d) so unbundled
    #    files cleanly render the simulation's own empty fallback with 0 404s and 0 CDN calls.
    bundled_exgif = collect_bundled_media_ids(WEB_DIR, "exgif", (".webp", ".gif"))
    bundled_exthumb = collect_bundled_media_ids(WEB_DIR, "exthumb", (".webp", ".png", ".jpg", ".gif"))
    bundled_ex3d = collect_bundled_media_ids(WEB_DIR, "ex3d", (".glb", ".gltf"))

    html = replace_once(
        html,
        """      function exGifSrc(name) {
        return EX_GIF[name] ? 'assets/exgif/' + EX_GIF[name] + '.webp' : null;
      }
      // Miniatura da prévia (estilo Smart Fit): foto do exercício
      // na linha; tocar abre a prévia animada.
      function exThumb(name, onTap) {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'ex-thumb';
        btn.setAttribute('aria-label', 'Prévia de ' + name);
        if (EX_GIF[name]) {
          const img = document.createElement('img');
          img.src = 'assets/exthumb/' + EX_GIF[name] + '.webp';
          img.alt = '';
          img.loading = 'lazy';
          img.decoding = 'async';
          btn.appendChild(img);
        } else {
          btn.classList.add('ex-thumb--empty');
          btn.textContent = name.trim().charAt(0).toUpperCase();
        }
        btn.addEventListener('click', (e) => { e.stopPropagation(); onTap(); });
        return btn;
      }""",
        f"""      const BUNDLED_EXGIF = new Set({json.dumps(bundled_exgif)});
      const BUNDLED_EXTHUMB = new Set({json.dumps(bundled_exthumb)});
      const BUNDLED_EX3D = new Set({json.dumps(bundled_ex3d)});
      function exGifSrc(name) {{
        const id = EX_GIF[name];
        return (id && BUNDLED_EXGIF.has(id)) ? 'assets/exgif/' + id + '.webp' : null;
      }}
      function exThumbSrc(name) {{
        const id = EX_GIF[name];
        return (id && BUNDLED_EXTHUMB.has(id)) ? 'assets/exthumb/' + id + '.webp' : null;
      }}
      // Miniatura da prévia (estilo Smart Fit): foto do exercício
      // na linha; tocar abre a prévia animada.
      function exThumb(name, onTap) {{
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'ex-thumb';
        btn.setAttribute('aria-label', 'Prévia de ' + name);
        const thumbUrl = exThumbSrc(name);
        if (thumbUrl) {{
          const img = document.createElement('img');
          img.src = thumbUrl;
          img.alt = '';
          img.loading = 'lazy';
          img.decoding = 'async';
          btn.appendChild(img);
        }} else {{
          btn.classList.add('ex-thumb--empty');
          btn.textContent = name.trim().charAt(0).toUpperCase();
        }}
        btn.addEventListener('click', (e) => {{ e.stopPropagation(); onTap(); }});
        return btn;
      }}""",
        "bundled-ex-media-guards",
    )

    html = replace_once(
        html,
        """      function has3dPreview(name) { return !!EX_3D[name]; }""",
        """      function has3dPreview(name) { const f = EX_3D[name]; return !!(f && BUNDLED_EX3D.has(f)); }""",
        "bundled-ex3d-guard",
    )

    html = replace_once(
        html,
        """              (EX_GIF[c.name]
                ? '<img class="swap-thumb" src="assets/exthumb/' + EX_GIF[c.name] + '.webp" alt="" loading="lazy">'
                : '<span class="swap-thumb swap-thumb--empty">' + escapeHtml(c.name.charAt(0)) + '</span>') +""",
        """              (exThumbSrc(c.name)
                ? '<img class="swap-thumb" src="' + exThumbSrc(c.name) + '" alt="" loading="lazy">'
                : '<span class="swap-thumb swap-thumb--empty">' + escapeHtml(c.name.charAt(0)) + '</span>') +""",
        "swap-thumb-guard",
    )

    # 5. Load virtius-bridge.js before main inline script
    html = replace_once(
        html,
        "  <script>\n    (function () {",
        '  <script src="virtius-bridge.js"></script>\n  <script>\n    (function () {',
        "bridge-script-tag",
    )

    # 6. Wire real Android Health Connect metrics into renderHealthData, renderRecovery,
    #    currentWeightKg, and #healthConnectBtn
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
        if (window.__renderRecovery) window.__renderRecovery();
        document.querySelectorAll('.health-week-bar').forEach((b) => { b.style.height = on ? b.dataset.h + 'px' : '4px'; });
        if (manualSleepHours) {
          document.getElementById('healthSleepValue').textContent = fmtSleepHours(manualSleepHours);
          document.getElementById('healthSleepSub').textContent = 'Meta ' + sleepDurationText();
        } else {
          document.getElementById('healthSleepValue').textContent = on ? '7h24' : '0h00';
          document.getElementById('healthSleepSub').textContent = on ? 'Meta ' + sleepDurationText() : 'Sem dados';
        }
        document.getElementById('healthStepsValue').textContent = on ? '8.432' : '0';
        document.getElementById('healthStepsSub').textContent = on ? 'Meta 10.000' : 'Sem dados';
        document.getElementById('healthHrValue').textContent = on ? '58' : '0';
        document.getElementById('healthHrSub').textContent = on ? 'Média da semana: 60' : 'Sem dados';
        // Peso editado no widget vale mais que o sincronizado; apagar o
        // manual volta a mostrar o da fonte (ou zero, sem fonte).
        if (manualWeightKg) {
          document.getElementById('healthWeightValue').textContent = manualWeightKg.toFixed(1).replace('.', ',');
          document.getElementById('healthWeightSub').hidden = true;
        } else if (on) {
          document.getElementById('healthWeightValue').textContent = '72,4';
          document.getElementById('healthWeightSub').hidden = true;
        } else {
          document.getElementById('healthWeightValue').textContent = '0,0';
          const weightSub = document.getElementById('healthWeightSub');
          weightSub.textContent = 'Sem dados';
          weightSub.hidden = false;
        }
        if (window.__renderBalanca) window.__renderBalanca();
      }""",
        """      function renderHealthData() {
        const on = healthConnected;
        const nativeApp = window.VirtiusBackend && window.VirtiusBackend.isNative();
        const m = hcNativeMetrics;
        if (window.__renderRecovery) window.__renderRecovery();
        const hasActivity = nativeApp ? (on && m && ((m.steps || 0) > 0 || (m.sleepHours || 0) > 0 || (m.heartRateBpm || 0) > 0)) : on;
        document.querySelectorAll('.health-week-bar').forEach((b) => { b.style.height = hasActivity ? b.dataset.h + 'px' : '4px'; });
        if (manualSleepHours) {
          document.getElementById('healthSleepValue').textContent = fmtSleepHours(manualSleepHours);
          document.getElementById('healthSleepSub').textContent = 'Meta ' + sleepDurationText();
        } else if (on && nativeApp) {
          if (m && m.sleepHours > 0) {
            document.getElementById('healthSleepValue').textContent = fmtSleepHours(m.sleepHours);
            document.getElementById('healthSleepSub').textContent = 'Meta ' + sleepDurationText() + (m.sleepBedtime ? ' · dormiu ' + m.sleepBedtime : ' · Health Connect');
          } else {
            document.getElementById('healthSleepValue').textContent = '0h00';
            document.getElementById('healthSleepSub').textContent = 'Sem dados no Health Connect';
          }
        } else {
          document.getElementById('healthSleepValue').textContent = on ? '7h24' : '0h00';
          document.getElementById('healthSleepSub').textContent = on ? 'Meta ' + sleepDurationText() : 'Sem dados';
        }
        const stepsVal = nativeApp ? (on && m && m.steps > 0 ? m.steps : 0) : (on ? 8432 : 0);
        document.getElementById('healthStepsValue').textContent = stepsVal > 0 ? stepsVal.toLocaleString('pt-BR') : '0';
        document.getElementById('healthStepsSub').textContent = stepsVal > 0 ? 'Meta 10.000' : 'Sem dados';
        const hrVal = nativeApp ? (on && m && m.heartRateBpm > 0 ? Math.round(m.heartRateBpm) : 0) : (on ? 58 : 0);
        document.getElementById('healthHrValue').textContent = String(hrVal);
        document.getElementById('healthHrSub').textContent = hrVal > 0
          ? (m && m.heartRateWeekAvg > 0 ? 'Média da semana: ' + Math.round(m.heartRateWeekAvg) : (nativeApp ? 'Health Connect' : 'Média da semana: 60'))
          : 'Sem dados';
        // Peso editado no widget vale mais que o sincronizado; apagar o
        // manual volta a mostrar o da fonte (ou zero, sem fonte).
        if (manualWeightKg) {
          document.getElementById('healthWeightValue').textContent = manualWeightKg.toFixed(1).replace('.', ',');
          document.getElementById('healthWeightSub').hidden = true;
        } else if (on && nativeApp && m && m.weightKg > 0) {
          document.getElementById('healthWeightValue').textContent = Number(m.weightKg).toFixed(1).replace('.', ',');
          document.getElementById('healthWeightSub').hidden = true;
        } else if (on && !nativeApp) {
          document.getElementById('healthWeightValue').textContent = '72,4';
          document.getElementById('healthWeightSub').hidden = true;
        } else {
          document.getElementById('healthWeightValue').textContent = '0,0';
          const weightSub = document.getElementById('healthWeightSub');
          weightSub.textContent = 'Sem dados';
          weightSub.hidden = false;
        }
        if (window.__renderBalanca) window.__renderBalanca();
      }""",
        "render-health-data",
    )

    html = replace_once(
        html,
        """      function renderRecovery() {
        const sleepH = manualSleepHours || (healthConnected ? 7.4 : null);
        const waterPct = healthWaterMl > 0 ? Math.min(100, Math.round(healthWaterMl / waterGoalMl * 100)) : null;
        const factors = [
          { name: 'Sono', weight: 0.53, score: sleepH ? Math.min(100, Math.round(sleepH / 8 * 100)) : null, label: sleepH ? fmtSleepHours(sleepH) : 'Sem dados' },
          { name: 'Água', weight: 0.27, score: waterPct, label: waterPct != null ? waterPct + '% da meta' : 'Sem registro' },
          { name: 'Coração', weight: 0.20, score: healthConnected ? 82 : null, label: healthConnected ? '58 bpm' : 'Sem dados' }
        ];""",
        """      function renderRecovery() {
        const nativeApp = window.VirtiusBackend && window.VirtiusBackend.isNative();
        const m = hcNativeMetrics;
        const sleepH = manualSleepHours || (nativeApp ? (healthConnected && m && m.sleepHours > 0 ? m.sleepHours : null) : (healthConnected ? 7.4 : null));
        const waterPct = healthWaterMl > 0 ? Math.min(100, Math.round(healthWaterMl / waterGoalMl * 100)) : null;
        const hrBpm = nativeApp ? (healthConnected && m && m.heartRateBpm > 0 ? Math.round(m.heartRateBpm) : null) : (healthConnected ? 58 : null);
        const hrScore = hrBpm ? Math.min(100, Math.max(40, Math.round(130 - hrBpm * 0.8))) : null;
        const factors = [
          { name: 'Sono', weight: 0.53, score: sleepH ? Math.min(100, Math.round(sleepH / 8 * 100)) : null, label: sleepH ? fmtSleepHours(sleepH) : 'Sem dados' },
          { name: 'Água', weight: 0.27, score: waterPct, label: waterPct != null ? waterPct + '% da meta' : 'Sem registro' },
          { name: 'Coração', weight: 0.20, score: hrScore, label: hrBpm ? hrBpm + ' bpm' : 'Sem dados' }
        ];""",
        "render-recovery-native",
    )

    html = replace_once(
        html,
        """      document.getElementById('healthConnectBtn').addEventListener('click', () => {
        try { localStorage.setItem('virtius-health-touched', '1'); } catch (e) {}
        if (connectedSources.has('health-connect')) connectedSources.delete('health-connect');
        else connectedSources.set('health-connect', { id: 'health-connect', kind: 'app', label: 'Health Connect', provider: 'google', scopes: ['sleep', 'steps', 'heart-rate', 'weight', 'workouts'], oauthState: 'authorized' });
        healthConnected = connectedSources.size > 0;
        renderSyncStatus();
        renderHealthData();
        renderWeightGoal();
        persistHealth();
      });""",
        """      document.getElementById('healthConnectBtn').addEventListener('click', async () => {
        try { localStorage.setItem('virtius-health-touched', '1'); } catch (e) {}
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
              const msg = (res && (res.message || res.error)) || 'Permissão do Health Connect não concedida.';
              const s1 = document.getElementById('healthConnectSub');
              const s2 = document.getElementById('syncConnectSub');
              if (s1) s1.textContent = msg;
              if (s2) s2.textContent = msg;
              return;
            }
          }
          healthConnected = connectedSources.size > 0;
          renderSyncStatus();
          renderHealthData();
          renderWeightGoal();
          persistHealth();
          return;
        }
        if (connectedSources.has('health-connect')) connectedSources.delete('health-connect');
        else connectedSources.set('health-connect', { id: 'health-connect', kind: 'app', label: 'Health Connect', provider: 'google', scopes: ['sleep', 'steps', 'heart-rate', 'weight', 'workouts'], oauthState: 'authorized' });
        healthConnected = connectedSources.size > 0;
        renderSyncStatus();
        renderHealthData();
        renderWeightGoal();
        persistHealth();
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

    # 7. Native Share, Clipboard & File Export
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
          exportPlanNote('Código copiado.');
        } catch (e) {
          textEl.focus();
          textEl.select();
          exportPlanNote('Não foi possível copiar. Copie o código manualmente.');
        }""",
        """        try {
          if (window.VirtiusBackend && window.VirtiusBackend.isNative()) {
            const r = await window.VirtiusBackend.copyText(textEl.value.trim());
            if (r && r.ok) { exportPlanNote('Código copiado.'); return; }
          }
          await navigator.clipboard.writeText(textEl.value.trim());
          exportPlanNote('Código copiado.');
        } catch (e) {
          textEl.focus();
          textEl.select();
          exportPlanNote('Não foi possível copiar. Copie o código manualmente.');
        }""",
        "native-copy-plan",
    )

    html = replace_once(
        html,
        """      document.getElementById('downloadPlanBtn').addEventListener('click', () => {
        const data = exportPlanData(exportSlotId(), selectedExportLetters());
        const slug = data.title.toLowerCase().normalize('NFD').replace(/[\\u0300-\\u036f]/g, '')
          .replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '') || 'plano';
        const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });""",
        """      document.getElementById('downloadPlanBtn').addEventListener('click', async () => {
        const data = exportPlanData(exportSlotId(), selectedExportLetters());
        const slug = data.title.toLowerCase().normalize('NFD').replace(/[\\u0300-\\u036f]/g, '')
          .replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '') || 'plano';
        const filename = 'virtius-plano-' + slug + '.json';
        const jsonStr = JSON.stringify(data, null, 2);
        if (window.VirtiusBackend && window.VirtiusBackend.isNative()) {
          const res = await window.VirtiusBackend.exportPlanFile(filename, jsonStr);
          exportPlanNote((res && res.message) || ('Arquivo "' + filename + '" pronto para compartilhar ou salvar.'));
          showExportLetter(data, encodePlanCode(data));
          return;
        }
        const blob = new Blob([jsonStr], { type: 'application/json' });""",
        "native-export-plan-file",
    )

    # 8. Avatar upload/delete sync to Firebase Storage
    html = replace_once(
        html,
        """            setAvatar(canvas.toDataURL('image/jpeg', 0.85));
            document.getElementById('avatarNote').textContent = 'Foto atualizada.';""",
        """            const jpegUrl = canvas.toDataURL('image/jpeg', 0.85);
            setAvatar(jpegUrl);
            document.getElementById('avatarNote').textContent = 'Foto atualizada.';
            if (typeof syncAvatarToCloud === 'function') syncAvatarToCloud(jpegUrl);""",
        "avatar-upload-hook",
    )

    html = replace_once(
        html,
        """            setAvatar(null);
            document.getElementById('avatarNote').textContent = 'Foto removida.';""",
        """            setAvatar(null);
            document.getElementById('avatarNote').textContent = 'Foto removida.';
            if (typeof deleteAvatarFromCloud === 'function') deleteAvatarFromCloud();""",
        "avatar-remove-hook",
    )

    # 9. Real online NOESIS (noos) AI in ask(q) — honest error, 1/24h lock, no fake AI
    html = replace_once(
        html,
        """      function ask(q) {
        if (!q.trim() || noesisBusy) return;
        if (!requireLogin('a noos', () => ask(q))) return;
        noesisBusy = true;
        // Primeira mensagem: a abertura (saudação + próximo
        // passo) sai e a IA vira conversa, prompt no pé.
        document.getElementById('viewNoesis').classList.remove('is-home');
        const form = document.getElementById('noesisForm');
        const sendBtn = document.getElementById('noesisSendBtn');
        form.classList.add('is-loading');
        sendBtn.classList.remove('is-sending');
        void sendBtn.offsetWidth;
        sendBtn.classList.add('is-sending');
        sendBtn.disabled = true;
        bubble(q, true);
        const typing = bubble('', false);
        typing.classList.add('is-typing');
        typing.setAttribute('aria-label', 'noos está pensando');
        typing.innerHTML = '<span class="typing-dots" aria-hidden="true"><span></span><span></span><span></span></span>';
        thread.scrollTop = thread.scrollHeight;
        setTimeout(() => {
          typing.remove();
          if (noesisFreeChat && !q.trim().startsWith('/')) freeReply(q);
          else replyCard(noesisCommandQuery(q) || q);
          thread.scrollTop = thread.scrollHeight;
          form.classList.remove('is-loading');
          form.classList.remove('is-ready');
          sendBtn.classList.remove('is-sending');
          sendBtn.disabled = false;
          noesisBusy = false;
        }, 900);
      }""",
        """      function buildNoesisContext() {
        const w = noesisWorkout();
        const name = document.getElementById('profileNameInput').value.trim() || 'Atleta';
        const weekEl = document.getElementById('semanaGoalLed');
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
          week: { progress: weekEl ? weekEl.textContent : '' }
        };
      }
      function renderNoesisErrorCard(res, originalPrompt) {
        thread.querySelectorAll('.ai-card[data-noesis-error]').forEach((el) => el.remove());
        const card = aiCard();
        card.dataset.noesisError = '1';
        const code = (res && res.code) || 'UNAVAILABLE';
        if (code === 'QUOTA_24H') {
          aiHead(card, 'Avaliação de hoje já usada', 'Limite: 1 avaliação da noos a cada 24h');
          card.appendChild(aiEl('div', 'ai-note',
            (res.error || 'Você já usou sua avaliação da noos nas últimas 24h.')
            + (res.retryAfterText ? ' Libera novamente em ' + res.retryAfterText + '.' : '')));
          const actions = aiActions(card);
          actions.appendChild(aiAction('Abrir Planos', true, () => openPlans()));
          actions.appendChild(aiAction('Ver Treinos', false, () => { setDock('workouts'); openWorkout(currentWorkout); }));
        } else if (code === 'AUTH_REQUIRED') {
          aiHead(card, 'Entre na sua conta', 'noos online precisa de login ativo');
          card.appendChild(aiEl('div', 'ai-note',
            res.error || 'Você entrou pelo modo de teste sem conta. Faça login com e-mail ou Google para usar a noos online.'));
          const actions = aiActions(card);
          actions.appendChild(aiAction('Ir para o login', true, () => { closeModal(); showAuthLogin(); }));
        } else {
          aiHead(card, 'Não consegui responder agora', 'Não fingimos resposta sem a IA online');
          card.appendChild(aiEl('div', 'ai-note',
            (res && res.error) || 'Não consegui falar com a noos online. Confira sua internet ou a configuração do Firebase e tente de novo.'));
          const actions = aiActions(card);
          actions.appendChild(aiAction('Tentar de novo', true, () => ask(originalPrompt)));
        }
        thread.scrollTop = thread.scrollHeight;
        return card;
      }
      function renderOnlineNoesisResponse(res) {
        if (res && res.plan && Array.isArray(res.plan.days) && res.plan.days.length) {
          const safeDays = res.plan.days.slice(0, 5).map((d) => ({
            sub: String((d && d.sub) || 'Treino noos').slice(0, 60),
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
              title: String(res.plan.title || 'Plano noos').slice(0, 24),
              kind: res.plan.kind === 'calistenia' ? 'calistenia' : 'extra',
              badge: String(res.plan.badge || 'noos').slice(0, 14),
              context: String(res.plan.context || 'montado pela noos online').slice(0, 50),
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
        aiHead(card, String((res && res.title) || 'noos'), String((res && res.subtitle) || 'Resposta online'));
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
        if (!prompt || noesisBusy) return;
        if (!requireLogin('a noos', () => ask(prompt))) return;
        noesisBusy = true;
        document.getElementById('viewNoesis').classList.remove('is-home');
        const form = document.getElementById('noesisForm');
        const sendBtn = document.getElementById('noesisSendBtn');
        form.classList.add('is-loading');
        sendBtn.classList.remove('is-sending');
        void sendBtn.offsetWidth;
        sendBtn.classList.add('is-sending');
        sendBtn.disabled = true;
        bubble(prompt, true);
        const typing = bubble('', false);
        typing.classList.add('is-typing');
        typing.setAttribute('aria-label', 'noos está pensando');
        typing.innerHTML = '<span class="typing-dots" aria-hidden="true"><span></span><span></span><span></span></span>';
        thread.scrollTop = thread.scrollHeight;
        try {
          if (window.VirtiusBackend && window.VirtiusBackend.isNative()) {
            const res = await window.VirtiusBackend.askNoesis(prompt, buildNoesisContext());
            typing.remove();
            if (res && res.ok) renderOnlineNoesisResponse(res);
            else renderNoesisErrorCard(res, prompt);
          } else {
            typing.remove();
            renderNoesisErrorCard({
              ok: false,
              code: 'NOT_CONFIGURED',
              error: 'A noos online funciona no app Android conectado ao Firebase (Firebase AI Logic / Cloud Function). Nenhuma resposta simulada foi gerada.'
            }, prompt);
          }
        } catch (err) {
          typing.remove();
          renderNoesisErrorCard({
            ok: false,
            code: 'UNAVAILABLE',
            error: 'Falha de comunicação com a noos online. Tente novamente.'
          }, prompt);
        } finally {
          thread.scrollTop = thread.scrollHeight;
          form.classList.remove('is-loading');
          form.classList.remove('is-ready');
          sendBtn.classList.remove('is-sending');
          sendBtn.disabled = false;
          noesisBusy = false;
        }
      }""",
        "noesis-online-ask",
    )

    # 10. Real Firebase Auth, Google Credential Manager, Test-Only Skip Button + Discreet Version Tag, Cloud Sync
    auth_old = """      // PULAR (teste): janela de certeza antes de entrar sem
      // configurar — remover junto do botão
      document.getElementById('authSkipTestBtn').addEventListener('click', () => {
        openConfirm('Pular por enquanto?',
          'Sem configurar, a noos e as funções personalizadas ficam limitadas. Você pode configurar depois no Perfil.',
          'Pular mesmo assim', () => enterApp('guest'), 'Configurar agora');
        document.getElementById('endConfirm').classList.add('is-skip');
      });
      // Notificações: atalho pras configurações de alerta
      document.getElementById('inboxSettingsBtn').addEventListener('click', () => {
        document.getElementById('settingsBtn').click();
      });
        // Entrar com e-mail: abre os campos no lugar, o V encolhe
      document.getElementById('authEmailBtn').addEventListener('click', () => {
        const box = document.getElementById('authEmailBox');
        const btn = document.getElementById('authEmailBtn');
        box.hidden = false;
        btn.hidden = true;
        btn.setAttribute('aria-expanded', 'true');
        authLoginCard.classList.add('is-email');
        document.getElementById('authLoginEmail').focus({ preventScroll: true });
        setTimeout(() => box.scrollIntoView({ block: 'nearest', behavior: 'smooth' }), 60);
      });
      // Google vai direto pro OAuth (no app real, a tela do
      // sistema); na simulação entra direto, sem tela de
      // escolher conta no meio.
      document.getElementById('authGoogleBtn').addEventListener('click', enterApp);
      document.getElementById('authLoginForm').addEventListener('submit', (e) => {
        e.preventDefault();
        const email = document.getElementById('authLoginEmail');
        const pass = document.getElementById('authLoginPassword');
        email.classList.toggle('is-invalid', !validEmail(email.value));
        pass.classList.toggle('is-invalid', pass.value.length < 6);
        if (!validEmail(email.value)) { authError('authLoginError', 'Digite um e-mail válido.'); email.focus(); return; }
        if (pass.value.length < 6) { authError('authLoginError', 'A senha deve ter pelo menos 6 caracteres.'); pass.focus(); return; }
        authError('authLoginError', '');
        enterApp();
      });
      document.getElementById('authForgotBtn').addEventListener('click', () => {
        const email = document.getElementById('authLoginEmail');
        const note = document.getElementById('authLoginNote');
        if (!validEmail(email.value)) {
          authError('authLoginError', 'Digite seu e-mail para recuperar a senha.');
          note.hidden = true;
          email.focus();
          return;
        }
        authError('authLoginError', '');
        note.textContent = 'Enviamos um link de recuperação para ' + email.value.trim() + '.';
        note.hidden = false;
      });
      document.getElementById('logoutBtn').addEventListener('click', () => {
        closeModal();
        showAuthLogin();
      });"""

    auth_new = """      var activeAuthUser = null;
      var pendingAvatarDataUrl = null;
      var cloudSyncTimers = {};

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
          waterHistory: waterHistory.slice(-50),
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
            window.VirtiusBackend.saveHistory(JSON.stringify(COMPLETED_LOGS), '{}');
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
          document.getElementById('avatarNote').textContent = 'Foto salva na sua conta.';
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
            renderHomeGreeting();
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
        if (bundle.history && bundle.history.logsJson) {
          try {
            const parsedLogs = JSON.parse(bundle.history.logsJson);
            if (parsedLogs && typeof parsedLogs === 'object') {
              Object.keys(COMPLETED_LOGS).forEach((k) => delete COMPLETED_LOGS[k]);
              Object.assign(COMPLETED_LOGS, parsedLogs);
              localStorage.setItem(LOGS_KEY, JSON.stringify(COMPLETED_LOGS));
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

      // Remove completamente o botão Pular, o marcador de versão debug e o bypass Tester em builds de produção
      const skipBtnEl = document.getElementById('authSkipTestBtn');
      const debugVerEl = document.getElementById('authDebugVersion');
      const gateTesterEl = document.getElementById('loginGateTesterBtn');
      const virtiusCfg = window.VirtiusBackend ? window.VirtiusBackend.getConfig() : { allowTestSkipLogin: false };
      if (!virtiusCfg.allowTestSkipLogin) {
        if (skipBtnEl) skipBtnEl.remove();
        if (debugVerEl) debugVerEl.remove();
        if (gateTesterEl) gateTesterEl.remove();
      } else {
        if (debugVerEl) {
          const ver = virtiusCfg.appVersion || '2.0.1-test';
          const sha = virtiusCfg.gitCommit ? ' • ' + virtiusCfg.gitCommit : '';
          debugVerEl.textContent = 'v' + ver + sha;
          debugVerEl.hidden = false;
        }
        if (skipBtnEl) {
          skipBtnEl.addEventListener('click', () => {
            openConfirm('Pular por enquanto?',
              'Sem configurar, a noos e as funções personalizadas ficam limitadas. Você pode configurar depois no Perfil.',
              'Pular mesmo assim', () => enterApp('guest'), 'Configurar agora');
            document.getElementById('endConfirm').classList.add('is-skip');
          });
        }
      }
      // Notificações: atalho pras configurações de alerta
      document.getElementById('inboxSettingsBtn').addEventListener('click', () => {
        document.getElementById('settingsBtn').click();
      });
      // Entrar com e-mail: abre os campos no lugar, o V encolhe
      document.getElementById('authEmailBtn').addEventListener('click', () => {
        const box = document.getElementById('authEmailBox');
        const btn = document.getElementById('authEmailBtn');
        box.hidden = false;
        btn.hidden = true;
        btn.setAttribute('aria-expanded', 'true');
        authLoginCard.classList.add('is-email');
        document.getElementById('authLoginEmail').focus({ preventScroll: true });
        setTimeout(() => box.scrollIntoView({ block: 'nearest', behavior: 'smooth' }), 60);
      });
      // Google vai direto pro OAuth nativo (Credential Manager + Firebase Auth);
      // conta nova cai na personalização, conta existente carrega nuvem e entra.
      document.getElementById('authGoogleBtn').addEventListener('click', async () => {
        authError('authLoginError', '');
        const noteEl = document.getElementById('authLoginNote');
        if (noteEl) noteEl.hidden = true;
        if (window.VirtiusBackend && window.VirtiusBackend.isNative()) {
          const btn = document.getElementById('authGoogleBtn');
          btn.disabled = true;
          try {
            const res = await window.VirtiusBackend.signInWithGoogle();
            if (!res || !res.ok) {
              if (!res || !res.cancelled) {
                const emailBox = document.getElementById('authEmailBox');
                if (emailBox) emailBox.hidden = false;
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
        enterApp();
      });
      document.getElementById('authLoginForm').addEventListener('submit', async (e) => {
        e.preventDefault();
        const email = document.getElementById('authLoginEmail');
        const pass = document.getElementById('authLoginPassword');
        email.classList.toggle('is-invalid', !validEmail(email.value));
        pass.classList.toggle('is-invalid', pass.value.length < 6);
        if (!validEmail(email.value)) { authError('authLoginError', 'Digite um e-mail válido.'); email.focus(); return; }
        if (pass.value.length < 6) { authError('authLoginError', 'A senha deve ter pelo menos 6 caracteres.'); pass.focus(); return; }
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
          authError('authLoginError', 'Digite seu e-mail para recuperar a senha.');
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

    # 11. Real Firebase account creation + Firestore profile save inside finishAuthSetup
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
        guestMode = false; testerUnlocked = false;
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
        guestMode = false; testerUnlocked = false;
        syncAuthContinue();
        showScreen('home');
        setDock('noesis');
        noesisReturn = null;
        syncBackBtn('noesisBackRow', 'noesisBackBtn', null);
        renderNoesisContext();
        openView('noesis');
      }"""

    html = replace_once(html, finish_end_old, finish_end_new, "finish-auth-setup-end")

    # 12. Hook cloud sync into persistence functions and startup bootstrap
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
        """            sources: [...connectedSources.values()]
          }));
        } catch (e) {}
      }""",
        """            sources: [...connectedSources.values()]
          }));
        } catch (e) {}
        if (typeof scheduleCloudSync === 'function') scheduleCloudSync('health');
      }""",
        "persist-health-sync",
    )

    html = replace_once(
        html,
        """      // Abre no login; entrar (Continuar/Google/e-mail ou criar
      // conta) leva ao Início, e Sair da conta volta pra cá.
      showAuthLogin();""",
        """      const profSaveBtn = document.getElementById('saveProfileBtn');
      if (profSaveBtn) profSaveBtn.addEventListener('click', () => scheduleCloudSync('profile'));

      // Abre no login; entrar (Continuar/Google/e-mail ou criar
      // conta) leva ao Início, e Sair da conta volta pra cá.
      showAuthLogin();

      // Bootstrap de autenticação nativa (Firebase Auth + estado de personalização + Health Connect)
      (async function bootstrapNativeAuth() {
        if (!window.VirtiusBackend || !window.VirtiusBackend.isNative()) return;
        try {
          const st = await window.VirtiusBackend.getAuthState();
          if (st && st.signedIn) {
            activeAuthUser = st;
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
      })();""",
        "bootstrap-native-auth",
    )

    WEB_DIR.mkdir(parents=True, exist_ok=True)
    ANDROID_WWW.mkdir(parents=True, exist_ok=True)
    (WEB_DIR / "index.html").write_text(html, encoding="utf-8")
    synced = sync_web_to_android(WEB_DIR, ANDROID_WWW)
    audit_relative_references(WEB_DIR)
    audit_relative_references(ANDROID_WWW)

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
            "name": src_path.name,
            "bytes": len(src_bytes),
            "sha256": src_sha256,
        },
        "transformations": [
            "Replaced 2 external Google Fonts stylesheets (8 families) with offline assets/fonts/fonts.css (17 deduplicated .woff2)",
            f"Extracted & deduplicated {sum(x['occurrences'] for x in extracted_imgs)} inline base64 data:image URIs into {len(extracted_imgs)} binary files in assets/img/",
            "Extended env(safe-area-inset-*) rules with native Android --native-sa* CSS vars",
            "Added discreet debug-only version marker #authDebugVersion alongside #authSkipTestBtn (both removed in release)",
            "Guarded unbundled optional assets/exgif, assets/exthumb, assets/ex3d folders to prevent 404/CDN calls offline",
            "Injected virtius-bridge.js and wired Firebase Auth, Google Credential Manager, Firestore, Storage, Health Connect, and online-only NOESIS (1/24h)",
        ],
        "extractedImages": extracted_imgs,
        "externalExerciseMediaBundled": {
            "exgif": len(bundled_exgif),
            "exthumb": len(bundled_exthumb),
            "ex3d": len(bundled_ex3d),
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
    html_bytes = (WEB_DIR / "index.html").stat().st_size
    html_sha = hashlib.sha256((WEB_DIR / "index.html").read_bytes()).hexdigest()
    print(
        f"OK: Source {src_path.name} ({len(src_bytes)} B, sha256={src_sha256[:12]}...) -> "
        f"web/index.html ({html_bytes} B, sha256={html_sha[:12]}...)"
    )
    print(
        f"OK: Synced {len(synced)} files ({total_kb:.1f} KB) to {ANDROID_WWW} "
        f"[fonts={len(fonts)}, images={len(imgs)}, gifs={len(gifs)}] + ASSETS_MANIFEST.sha256.json"
    )


if __name__ == "__main__":
    main()
