"use strict";

const I18N = {
  sv: {
    appTitle: "Blodtrycksstatistik",
    appTitleShort: "Blodtryck",
    fetchLatest: "Hämta senaste",
    fetching: "Frågar mätaren…",
    unreachable: "Mätaren svarade inte. Är den på och inom räckhåll?",
    period: "Period",
    from: "Från",
    to: "Till",
    download: "Ladda ner Excel",
    readings: "Mätningar",
    showHidden: "Visa dolda",
    settings: "Inställningar",
    classification: "Klassificering i listan och exporten",
    classificationHint:
      "Gränserna avser mottagningsmätning. För hemmätning används ofta ≥ 135/85 mmHg som gräns (ESC/ESH).",
    p7: "7 dagar",
    p30: "30 dagar",
    p90: "90 dagar",
    thisMonth: "Denna månad",
    lastMonth: "Förra månaden",
    thisYear: "I år",
    all: "Allt",
    none: "Inga mätningar i perioden.",
    noneAtAll: "Inga mätningar sparade ännu. De hämtas löpande från Home Assistant.",
    count: (n) => (n === 1 ? "1 mätning" : `${n} mätningar`),
    hiddenCount: (n) => `${n} dold${n === 1 ? "" : "a"} tas inte med`,
    mean: "snitt",
    pulse: "puls",
    hide: "Dölj i exporten",
    unhide: "Ta med i exporten",
    hiddenTag: "Dold",
    synced: "Senast hämtat",
    stored: (n) => `${n} sparade totalt`,
    noDevice: "Ingen Omron-mätare hittades i Home Assistant.",
    syncError: "Hämtningen misslyckades",
    newReadings: (n) => (n ? `${n} ny${n === 1 ? "" : "a"} mätning${n === 1 ? "" : "ar"}` : "Inga nya mätningar"),
    failed: "Något gick fel",
    badRange: "Till-datumet ligger före från-datumet.",
  },
  en: {
    appTitle: "Blood pressure",
    appTitleShort: "BP",
    fetchLatest: "Get latest",
    fetching: "Asking the monitor…",
    unreachable: "The monitor did not answer. Is it on and in range?",
    period: "Period",
    from: "From",
    to: "To",
    download: "Download Excel",
    readings: "Readings",
    showHidden: "Show hidden",
    settings: "Settings",
    classification: "Classification in the list and export",
    classificationHint:
      "Thresholds are for office measurement. Home measurement commonly uses ≥ 135/85 mmHg (ESC/ESH).",
    p7: "7 days",
    p30: "30 days",
    p90: "90 days",
    thisMonth: "This month",
    lastMonth: "Last month",
    thisYear: "This year",
    all: "All",
    none: "No readings in this period.",
    noneAtAll: "No readings stored yet. They are fetched from Home Assistant continuously.",
    count: (n) => (n === 1 ? "1 reading" : `${n} readings`),
    hiddenCount: (n) => `${n} hidden, not exported`,
    mean: "mean",
    pulse: "pulse",
    hide: "Hide from export",
    unhide: "Include in export",
    hiddenTag: "Hidden",
    synced: "Last fetched",
    stored: (n) => `${n} stored in total`,
    noDevice: "No Omron monitor found in Home Assistant.",
    syncError: "Fetching failed",
    newReadings: (n) => (n ? `${n} new reading${n === 1 ? "" : "s"}` : "No new readings"),
    failed: "Something went wrong",
    badRange: "The end date is before the start date.",
  },
};

const state = {
  lang: "sv",
  today: null,
  boot: null,
  readings: [],
  preset: "p30",
  showHidden: false,
};

const $ = (id) => document.getElementById(id);

function t(key, ...args) {
  const v = (I18N[state.lang] && I18N[state.lang][key]) ?? I18N.en[key] ?? key;
  return typeof v === "function" ? v(...args) : v;
}

function applyTranslations() {
  document.documentElement.lang = state.lang;
  document.title = t("appTitle");
  document.querySelectorAll("[data-i18n]").forEach((el) => {
    el.textContent = t(el.dataset.i18n);
  });
  document.querySelectorAll("[data-i18n-aria]").forEach((el) => {
    el.setAttribute("aria-label", t(el.dataset.i18nAria));
    el.title = t(el.dataset.i18nAria);
  });
}

