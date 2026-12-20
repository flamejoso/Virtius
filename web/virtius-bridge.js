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

  function callNative(method, payload) {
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
      }, 45000);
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
      appVersion: '2.0.1-test',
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
})();
