(function () {
  'use strict';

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

  function getConfig() {
    const fallback = {
      allowTestSkipLogin: false,
      isNativeAndroid: false,
      firebaseConfigured: false,
      googleSignInConfigured: false,
      appVersion: '2.0.2-test',
      gitCommit: 'local',
      buildType: 'web'
    };
    if (window.VIRTIUS_CONFIG && typeof window.VIRTIUS_CONFIG === 'object') {
      return Object.assign({}, fallback, window.VIRTIUS_CONFIG);
    }
    if (hasNative() && typeof window.VirtiusNative.getConfigSync === 'function') {
      try {
        const parsed = JSON.parse(window.VirtiusNative.getConfigSync());
        window.VIRTIUS_CONFIG = Object.assign({}, fallback, parsed);
        return window.VIRTIUS_CONFIG;
      } catch (e) {}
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
    getConfig,
    getAuthState: () => callNative('getAuthState', {}),
    signInWithEmail: (email, password) => callNative('signInWithEmail', { email, password }),
    signUpWithEmail: (email, password, name) => callNative('signUpWithEmail', { email, password, name }),
    signInWithGoogle: () => callNative('signInWithGoogle', {}),
    sendPasswordReset: (email) => callNative('sendPasswordReset', { email }),
    signOut: () => callNative('signOut', {}),
    deleteAccount: (payload) => callNative('deleteAccount', payload || {}, 180000),
    loadUserBundle: () => callNative('loadUserBundle', {}),
    saveProfile: (profile) => callNative('saveProfile', { profile }),
    savePlans: (payload, slotsCount) => callNative('savePlans', { payload, slotsCount }),
    saveHistory: (logsJson, feelingsJson) => callNative('saveHistory', { logsJson, feelingsJson }),
    saveHealth: (payload) => callNative('saveHealth', { payload }),
    uploadAvatar: (dataUrl) => callNative('uploadAvatar', { dataUrl }),
    deleteAvatar: () => callNative('deleteAvatar', {}),
    askNoesis: (prompt, context) => callNative('askNoesis', { prompt, context }),
    getNoesisQuotaStatus: () => callNative('getNoesisQuotaStatus', {}),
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
        const res = await callNative('deleteAccount', payload, 180000);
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