/* ---- api (relative URLs: required for HA ingress) ---- */

async function api(method, path, body) {
  const resp = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await resp.json().catch(() => null);
  if (!resp.ok) throw new Error((data && (data.message || data.error)) || resp.statusText);
  return data;
}

let toastTimer = null;
function toast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (el.hidden = true), 2600);
}

/* ---- dates (local calendar days as YYYY-MM-DD) ---- */

function parseDay(s) {
  const [y, m, d] = s.split("-").map(Number);
  return new Date(y, m - 1, d);
}
function fmtDay(date) {
  const p = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${p(date.getMonth() + 1)}-${p(date.getDate())}`;
}
function addDays(s, n) {
  const d = parseDay(s);
  d.setDate(d.getDate() + n);
  return fmtDay(d);
}

const PRESETS = {
  p7: (today) => [addDays(today, -6), today],
  p30: (today) => [addDays(today, -29), today],
  p90: (today) => [addDays(today, -89), today],
  thisMonth: (today) => [today.slice(0, 8) + "01", today],
  lastMonth: (today) => {
    const d = parseDay(today);
    const first = new Date(d.getFullYear(), d.getMonth() - 1, 1);
    const last = new Date(d.getFullYear(), d.getMonth(), 0);
    return [fmtDay(first), fmtDay(last)];
  },
  thisYear: (today) => [today.slice(0, 4) + "-01-01", today],
  all: (today) => [state.boot.stats.first_day || today, state.boot.stats.last_day > today ? state.boot.stats.last_day : today],
};

function renderPresets() {
  const box = $("presets");
  box.innerHTML = "";
  for (const key of Object.keys(PRESETS)) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "chip" + (state.preset === key ? " active" : "");
    b.textContent = t(key);
    b.addEventListener("click", () => {
      state.preset = key;
      const [from, to] = PRESETS[key](state.today);
      $("from").value = from;
      $("to").value = to;
      renderPresets();
      load();
    });
    box.appendChild(b);
  }
}

function range() {
  return [$("from").value, $("to").value];
}

/* ---- readings ---- */

const ICON_EYE =
  '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>';
const ICON_EYE_OFF =
  '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 19c-6.5 0-10-7-10-7a18.5 18.5 0 0 1 5.06-5.94"/><path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c6.5 0 10 7 10 7a18.5 18.5 0 0 1-2.16 3.19"/><path d="M1 1l22 22"/></svg>';

let loadSeq = 0;
async function load() {
  const [from, to] = range();
  updateExportLink();
  if (!from || !to) return;
  if (to < from) {
    state.readings = [];
    renderList();
    $("summary").textContent = t("badRange");
    return;
  }
  const seq = ++loadSeq;
  try {
    const data = await api("GET", `api/readings?from=${from}&to=${to}`);
    if (seq !== loadSeq) return;
    state.readings = data.readings;
  } catch (e) {
    toast(t("failed"));
    state.readings = [];
  }
  renderList();
}

function renderSummary() {
  const visible = state.readings.filter((r) => !r.hidden);
  const hidden = state.readings.length - visible.length;
  const el = $("summary");
  if (!visible.length) {
    el.textContent = state.readings.length ? t("hiddenCount", hidden) : "";
    return;
  }
  const avg = (k) => {
    const v = visible.map((r) => r[k]).filter((x) => x != null);
    return v.length ? Math.round(v.reduce((a, b) => a + b, 0) / v.length) : "–";
  };
  let text = `${t("count", visible.length)} · ${t("mean")} ${avg("sys")}/${avg("dia")} · ${t("pulse")} ${avg("bpm")}`;
  if (hidden) text += ` · ${t("hiddenCount", hidden)}`;
  el.textContent = text;
}

function updateExportLink() {
  const [from, to] = range();
  const btn = $("btn-export");
  const ok = from && to && to >= from && state.readings.some((r) => !r.hidden);
  btn.classList.toggle("disabled", !ok);
  btn.setAttribute("aria-disabled", String(!ok));
  btn.href = ok ? `api/export.xlsx?from=${from}&to=${to}` : "#";
}

function dayHeading(day) {
  const d = parseDay(day);
  return d.toLocaleDateString(state.lang === "sv" ? "sv-SE" : "en-GB", {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: d.getFullYear() === parseDay(state.today).getFullYear() ? undefined : "numeric",
  });
}

function renderList() {
  renderSummary();
  updateExportLink();
  const list = $("list");
  list.innerHTML = "";
  const hiddenTotal = state.readings.filter((r) => r.hidden).length;
  $("show-hidden-label").textContent = t("showHidden") + (hiddenTotal ? ` (${hiddenTotal})` : "");
  const shown = state.readings.filter((r) => state.showHidden || !r.hidden).slice().reverse();
  const empty = $("empty");
  empty.hidden = shown.length > 0;
  empty.textContent = state.boot && state.boot.stats.total ? t("none") : t("noneAtAll");

  let group = null;
  let currentDay = null;
  for (const r of shown) {
    if (r.date !== currentDay) {
      currentDay = r.date;
      const h = document.createElement("h3");
      h.className = "day";
      h.textContent = dayHeading(r.date);
      list.appendChild(h);
      group = document.createElement("div");
      group.className = "group";
      list.appendChild(group);
    }
    const row = document.createElement("div");
    row.className = "reading" + (r.hidden ? " is-hidden" : "");

    const time = document.createElement("div");
    time.className = "time";
    time.textContent = r.time;

    const bp = document.createElement("div");
    bp.className = "bp";
    bp.innerHTML = `<span class="sys">${r.sys}</span><span class="slash">/</span><span class="dia">${r.dia}</span><span class="unit">mmHg</span>`;

    const pulse = document.createElement("div");
    pulse.className = "pulse";
    pulse.innerHTML = `<svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true"><path fill="currentColor" d="M12 21s-7.5-4.6-9.6-9.2C.9 8.4 3 4.5 6.7 4.5c2 0 3.5 1.1 4.3 2.4h2c.8-1.3 2.3-2.4 4.3-2.4 3.7 0 5.8 3.9 4.3 7.3C19.5 16.4 12 21 12 21z"/></svg>${r.bpm ?? "–"}`;

    const meta = document.createElement("div");
    meta.className = "meta";
    if (r.category) {
      const pill = document.createElement("span");
      pill.className = `pill level-${r.level}`;
      pill.textContent = r.category_label;
      meta.appendChild(pill);
    }
    if (r.hidden) {
      const tag = document.createElement("span");
      tag.className = "pill hidden-tag";
      tag.textContent = t("hiddenTag");
      meta.appendChild(tag);
    }
    if (r.notes) {
      const n = document.createElement("span");
      n.className = "notes";
      n.textContent = r.notes;
      meta.appendChild(n);
    }

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "icon-btn small";
    btn.innerHTML = r.hidden ? ICON_EYE_OFF : ICON_EYE;
    btn.title = r.hidden ? t("unhide") : t("hide");
    btn.setAttribute("aria-label", btn.title);
    btn.addEventListener("click", async () => {
      try {
        const updated = await api("POST", `api/readings/${r.id}/hidden`, { hidden: !r.hidden });
        Object.assign(r, updated);
        renderList();
      } catch (e) {
        toast(t("failed"));
      }
    });

    row.append(time, bp, pulse, btn, meta);
    group.appendChild(row);
  }
}

