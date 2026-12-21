(function () {
  'use strict';

  /**
   * Camada Unificada Firebase Spark do VIRTIUS (v2.0.3-test)
   * Usada de forma idêntica por:
   *  1) AI Studio Preview (Android WebView -> VirtiusFirebase Kotlin SDK)
   *  2) APK Antigravity / GitHub Actions (Android WebView -> VirtiusFirebase Kotlin SDK)
   *  3) Web / Firebase Hosting (Firebase Web Modular SDK ESM carregado sob demanda por referência,
   *     via window.VIRTIUS_FIREBASE_WEB_CONFIG ou /__/firebase/init.json — zero secrets no código)
   *
   * 100% Firebase Spark gratuito: Auth (Google + E-mail/senha), Firestore por usuário,
   * App Check e IA noos (Firebase AI Logic, 3 avaliações/dia no fuso local do usuário).
   */

  const DEFAULT_APP_VERSION = '2.0.4-test';
  const DEFAULT_NOOS_MODEL = 'gemini-3.5-flash-lite';
  const DAILY_EVALUATION_LIMIT = 3;
  const FIREBASE_WEB_SDK_VERSION = '11.9.1';

  const pending = new Map();
  let seq = 1;

  window.__virtiusResolve = function (cbId, resultJson) {
    const entry = pending.get(cbId);
    if (!entry) return;
    pending.delete(cbId);
    try {
      const data = typeof resultJson === 'string' ? JSON.parse(resultJson) : resultJson;
      entry.resolve(data);
    } catch (e) {
      entry.resolve({ ok: false, error: 'Resposta inválida da camada nativa.' });
    }
  };

  window.__virtiusEvent = function (type, payloadJson) {
    let payload = null;
    try {
      payload = typeof payloadJson === 'string' ? JSON.parse(payloadJson) : payloadJson;
    } catch (e) {}
    window.dispatchEvent(new CustomEvent('virtius:native-event', { detail: { type, payload } }));
  };

  function hasNative() {
    return typeof window.VirtiusNative !== 'undefined' && window.VirtiusNative !== null;
  }

  function callNative(method, payload, timeoutMs) {
    if (!hasNative() || typeof window.VirtiusNative[method] !== 'function') {
      return Promise.resolve({
        ok: false,
        code: 'WEB_ONLY',
        error: 'Recurso nativo disponível no app Android instalado.'
      });
    }
    return new Promise((resolve) => {
      const id = 'cb_' + (seq++) + '_' + Date.now();
      const timer = setTimeout(() => {
        if (pending.has(id)) {
          pending.delete(id);
          resolve({ ok: false, code: 'TIMEOUT', error: 'Tempo limite esgotado. Tente novamente.' });
        }
      }, timeoutMs || 45000);
      pending.set(id, {
        resolve: (val) => {
          clearTimeout(timer);
          resolve(val);
        }
      });
      try {
        window.VirtiusNative[method](id, JSON.stringify(payload || {}));
      } catch (e) {
        clearTimeout(timer);
        pending.delete(id);
        resolve({ ok: false, code: 'BRIDGE_ERROR', error: 'Falha ao chamar o módulo nativo.' });
      }
    });
  }

  // =========================================================================
  // Adaptador Web Firebase Spark (por referência, zero chaves no repositório)
  // =========================================================================
  let webCtx = null;
  let webInitPromise = null;
  const knownWebProfileUids = new Set();

  function currentLocalQuotaWindow() {
    const now = new Date();
    const tzId = ((typeof Intl !== 'undefined' && Intl.DateTimeFormat)
      ? Intl.DateTimeFormat().resolvedOptions().timeZone
      : '') || 'UTC';
    // Date.getTimezoneOffset() retorna UTC - local em minutos; invertemos para local - UTC (-720..840)
    const rawOffset = -now.getTimezoneOffset();
    const tzOffsetMinutes = Math.max(-720, Math.min(840, Math.trunc(rawOffset)));
    const y = now.getFullYear();
    const m = String(now.getMonth() + 1).padStart(2, '0');
    const d = String(now.getDate()).padStart(2, '0');
    const dayKey = y + '-' + m + '-' + d;
    const nextMidnight = new Date(y, now.getMonth(), now.getDate() + 1, 0, 0, 0, 0);
    const msUntilReset = Math.max(60000, nextMidnight.getTime() - now.getTime());
    return { dayKey, tzId: String(tzId).slice(0, 64), tzOffsetMinutes, msUntilReset };
  }

  function formatRemaining(ms) {
    const safeMs = Math.max(60000, Number(ms) || 60000);
    const totalMins = Math.floor(safeMs / 60000);
    const hours = Math.floor(totalMins / 60);
    const mins = totalMins % 60;
    if (hours > 0 && mins > 0) return hours + 'h ' + mins + 'min';
    if (hours > 0) return hours + 'h';
    return mins + 'min';
  }

  function friendlyWebAuthError(err) {
    const code = String((err && err.code) || '');
    if (code.includes('invalid-email')) return 'Confira o formato do e-mail digitado.';
    if (code.includes('wrong-password') || code.includes('invalid-credential')) return 'E-mail ou senha incorretos.';
    if (code.includes('user-not-found')) return 'Não encontramos uma conta com esse e-mail.';
    if (code.includes('email-already-in-use')) return 'Já existe uma conta VIRTIUS com esse e-mail.';
    if (code.includes('weak-password')) return 'Crie uma senha mais forte (pelo menos 6 caracteres).';
    if (code.includes('too-many-requests')) return 'Muitas tentativas seguidas. Aguarde alguns minutos e tente novamente.';
    if (code.includes('network-request-failed')) return 'Sem conexão com a internet. Verifique sua rede.';
    return 'Não foi possível autenticar agora (' + (code || 'erro') + '). Tente novamente.';
  }

  function isEvaluationPrompt(prompt) {
    const p = String(prompt || '').toLowerCase();
    const keywords = [
      'avalia', 'plano', 'periodiza', 'ficha', 'monta', 'monte',
      'gera', 'gere', 'cria', 'crie', 'novo treino', 'treino novo',
      'quero um treino', 'preciso de um treino', 'ajusta', 'ajuste',
      'trocar', 'troca', 'carga', 'slot', 'cardio', 'alongamento', 'aquecimento'
    ];
    return keywords.some((k) => p.includes(k));
  }

  const NOOS_SYSTEM_PROMPT = [
    'Você é a noos, a treinadora de IA do app VIRTIUS. Responda SEMPRE em português do Brasil, de forma direta, acolhedora e segura.',
    'Respeite estritamente limitações/lesões do usuário (joelho, coluna/escoliose, ombro, punho) e nunca substitua avaliação médica.',
    'Nunca invente dados de login ou mencione chaves/tokens.',
    'Regra importante ao pedir treino: quando o usuário pedir para montar, criar ou gerar um treino e ainda NÃO tiver dito se quer cardio ou alongamentos/aquecimentos, pergunte primeiro se ele quer incluir cardio (musculação: esteira, escada, elíptico ou bike; calistenia: cardio com o corpo) e alongamentos/aquecimentos simples (nesse caso retorne "plan": null e faça a pergunta curta e clara em "reply").',
    'Quando já tiver a preferência (ou o usuário confirmar/especificar), gere "plan" ordenando os exercícios de cada dia nesta ordem exata:',
    '1) Cardio (use "durationMin": 15, "sets": 1, "repMin": 15, "repMax": 15)',
    '2) Alongamentos/Aquecimentos (use "phase": "antes" ou "depois", "sets": 1, "repMin": 30, "repMax": 30)',
    '3) Exercícios principais de musculação ou calistenia.',
    'Retorne EXCLUSIVAMENTE um JSON válido (sem markdown, sem ```json) com esta estrutura:',
    '{ "title": "título curto (até 40 caracteres)", "subtitle": "subtítulo curto (até 60 caracteres)", "reply": "resposta clara e objetiva (até 500 caracteres)", "action": "create_plan | adjust_load | advice", "plan": null ou { "title": "nome curto do plano", "kind": "extra" ou "calistenia", "badge": "etiqueta curta", "context": "resumo curto", "levelLabel": "Iniciante | Intermediário | Veterano", "rest": 60, "adaptNote": "nota opcional", "days": [ { "sub": "foco do dia", "ex": [ { "name": "Nome do exercício em PT-BR", "sets": 3, "repMin": 10, "repMax": 15, "durationMin": null, "phase": null } ] } ] } }',
    'Para calistenia em casa, use exercícios com o peso do corpo sem equipamentos.'
  ].join('\n');

  async function discoverWebFirebaseConfig() {
    if (window.VIRTIUS_FIREBASE_WEB_CONFIG && typeof window.VIRTIUS_FIREBASE_WEB_CONFIG === 'object' && window.VIRTIUS_FIREBASE_WEB_CONFIG.apiKey) {
      return window.VIRTIUS_FIREBASE_WEB_CONFIG;
    }
    const proto = (typeof location !== 'undefined' && location.protocol) || '';
    const host = (typeof location !== 'undefined' && location.hostname) || '';
    if ((proto !== 'https:' && proto !== 'http:') || host === 'appassets.androidplatform.net') {
      return null;
    }
    try {
      const ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
      const t = ctrl ? setTimeout(() => ctrl.abort(), 1500) : null;
      const resp = await fetch('/__/firebase/init.json', ctrl ? { signal: ctrl.signal } : undefined);
      if (t) clearTimeout(t);
      if (!resp.ok) return null;
      const cfg = await resp.json();
      return (cfg && cfg.apiKey && cfg.projectId) ? cfg : null;
    } catch (e) {
      return null;
    }
  }

  async function initWebFirebaseIfAvailable() {
    if (hasNative()) return false;
    if (webCtx) return true;
    if (webInitPromise) return webInitPromise;

    webInitPromise = (async () => {
      const cfg = await discoverWebFirebaseConfig();
      if (!cfg) return false;
      try {
        const base = 'https://www.gstatic.com/firebasejs/' + FIREBASE_WEB_SDK_VERSION + '/';
        const [appMod, authMod, fsMod, aiMod] = await Promise.all([
          import(base + 'firebase-app.js'),
          import(base + 'firebase-auth.js'),
          import(base + 'firebase-firestore.js'),
          import(base + 'firebase-ai.js').catch(() => null)
        ]);
        const app = appMod.getApps().length ? appMod.getApps()[0] : appMod.initializeApp(cfg);
        const siteKey = cfg.recaptchaSiteKey || cfg.appCheckSiteKey || (window.VIRTIUS_CONFIG && window.VIRTIUS_CONFIG.recaptchaSiteKey) || '';
        if (siteKey) {
          try {
            const acMod = await import(base + 'firebase-app-check.js');
            const Provider = acMod.ReCaptchaEnterpriseProvider || acMod.ReCaptchaV3Provider;
            acMod.initializeAppCheck(app, { provider: new Provider(siteKey), isTokenAutoRefreshEnabled: true });
          } catch (e) {}
        }
        const auth = authMod.getAuth(app);
        const dbId = cfg.firestoreDatabaseId || (window.VIRTIUS_CONFIG && window.VIRTIUS_CONFIG.firestoreDatabaseId) || '';
        const db = dbId ? fsMod.getFirestore(app, dbId) : fsMod.getFirestore(app);
        await new Promise((resolve) => {
          const unsub = authMod.onAuthStateChanged(auth, () => { unsub(); resolve(); }, () => resolve());
        });
        webCtx = { cfg, app, auth, db, authMod, fsMod, aiMod };
        return true;
      } catch (e) {
        return false;
      }
    })();

    return webInitPromise;
  }

  function serializeFirestoreData(obj) {
    if (!obj || typeof obj !== 'object') return {};
    const out = {};
    Object.keys(obj).forEach((k) => {
      const v = obj[k];
      if (v && typeof v.toMillis === 'function') out[k] = v.toMillis();
      else if (Array.isArray(v)) out[k] = v.slice();
      else if (v && typeof v === 'object') out[k] = serializeFirestoreData(v);
      else out[k] = v;
    });
    return out;
  }

  async function buildWebUserJson(user) {
    const { db, fsMod } = webCtx;
    let snapData = null;
    try {
      const snap = await fsMod.getDoc(fsMod.doc(db, 'users', user.uid));
      if (snap.exists()) {
        snapData = snap.data();
        knownWebProfileUids.add(user.uid);
      }
    } catch (e) {}
    const isGoogle = Array.isArray(user.providerData) && user.providerData.some((p) => p && p.providerId === 'google.com');
    return {
      signedIn: true,
      uid: user.uid,
      email: user.email || '',
      displayName: (snapData && snapData.name) || user.displayName || '',
      photoUrl: (snapData && snapData.avatarUrl) || user.photoURL || '',
      provider: isGoogle ? 'google' : 'email',
      onboardingCompleted: !!(snapData && snapData.onboardingCompleted === true),
      firebaseConfigured: true
    };
  }

  const webAdapter = {
    async getAuthState() {
      if (!(await initWebFirebaseIfAvailable())) {
        return { signedIn: false, onboardingCompleted: false, firebaseConfigured: false };
      }
      const user = webCtx.auth.currentUser;
      if (!user) return { signedIn: false, onboardingCompleted: false, firebaseConfigured: true };
      return buildWebUserJson(user);
    },
    async signInWithEmail(email, password) {
      if (!(await initWebFirebaseIfAvailable())) {
        return { ok: false, code: 'NOT_CONFIGURED', error: 'Firebase Web ainda não configurado por referência neste ambiente.' };
      }
      try {
        const cred = await webCtx.authMod.signInWithEmailAndPassword(webCtx.auth, String(email || '').trim(), String(password || ''));
        return { ok: true, user: await buildWebUserJson(cred.user) };
      } catch (e) {
        return { ok: false, error: friendlyWebAuthError(e) };
      }
    },
    async signUpWithEmail(email, password, name) {
      if (!(await initWebFirebaseIfAvailable())) {
        return { ok: false, code: 'NOT_CONFIGURED', error: 'Firebase Web ainda não configurado por referência neste ambiente.' };
      }
      try {
        const cred = await webCtx.authMod.createUserWithEmailAndPassword(webCtx.auth, String(email || '').trim(), String(password || ''));
        if (name && String(name).trim()) {
          try { await webCtx.authMod.updateProfile(cred.user, { displayName: String(name).trim() }); } catch (e) {}
        }
        return { ok: true, user: await buildWebUserJson(cred.user) };
      } catch (e) {
        return { ok: false, error: friendlyWebAuthError(e) };
      }
    },
    async signInWithGoogle() {
      if (!(await initWebFirebaseIfAvailable())) {
        return { ok: false, code: 'NOT_CONFIGURED', error: 'Firebase Web ainda não configurado por referência neste ambiente.' };
      }
      try {
        const provider = new webCtx.authMod.GoogleAuthProvider();
        const cred = await webCtx.authMod.signInWithPopup(webCtx.auth, provider);
        return { ok: true, user: await buildWebUserJson(cred.user) };
      } catch (e) {
        const code = String((e && e.code) || '');
        if (code.includes('popup-closed-by-user') || code.includes('cancelled-popup-request')) {
          return { ok: false, cancelled: true };
        }
        return { ok: false, error: friendlyWebAuthError(e) };
      }
    },
    async sendPasswordReset(email) {
      if (!(await initWebFirebaseIfAvailable())) {
        return { ok: false, code: 'NOT_CONFIGURED', error: 'Firebase Web ainda não configurado.' };
      }
      try {
        await webCtx.authMod.sendPasswordResetEmail(webCtx.auth, String(email || '').trim());
        return { ok: true };
      } catch (e) {
        return { ok: false, error: friendlyWebAuthError(e) };
      }
    },
    async signOut() {
      if (webCtx) {
        try { await webCtx.authMod.signOut(webCtx.auth); } catch (e) {}
      }
      return { ok: true };
    },
    async deleteAccount(payload) {
      if (!(await initWebFirebaseIfAvailable())) return { ok: false, code: 'NOT_CONFIGURED', error: 'Firebase não configurado.' };
      const user = webCtx.auth.currentUser;
      if (!user) return { ok: false, code: 'NOT_SIGNED_IN', error: 'Não autenticado.' };
      const providers = (user.providerData || []).map((p) => p.providerId);
      const isGoogle = providers.includes('google.com');
      const isPassword = providers.includes('password');
      const provider = (isGoogle && !isPassword) ? 'google' : 'password';
      const lastSignIn = Number((user.metadata && Date.parse(user.metadata.lastSignInTime)) || 0);
      const recentLogin = Date.now() - lastSignIn < 5 * 60 * 1000;
      const password = payload && payload.password ? String(payload.password) : '';
      const reauthGoogle = !!(payload && payload.reauthGoogle);
      if (!recentLogin && !password && !reauthGoogle) {
        return { ok: false, code: 'REQUIRES_REAUTH', provider, error: 'Confirme sua identidade para excluir a conta.' };
      }
      try {
        if (reauthGoogle) {
          await webCtx.authMod.reauthenticateWithPopup(user, new webCtx.authMod.GoogleAuthProvider());
        } else if (password) {
          const cred = webCtx.authMod.EmailAuthProvider.credential(user.email || '', password);
          await webCtx.authMod.reauthenticateWithCredential(user, cred);
        }
        const { db, fsMod } = webCtx;
        const batch = fsMod.writeBatch(db);
        [['plans', 'state'], ['history', 'state'], ['health', 'state'], ['aiQuota', 'daily']].forEach(([col, id]) => {
          batch.delete(fsMod.doc(db, 'users', user.uid, col, id));
        });
        batch.delete(fsMod.doc(db, 'users', user.uid));
        await batch.commit();
        await webCtx.authMod.deleteUser(user);
        knownWebProfileUids.delete(user.uid);
        return { ok: true };
      } catch (e) {
        if (String((e && e.code) || '').includes('requires-recent-login')) {
          return { ok: false, code: 'REQUIRES_REAUTH', provider, error: 'Confirme sua identidade para concluir a exclusão.' };
        }
        return { ok: false, code: 'DELETE_FAILED', error: friendlyWebAuthError(e) };
      }
    },
    async loadUserBundle() {
      if (!(await initWebFirebaseIfAvailable())) return { ok: false, code: 'NOT_CONFIGURED' };
      const uid = webCtx.auth.currentUser && webCtx.auth.currentUser.uid;
      if (!uid) return { ok: false, error: 'Não autenticado.' };
      try {
        const { db, fsMod } = webCtx;
        const [pSnap, plSnap, hiSnap, heSnap] = await Promise.all([
          fsMod.getDoc(fsMod.doc(db, 'users', uid)),
          fsMod.getDoc(fsMod.doc(db, 'users', uid, 'plans', 'state')),
          fsMod.getDoc(fsMod.doc(db, 'users', uid, 'history', 'state')),
          fsMod.getDoc(fsMod.doc(db, 'users', uid, 'health', 'state'))
        ]);
        if (pSnap.exists()) knownWebProfileUids.add(uid);
        const res = { ok: true };
        if (pSnap.exists()) res.profile = serializeFirestoreData(pSnap.data());
        if (plSnap.exists()) res.plans = serializeFirestoreData(plSnap.data());
        if (hiSnap.exists()) res.history = serializeFirestoreData(hiSnap.data());
        if (heSnap.exists()) res.health = serializeFirestoreData(heSnap.data());
        return res;
      } catch (e) {
        return { ok: false, error: 'Falha ao sincronizar seus dados.' };
      }
    },
    async saveProfile(p) {
      if (!(await initWebFirebaseIfAvailable())) return { ok: false };
      const uid = webCtx.auth.currentUser && webCtx.auth.currentUser.uid;
      if (!uid || !p) return { ok: false };
      try {
        const { db, fsMod } = webCtx;
        const data = {
          name: String(p.name || 'Atleta').slice(0, 80),
          provider: p.provider === 'google' ? 'google' : 'email',
          onboardingCompleted: p.onboardingCompleted !== false,
          updatedAt: fsMod.serverTimestamp(),
          weeklyGoal: Math.min(7, Math.max(1, Math.trunc(Number(p.weeklyGoal) || 3))),
          division: Math.min(5, Math.max(2, Math.trunc(Number(p.division) || 3))),
          limitText: String(p.limitText || '').slice(0, 100),
          weightKg: (typeof p.weightKg === 'number' && p.weightKg > 0 && p.weightKg <= 500) ? p.weightKg : null,
          heightCm: (typeof p.heightCm === 'number' && p.heightCm > 0 && p.heightCm <= 300) ? p.heightCm : null,
          goalWeightKg: (typeof p.goalWeightKg === 'number' && p.goalWeightKg > 0 && p.goalWeightKg <= 500) ? p.goalWeightKg : null,
          avatarUrl: (typeof p.avatarUrl === 'string' && /^https?:\/\//.test(p.avatarUrl)) ? p.avatarUrl.slice(0, 1024) : null
        };
        if (p.email) data.email = String(p.email).trim().slice(0, 160);
        if (typeof p.age === 'number' && p.age >= 0 && p.age <= 130) data.age = p.age;
        if (p.objective) data.objective = String(p.objective).trim().slice(0, 60);
        if (Array.isArray(p.modalities)) data.modalities = p.modalities.slice(0, 5).map((x) => String(x).slice(0, 40));
        if (p.level) data.level = String(p.level).trim().slice(0, 30);
        if (p.levelLabel) data.levelLabel = String(p.levelLabel).trim().slice(0, 40);
        if (Array.isArray(p.limits)) data.limits = p.limits.slice(0, 10).map((x) => String(x).slice(0, 80));
        if (p.routineTimes && typeof p.routineTimes === 'object') {
          const rt = {};
          ['training', 'sleep', 'wake'].forEach((k) => { if (p.routineTimes[k]) rt[k] = String(p.routineTimes[k]).slice(0, 10); });
          if (Object.keys(rt).length) data.routineTimes = rt;
        }
        if (p.uiPrefs && typeof p.uiPrefs === 'object') {
          const up = {};
          Object.keys(p.uiPrefs).slice(0, 25).forEach((k) => { up[k] = !!p.uiPrefs[k]; });
          data.uiPrefs = up;
        }
        const ref = fsMod.doc(db, 'users', uid);
        if (!knownWebProfileUids.has(uid)) {
          const snap = await fsMod.getDoc(ref).catch(() => null);
          if (!snap || !snap.exists()) data.createdAt = fsMod.serverTimestamp();
          knownWebProfileUids.add(uid);
        }
        await fsMod.setDoc(ref, data, { merge: true });
        return { ok: true };
      } catch (e) {
        return { ok: false };
      }
    },
    async savePlans(payload, slotsCount) {
      if (!(await initWebFirebaseIfAvailable())) return { ok: false };
      const uid = webCtx.auth.currentUser && webCtx.auth.currentUser.uid;
      if (!uid) return { ok: false };
      try {
        const { db, fsMod } = webCtx;
        await fsMod.setDoc(fsMod.doc(db, 'users', uid, 'plans', 'state'), {
          payload: String(payload || '{}').slice(0, 200000),
          slotsCount: Math.min(10, Math.max(1, Math.trunc(Number(slotsCount) || 1))),
          updatedAt: fsMod.serverTimestamp()
        });
        return { ok: true };
      } catch (e) {
        return { ok: false };
      }
    },
    async saveHistory(logsJson, feelingsJson) {
      if (!(await initWebFirebaseIfAvailable())) return { ok: false };
      const uid = webCtx.auth.currentUser && webCtx.auth.currentUser.uid;
      if (!uid) return { ok: false };
      try {
        const { db, fsMod } = webCtx;
        await fsMod.setDoc(fsMod.doc(db, 'users', uid, 'history', 'state'), {
          logsJson: String(logsJson || '{}').slice(0, 200000),
          feelingsJson: String(feelingsJson || '{}').slice(0, 100000),
          updatedAt: fsMod.serverTimestamp()
        });
        return { ok: true };
      } catch (e) {
        return { ok: false };
      }
    },
    async saveHealth(payload) {
      if (!(await initWebFirebaseIfAvailable())) return { ok: false };
      const uid = webCtx.auth.currentUser && webCtx.auth.currentUser.uid;
      if (!uid) return { ok: false };
      try {
        const { db, fsMod } = webCtx;
        await fsMod.setDoc(fsMod.doc(db, 'users', uid, 'health', 'state'), {
          payload: String(payload || '{}').slice(0, 100000),
          updatedAt: fsMod.serverTimestamp()
        });
        return { ok: true };
      } catch (e) {
        return { ok: false };
      }
    },
    async getNoesisQuotaStatus() {
      const win = currentLocalQuotaWindow();
      if (!(await initWebFirebaseIfAvailable()) || !webCtx.auth.currentUser) {
        return { ok: false, available: false, usedToday: 0, dailyLimit: DAILY_EVALUATION_LIMIT, remaining: DAILY_EVALUATION_LIMIT, dayKey: win.dayKey, tzId: win.tzId };
      }
      try {
        const { db, fsMod } = webCtx;
        const snap = await fsMod.getDoc(fsMod.doc(db, 'users', webCtx.auth.currentUser.uid, 'aiQuota', 'daily'));
        const data = snap.exists() ? snap.data() : null;
        const usedToday = (data && data.dayKey === win.dayKey) ? Math.max(0, Number(data.dailyCount) || 0) : 0;
        const remaining = Math.max(0, DAILY_EVALUATION_LIMIT - usedToday);
        const out = { ok: true, available: remaining > 0, usedToday, dailyLimit: DAILY_EVALUATION_LIMIT, remaining, dayKey: win.dayKey, tzId: win.tzId };
        if (remaining === 0) out.retryAfterText = formatRemaining(win.msUntilReset);
        return out;
      } catch (e) {
        return { ok: false, available: false };
      }
    },
    async askNoesis(prompt, context) {
      if (typeof navigator !== 'undefined' && navigator.onLine === false) {
        return { ok: false, code: 'OFFLINE', error: 'Sem conexão com a internet. Reconecte-se e tente novamente.' };
      }
      if (!(await initWebFirebaseIfAvailable()) || !webCtx.aiMod) {
        return {
          ok: false,
          code: 'NOT_CONFIGURED',
          error: 'A noos online funciona conectada ao Firebase Spark (Firebase AI Logic). Nenhuma resposta simulada foi gerada.'
        };
      }
      const user = webCtx.auth.currentUser;
      if (!user) {
        return { ok: false, code: 'AUTH_REQUIRED', error: 'Faça login com e-mail ou Google para usar a noos online.' };
      }
      const { app, db, fsMod, aiMod, cfg } = webCtx;
      const win = currentLocalQuotaWindow();
      const isEval = isEvaluationPrompt(prompt);
      const quotaRef = fsMod.doc(db, 'users', user.uid, 'aiQuota', 'daily');
      let quotaData = null;
      if (isEval) {
        try {
          const snap = await fsMod.getDoc(quotaRef);
          if (snap.exists()) quotaData = snap.data();
        } catch (e) {
          return { ok: false, code: 'UNAVAILABLE', error: 'Não consegui verificar seu limite diário no Firestore.' };
        }
      }
      const currentTotalCount = Number((quotaData && quotaData.count) || 0);
      const usedToday = (quotaData && quotaData.dayKey === win.dayKey) ? Math.max(0, Number(quotaData.dailyCount) || 0) : 0;
      if (isEval && usedToday >= DAILY_EVALUATION_LIMIT) {
        return {
          ok: false,
          code: 'QUOTA_DAILY',
          usedToday,
          dailyLimit: DAILY_EVALUATION_LIMIT,
          remaining: 0,
          dayKey: win.dayKey,
          tzId: win.tzId,
          retryAfterText: formatRemaining(win.msUntilReset),
          error: 'Você já usou suas ' + DAILY_EVALUATION_LIMIT + ' avaliações diárias da noos hoje (' + win.tzId + ').'
        };
      }
      const modelName = (cfg && cfg.noosModel) || DEFAULT_NOOS_MODEL;
      try {
        const ai = aiMod.getAI(app, { backend: new aiMod.GoogleAIBackend() });
        const model = aiMod.getGenerativeModel(ai, {
          model: modelName,
          systemInstruction: NOOS_SYSTEM_PROMPT,
          generationConfig: { temperature: 0.6, maxOutputTokens: 4096, responseMimeType: 'application/json' }
        });
        const userMessage = 'Contexto do usuário (apenas dados de treino/perfil; data local ' + win.dayKey + ', fuso ' + win.tzId + '): '
          + JSON.stringify(context || {}) + '\n\nPedido do usuário: ' + String(prompt || '').slice(0, 1200);
        const result = await model.generateContent(userMessage);
        const rawText = String((result && result.response && result.response.text && result.response.text()) || '').trim();
        if (!rawText) return { ok: false, code: 'UNAVAILABLE', error: 'A noos retornou resposta vazia. Tente novamente.' };
        const cleanJson = rawText.replace(/^```json\s*/i, '').replace(/^```\s*/, '').replace(/\s*```$/, '').trim();
        const parsed = JSON.parse(cleanJson);
        parsed.ok = true;
        parsed.model = modelName;
        if (isEval) {
          const newDailyCount = usedToday + 1;
          const remaining = Math.max(0, DAILY_EVALUATION_LIMIT - newDailyCount);
          try {
            await fsMod.setDoc(quotaRef, {
              dayKey: win.dayKey,
              dailyCount: newDailyCount,
              count: currentTotalCount + 1,
              tzId: win.tzId,
              tzOffsetMinutes: win.tzOffsetMinutes,
              lastUsedAt: fsMod.serverTimestamp(),
              lastModel: String(modelName).slice(0, 64)
            });
            parsed.usedToday = newDailyCount;
            parsed.dailyLimit = DAILY_EVALUATION_LIMIT;
            parsed.remaining = remaining;
            parsed.dayKey = win.dayKey;
            parsed.tzId = win.tzId;
            parsed.quotaMessage = 'Avaliação ' + newDailyCount + ' de ' + DAILY_EVALUATION_LIMIT + ' usada hoje (renova à meia-noite no seu fuso).';
          } catch (e) {
            parsed.quotaMessage = 'Avaliação concluída.';
          }
        }
        return parsed;
      } catch (e) {
        return { ok: false, code: 'UNAVAILABLE', error: 'A noos está indisponível agora (' + modelName + '). Tente novamente.' };
      }
    }
  };

  function hasFirebase() {
    return hasNative() || !!webCtx || !!(window.VIRTIUS_FIREBASE_WEB_CONFIG && window.VIRTIUS_FIREBASE_WEB_CONFIG.apiKey);
  }

  function getTransport() {
    if (hasNative()) return 'native';
    if (webCtx || (window.VIRTIUS_FIREBASE_WEB_CONFIG && window.VIRTIUS_FIREBASE_WEB_CONFIG.apiKey)) return 'web';
    return 'none';
  }

  function getConfig() {
    const fallback = {
      allowTestSkipLogin: false,
      isNativeAndroid: false,
      transport: getTransport(),
      sparkOnly: true,
      firebaseConfigured: !!webCtx,
      googleSignInConfigured: !!webCtx,
      noosBackend: 'ai_logic',
      noosModel: DEFAULT_NOOS_MODEL,
      noosDailyLimit: DAILY_EVALUATION_LIMIT,
      appVersion: DEFAULT_APP_VERSION,
      gitCommit: 'local',
      buildType: 'web'
    };
    if (hasNative() && typeof window.VirtiusNative.getConfigSync === 'function') {
      try {
        const parsed = JSON.parse(window.VirtiusNative.getConfigSync());
        window.VIRTIUS_CONFIG = Object.assign({}, fallback, parsed);
        return window.VIRTIUS_CONFIG;
      } catch (e) {}
    }
    if (window.VIRTIUS_CONFIG && typeof window.VIRTIUS_CONFIG === 'object') {
      return Object.assign({}, fallback, window.VIRTIUS_CONFIG);
    }
    return fallback;
  }

  // Safe area insets injected by Android MainActivity (edge-to-edge)
  window.__virtiusApplyInsets = function (topPx, bottomPx, leftPx, rightPx) {
    const root = document.documentElement;
    root.style.setProperty('--native-sat', Math.max(0, Number(topPx) || 0) + 'px');
    root.style.setProperty('--native-sab', Math.max(0, Number(bottomPx) || 0) + 'px');
    root.style.setProperty('--native-sal', Math.max(0, Number(leftPx) || 0) + 'px');
    root.style.setProperty('--native-sar', Math.max(0, Number(rightPx) || 0) + 'px');
  };

  window.VirtiusBackend = {
    isNative: hasNative,
    hasFirebase,
    getTransport,
    init: () => hasNative() ? Promise.resolve(true) : initWebFirebaseIfAvailable(),
    getConfig,
    getAuthState: () => hasNative() ? callNative('getAuthState', {}) : webAdapter.getAuthState(),
    signInWithEmail: (email, password) => hasNative() ? callNative('signInWithEmail', { email, password }) : webAdapter.signInWithEmail(email, password),
    signUpWithEmail: (email, password, name) => hasNative() ? callNative('signUpWithEmail', { email, password, name }) : webAdapter.signUpWithEmail(email, password, name),
    signInWithGoogle: () => hasNative() ? callNative('signInWithGoogle', {}) : webAdapter.signInWithGoogle(),
    sendPasswordReset: (email) => hasNative() ? callNative('sendPasswordReset', { email }) : webAdapter.sendPasswordReset(email),
    signOut: () => hasNative() ? callNative('signOut', {}) : webAdapter.signOut(),
    deleteAccount: (payload) => hasNative() ? callNative('deleteAccount', payload || {}, 180000) : webAdapter.deleteAccount(payload || {}),
    loadUserBundle: () => hasNative() ? callNative('loadUserBundle', {}) : webAdapter.loadUserBundle(),
    saveProfile: (profile) => hasNative() ? callNative('saveProfile', { profile }) : webAdapter.saveProfile(profile),
    savePlans: (payload, slotsCount) => hasNative() ? callNative('savePlans', { payload, slotsCount }) : webAdapter.savePlans(payload, slotsCount),
    saveHistory: (logsJson, feelingsJson) => hasNative() ? callNative('saveHistory', { logsJson, feelingsJson }) : webAdapter.saveHistory(logsJson, feelingsJson),
    saveHealth: (payload) => hasNative() ? callNative('saveHealth', { payload }) : webAdapter.saveHealth(payload),
    uploadAvatar: (dataUrl) => hasNative()
      ? callNative('uploadAvatar', { dataUrl })
      : Promise.resolve({ ok: false, code: 'SPARK_LOCAL_ONLY', error: 'Upload de foto na nuvem requer Storage; foto mantida localmente no plano Spark.' }),
    deleteAvatar: () => hasNative() ? callNative('deleteAvatar', {}) : Promise.resolve({ ok: true }),
    askNoesis: (prompt, context) => hasNative() ? callNative('askNoesis', { prompt, context }, 65000) : webAdapter.askNoesis(prompt, context),
    getNoesisQuotaStatus: () => hasNative() ? callNative('getNoesisQuotaStatus', {}) : webAdapter.getNoesisQuotaStatus(),
    healthConnectStatus: () => callNative('healthConnectStatus', {}),
    healthConnectRequest: () => callNative('healthConnectRequest', {}),
    healthConnectDisconnect: () => callNative('healthConnectDisconnect', {}),
    shareText: (title, text) => callNative('shareText', { title, text }),
    exportPlanFile: (filename, jsonContent) => callNative('exportPlanFile', { filename, jsonContent }),
    copyText: (text) => callNative('copyText', { text })
  };

  // ---- Excluir conta e dados (Perfil, ao lado de "Sair da conta") ----
  function clearAllLocalData() {
    try { localStorage.clear(); } catch (e) { /* sem armazenamento */ }
    try { sessionStorage.clear(); } catch (e) { /* sem armazenamento */ }
  }

  function showDeleteAccountConfirm() {
    if (document.getElementById('deleteAccountBackdrop')) return;
    const backdrop = document.createElement('div');
    backdrop.id = 'deleteAccountBackdrop';
    backdrop.className = 'end-confirm-backdrop is-open';
    backdrop.style.position = 'fixed';
    backdrop.style.zIndex = '9999';
    backdrop.innerHTML =
      '<div class="end-confirm-card" role="dialog" aria-modal="true"' +
      ' aria-labelledby="deleteAccountTitle">' +
      '<h3 class="end-confirm-title" id="deleteAccountTitle">' +
      'Excluir conta e dados?</h3>' +
      '<p class="end-confirm-text">Isso apaga permanentemente sua conta, ' +
      'perfil, planos, histórico, dados de saúde e foto. ' +
      'Não dá para desfazer.</p>' +
      '<input id="deleteAccountPassword" class="glass-input" type="password"' +
      ' autocomplete="current-password" placeholder="Sua senha" hidden>' +
      '<p class="end-confirm-text" id="deleteAccountError" hidden></p>' +
      '<div class="end-confirm-actions">' +
      '<button type="button" class="end-confirm-keep"' +
      ' id="deleteAccountCancel">Cancelar</button>' +
      '<button type="button" class="end-confirm-end"' +
      ' id="deleteAccountConfirm">Excluir conta</button>' +
      '</div></div>';
    document.body.appendChild(backdrop);
    const confirmBtn = document.getElementById('deleteAccountConfirm');
    const cancelBtn = document.getElementById('deleteAccountCancel');
    const passwordInput = document.getElementById('deleteAccountPassword');
    const errorEl = document.getElementById('deleteAccountError');
    let step = 'confirm'; // confirm | password | google
    const close = () => backdrop.remove();
    const showError = (msg) => { errorEl.textContent = msg; errorEl.hidden = false; };
    cancelBtn.addEventListener('click', close);
    backdrop.addEventListener('click', (e) => { if (e.target === backdrop) close(); });
    confirmBtn.addEventListener('click', async () => {
      if (step === 'password' && !passwordInput.value) {
        showError('Digite sua senha para continuar.');
        passwordInput.focus();
        return;
      }
      confirmBtn.disabled = true;
      cancelBtn.disabled = true;
      confirmBtn.textContent = 'Excluindo...';
      try {
        const payload = step === 'password'
          ? { password: passwordInput.value }
          : step === 'google' ? { reauthGoogle: true } : {};
        const res = await window.VirtiusBackend.deleteAccount(payload);
        if (res && res.ok) {
          clearAllLocalData();
          location.reload(); // volta para a tela de login
          return;
        }
        if (res && res.code === 'REQUIRES_REAUTH') {
          if (res.provider === 'google') {
            step = 'google';
            confirmBtn.textContent = 'Confirmar com Google';
            showError('Por segurança, confirme sua conta Google para excluir.');
          } else {
            step = 'password';
            passwordInput.hidden = false;
            passwordInput.focus();
            confirmBtn.textContent = 'Excluir conta';
            showError('Por segurança, digite sua senha para excluir.');
          }
        } else {
          confirmBtn.textContent = 'Excluir conta';
          showError((res && res.error) || 'Não foi possível excluir a conta.');
        }
      } catch (e) {
        confirmBtn.textContent = 'Excluir conta';
        showError('Não foi possível excluir a conta. ' +
          'Verifique sua conexão e tente de novo.');
      } finally {
        confirmBtn.disabled = false;
        cancelBtn.disabled = false;
      }
    });
  }

  window.__virtiusDeleteAccountModal = showDeleteAccountConfirm;

  function injectDeleteAccountButton() {
    if (document.getElementById('deleteAccountProfileBtn')) return;
    const logoutBtn = document.getElementById('logoutBtn');
    if (!logoutBtn || document.getElementById('deleteAccountBtn')) return;
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.id = 'deleteAccountBtn';
    btn.className = logoutBtn.className; // mesmo visual do "Sair da conta"
    btn.textContent = 'Excluir conta e dados';
    btn.addEventListener('click', showDeleteAccountConfirm);
    logoutBtn.insertAdjacentElement('afterend', btn);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', injectDeleteAccountButton);
  } else {
    injectDeleteAccountButton();
  }
  // O Perfil pode ser montado depois do carregamento inicial.
  let injectTries = 0;
  const injectTimer = setInterval(() => {
    injectDeleteAccountButton();
    if (document.getElementById('deleteAccountProfileBtn') || document.getElementById('deleteAccountBtn') || ++injectTries > 20) {
      clearInterval(injectTimer);
    }
  }, 500);
})();
