/**
 * Reusable FoldPDF Brand Animation Components
 * - Non-blocking Splash Screen (800-1200ms target; dismisses as soon as ready without stalling startup)
 * - Reusable Operation Micro-Animations: open (unfold), merge (converge), split (separate), save (checkmark)
 * - Reduced-motion aware (respects OS prefers-reduced-motion and user setting)
 */
(() => {
  let themeMode = window.__FOLDPDF_BOOTSTRAP__?.themeMode || "system";
  let motion = window.__FOLDPDF_BOOTSTRAP__?.preferences?.motion;
  let skipSplash = Boolean(window.__FOLDPDF_BOOTSTRAP__?.preferences?.skipSplash);
  // A tab that was pulled out should be there as soon as it is loaded, without showing the home page first.
  const pulledOut = Boolean(window.__FOLDPDF_BOOTSTRAP__?.handoff);

  const FEEDBACK_SVGS = {
    open: `
      <svg class="brand-micro anim-open run" viewBox="0 0 120 120" aria-hidden="true">
        <polygon class="open-left" points="16,24 60,46 60,100 16,78" fill="#00B8A5"/>
        <polygon class="open-right" points="60,46 104,24 104,78 60,100" fill="#00695F"/>
        <polygon points="58.6,45.2 60,46 61.4,45.2 60.2,99.8 59.8,99.8" fill="#FFFFFF"/>
      </svg>`,
    merge: `
      <svg class="brand-micro anim-merge run" viewBox="0 0 120 120" aria-hidden="true">
        <g class="merge-left">
          <rect x="20" y="26" width="38" height="68" rx="5" fill="#00B8A5"/>
          <line x1="28" y1="45" x2="50" y2="45" stroke="#FFFFFF" stroke-width="3.5" stroke-linecap="round"/>
          <line x1="28" y1="58" x2="45" y2="58" stroke="#FFFFFF" stroke-width="3.5" stroke-linecap="round"/>
        </g>
        <g class="merge-right">
          <rect x="62" y="26" width="38" height="68" rx="5" fill="#00695F"/>
          <line x1="70" y1="45" x2="92" y2="45" stroke="#FFFFFF" stroke-width="3.5" stroke-linecap="round"/>
          <line x1="70" y1="58" x2="87" y2="58" stroke="#FFFFFF" stroke-width="3.5" stroke-linecap="round"/>
        </g>
      </svg>`,
    split: `
      <svg class="brand-micro anim-split run" viewBox="0 0 120 120" aria-hidden="true">
        <polygon class="split-left" points="18,24 58,44 58,98 18,78" fill="#00B8A5"/>
        <polygon class="split-right" points="62,44 102,24 102,78 62,98" fill="#00695F"/>
      </svg>`,
    save: `
      <svg class="brand-micro anim-save run" viewBox="0 0 120 120" aria-hidden="true">
        <circle class="save-ring" cx="60" cy="60" r="38" fill="#00B8A5"/>
        <path class="save-check" d="M40 61 L55 75 L82 46" fill="none" stroke="#FFFFFF" stroke-width="9" stroke-linecap="round" stroke-linejoin="round"/>
      </svg>`,
  };

  function getStoredThemeMode() {
    return themeMode;
  }

  function resolveTheme(mode) {
    if (mode === "dark" || mode === "light") return mode;
    return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches
      ? "dark"
      : "light";
  }

  function applyTheme(mode) {
    const cleanMode = mode === "dark" || mode === "light" ? mode : "system";
    themeMode = cleanMode;
    const resolved = resolveTheme(cleanMode);
    document.documentElement.setAttribute("data-theme", resolved);
    return { mode: cleanMode, resolved };
  }

  function isReducedMotion() {
    if (typeof motion === "boolean") return motion;
    return Boolean(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  }

  function applyReducedMotion(enabled) {
    motion = Boolean(enabled);
    document.documentElement.setAttribute("data-reduced-motion", String(Boolean(enabled)));
  }

  function initPreferences() {
    const mode = getStoredThemeMode();
    applyTheme(mode);
    if (typeof motion === "boolean") applyReducedMotion(motion);
    if (window.matchMedia) {
      window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
        if (getStoredThemeMode() === "system") {
          applyTheme("system");
          window.dispatchEvent(new Event("foldpdf-theme-changed"));
        }
      });
    }
  }

  let splashDismissed = false;
  const splashStartAt = performance.now();

  function isSkipSplash() {
    return Boolean(skipSplash);
  }

  function applySkipSplash(enabled) {
    skipSplash = Boolean(enabled);
  }

  function dismissSplashWhenReady(readyPromise) {
    const overlay = document.getElementById("splash-overlay");
    if (!overlay) return;

    const finish = (instant = false) => {
      if (splashDismissed) return;
      splashDismissed = true;
      overlay.classList.add("fade-out");
      if (instant || skipSplash) {
        overlay.classList.add("hidden");
        return;
      }
      setTimeout(() => overlay.classList.add("hidden"), isReducedMotion() ? 20 : 200);
    };

    if (skipSplash) {
      finish(true);
      return;
    }

    // Never block user interaction: clicking dismisses immediately
    overlay.addEventListener("click", () => finish(false), { once: true });

    Promise.resolve(readyPromise)
      .catch(() => {})
      .finally(() => {
        if (isReducedMotion() || skipSplash || pulledOut) {
          finish(skipSplash || pulledOut);
          return;
        }
        // Keep total splash within 800-1200ms without adding unnecessary delay if init took longer
        const elapsed = performance.now() - splashStartAt;
        const remaining = Math.max(0, Math.min(920 - elapsed, 920));
        setTimeout(() => finish(false), remaining);
      });
  }

  function replaySplashPreview() {
    const overlay = document.getElementById("splash-overlay");
    const card = document.getElementById("splash-card");
    if (!overlay || !card) return;
    splashDismissed = false;
    overlay.classList.remove("hidden", "fade-out");
    card.classList.remove("playing");
    void card.offsetWidth;
    card.classList.add("playing");
    const dur = isReducedMotion() ? 220 : 1020;
    setTimeout(() => {
      if (!splashDismissed) {
        splashDismissed = true;
        overlay.classList.add("fade-out");
        setTimeout(() => overlay.classList.add("hidden"), 200);
      }
    }, dur);
  }

  let feedbackTimer = null;
  function showFeedback(kind, message) {
    const badge = document.getElementById("action-feedback");
    const iconSlot = document.getElementById("action-feedback-icon");
    const textSlot = document.getElementById("action-feedback-text");
    if (!badge || !iconSlot || !textSlot) return;

    iconSlot.innerHTML = FEEDBACK_SVGS[kind] || "";
    textSlot.textContent = message;
    badge.classList.remove("hidden");
    clearTimeout(feedbackTimer);
    feedbackTimer = setTimeout(() => badge.classList.add("hidden"), 2600);
  }

  function animateSheetUnfold(el) {
    if (!el || isReducedMotion()) return;
    el.classList.remove("sheet-unfold");
    void el.offsetWidth;
    el.classList.add("sheet-unfold");
  }

  initPreferences();

  window.FoldAnimations = {
    applyTheme,
    getStoredThemeMode,
    resolveTheme,
    isReducedMotion,
    applyReducedMotion,
    isSkipSplash,
    applySkipSplash,
    dismissSplashWhenReady,
    replaySplashPreview,
    showFeedback,
    animateSheetUnfold,
  };
})();