/* ---- settings and status ---- */

function renderSettings() {
  const sel = $("scheme");
  sel.innerHTML = "";
  for (const s of state.boot.schemes) {
    const o = document.createElement("option");
    o.value = s.id;
    o.textContent = s.name;
    sel.appendChild(o);
  }
  sel.value = state.boot.scheme;
}

function renderStatus() {
  const st = state.boot.status;
  const parts = [];
  if (st.connected && !st.devices.length && st.last_sync) parts.push(t("noDevice"));
  if (st.devices.length) parts.push(st.devices.map((d) => d.name).join(", "));
  if (st.last_sync) {
    const d = new Date(st.last_sync);
    parts.push(`${t("synced")} ${d.toLocaleTimeString(state.lang === "sv" ? "sv-SE" : "en-GB", { hour: "2-digit", minute: "2-digit" })}`);
  }
  parts.push(t("stored", state.boot.stats.total));
  if (st.last_error) parts.push(`${t("syncError")}: ${st.last_error}`);
  parts.push(`v${state.boot.version}`);
  $("status").textContent = parts.join(" · ");
  $("status").classList.toggle("error", Boolean(st.last_error));
}

/* ---- HA theme sync (same approach as Gegessen) ---- */

const HA_VAR_MAP = {
  "--bg": "--primary-background-color",
  "--card": "--card-background-color",
  "--chip": "--secondary-background-color",
  "--ink": "--primary-text-color",
  "--ink-soft": "--secondary-text-color",
  "--line": "--divider-color",
  "--primary": "--primary-color",
  "--on-primary": "--text-primary-color",
  "--danger": "--error-color",
};

function applyHaTheme(parentDoc) {
  const cs = getComputedStyle(parentDoc.documentElement);
  for (const [ours, theirs] of Object.entries(HA_VAR_MAP)) {
    const value = cs.getPropertyValue(theirs).trim();
    if (value) document.documentElement.style.setProperty(ours, value);
  }
  const font = getComputedStyle(parentDoc.body).fontFamily;
  if (font) document.documentElement.style.setProperty("--font", font);
}

function syncHaTheme() {
  try {
    if (!window.parent || window.parent === window) return;
    const parentDoc = window.parent.document;
    applyHaTheme(parentDoc);
    let pending = null;
    new MutationObserver(() => {
      cancelAnimationFrame(pending);
      pending = requestAnimationFrame(() => applyHaTheme(parentDoc));
    }).observe(parentDoc.documentElement, { attributes: true, attributeFilter: ["style", "class"] });
  } catch (e) {
    /* cross-origin or no parent: fallback palette stays */
  }
}

function applyBoot(data) {
  const keep = { schemes: state.boot.schemes };
  state.boot = { ...state.boot, ...data, ...keep };
  if (data.today) state.today = data.today;
  renderStatus();
}

/* ---- boot ---- */

async function boot() {
  syncHaTheme();
  state.boot = await api("GET", "api/bootstrap");
  state.lang = state.boot.language in I18N ? state.boot.language : "en";
  state.today = state.boot.today;
  applyTranslations();
  renderPresets();
  renderSettings();
  renderStatus();
  const [from, to] = PRESETS[state.preset](state.today);
  $("from").value = from;
  $("to").value = to;

  for (const id of ["from", "to"]) {
    $(id).addEventListener("change", () => {
      state.preset = null;
      renderPresets();
      load();
    });
  }
  $("show-hidden").addEventListener("change", (e) => {
    state.showHidden = e.target.checked;
    renderList();
  });
  $("scheme").addEventListener("change", async (e) => {
    try {
      await api("POST", "api/settings", { scheme: e.target.value });
      state.boot.scheme = e.target.value;
      load();
    } catch (err) {
      toast(t("failed"));
    }
  });
  $("btn-export").addEventListener("click", (e) => {
    if ($("btn-export").classList.contains("disabled")) e.preventDefault();
  });
  $("btn-fetch").addEventListener("click", async () => {
    const btn = $("btn-fetch");
    btn.classList.add("spinning");
    btn.disabled = true;
    toast(t("fetching"));
    try {
      const data = await api("POST", "api/fetch", {});
      applyBoot(data);
      toast(data.error === "device_unreachable" && !data.new ? t("unreachable") : t("newReadings", data.new));
      if (data.new) await load();
    } catch (e) {
      toast(t("failed"));
    } finally {
      btn.classList.remove("spinning");
      btn.disabled = false;
    }
  });

  // Pick up readings that arrive on their own (the app syncs every 30 s)
  setInterval(async () => {
    if (document.hidden) return;
    try {
      const data = await api("GET", "api/bootstrap");
      const changed = data.stats.total !== state.boot.stats.total || data.stats.last !== state.boot.stats.last;
      applyBoot(data);
      if (changed) await load();
    } catch (e) {
      /* transient */
    }
  }, 30000);

  await load();
}

boot().catch(() => {
  $("summary").textContent = "Kunde inte starta / could not start";
});
