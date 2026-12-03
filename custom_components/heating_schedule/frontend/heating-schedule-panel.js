/* Harmonogram ogrzewania - panel Home Assistant (bez builda, czysty custom element). */
const DOMAIN = "heating_schedule";
const DAYS = ["Pn", "Wt", "Śr", "Cz", "Pt", "So", "Nd"];
const SOURCES = {
  base: { name: "Harmonogram (edytowalny blok)", color: "#ef6c00" },
  presence: { name: "Magda w domu", color: "#8e24aa" },
  kids: { name: "Chłopcy w domu", color: "#2e7d32" },
  kids_night: { name: "Chłopcy: noc", color: "#546e7a" },
  preheat: { name: "Dogrzewanie przed zmianą Magdy", color: "#c62828" },
  manual: { name: "Ręczne", color: "#1565c0" },
  light: { name: "Światło zapalone", color: "#f9a825" },
};
const MODES = { heat: "Grzeje", idle: "Trzyma (głowica zamknięta)", self: "Głowica reguluje sama", off: "Wyłączone" };
const RULE_OF_SOURCE = { presence: "presence", kids: "kids", kids_night: "kids", preheat: "preheat" };
// pola reguł edytowane z okienka po kliknięciu bloku w paski: [etykieta, klucz, typ]
const RULE_FIELDS = {
  presence: { base: "rules.presence", days: "days", note: "Dotyczy wszystkich dni, w których Magda nie jest w pracy ani w drodze.",
    fields: [["Okno od", "start", "time"], ["Okno do", "end", "time"], ["Grzej poniżej °C", "t_min", "num"], ["Grzej do °C", "t_max", "num"]] },
  kids: { base: "rules.kids", note: "Dotyczy każdego dnia, poza godzinami lekcji z Vultrona.",
    fields: [["Komfort od", "comfort_start", "time"], ["Komfort do", "comfort_end", "time"], ["Grzej poniżej °C", "t_min", "num"], ["Grzej do °C", "t_max", "num"]] },
  kids_night: { base: "rules.kids", note: "Noc to czas poza oknem komfortu chłopców (godziny okna zmienisz, klikając zielony blok).",
    fields: [["Grzej poniżej °C", "night_min", "num"], ["Grzej do °C", "night_max", "num"]] },
  preheat: { base: "rules.preheat", note: "Dotyczy wszystkich stref zaznaczonych w tej regule, w dni ze zmianą dzienną lub krótką.",
    fields: [["Od", "start", "time"], ["Do", "end", "time"], ["Grzej poniżej °C", "t_min", "num"], ["Grzej do °C", "t_max", "num"]] },
};

const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const clone = (o) => JSON.parse(JSON.stringify(o));
const toMin = (hhmm) => { const [h, m] = hhmm.split(":").map(Number); return h * 60 + m; };
const getPath = (obj, path) => path.split(".").reduce((o, k) => (o == null ? o : o[k]), obj);
const setPath = (obj, path, value) => {
  const keys = path.split(".");
  const last = keys.pop();
  keys.reduce((o, k) => o[k], obj)[last] = value;
};
const fmtT = (v) => (v == null ? "–" : Number(v).toFixed(1).replace(/\.0$/, ""));
const isoDay = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

const STYLE = `
:host{display:block;color:var(--primary-text-color);background:var(--primary-background-color);min-height:100vh;font-family:var(--paper-font-body1_-_font-family,Roboto,sans-serif)}
header{display:flex;align-items:center;gap:12px;padding:8px 16px;background:var(--app-header-background-color,var(--primary-color));color:var(--app-header-text-color,#fff);position:sticky;top:0;z-index:5}
header h1{font-size:20px;font-weight:400;margin:0;flex:1}
.badge{padding:4px 10px;border-radius:12px;font-size:12px;font-weight:600;cursor:pointer;border:0}
.badge.dry{background:#f9a825;color:#000}.badge.live{background:#2e7d32;color:#fff}
nav{display:flex;gap:4px;padding:8px 16px 0}
nav button{background:none;border:0;border-bottom:3px solid transparent;color:inherit;padding:8px 14px;font-size:14px;cursor:pointer}
nav button.on{border-color:var(--primary-color);font-weight:600}
main{padding:16px;max-width:1500px;margin:0 auto}
.card{background:var(--card-background-color,#fff);border-radius:12px;padding:14px 16px;margin-bottom:16px;box-shadow:var(--ha-card-box-shadow,0 1px 3px rgba(0,0,0,.2))}
.card h2{margin:0 0 10px;font-size:16px;font-weight:600;display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.zones{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:12px;margin-bottom:16px}
.zone{margin:0}.zone .temp{font-size:30px;font-weight:300}.zone .temp small{font-size:13px;opacity:.7}
.zone .row{font-size:13px;margin-top:4px;opacity:.9}.zone .btns{margin-top:10px;display:flex;gap:6px;flex-wrap:wrap}
.pill{display:inline-block;padding:2px 8px;border-radius:10px;font-size:12px;color:#fff}
.pill.heat{background:#d84315}.pill.idle{background:#00838f}.pill.self{background:#6d4c41}.pill.off{background:#757575}
.warn{color:var(--error-color,#c62828);font-size:12px;margin-top:4px}
button.b{background:var(--primary-color);color:var(--text-primary-color,#fff);border:0;border-radius:6px;padding:6px 12px;font-size:13px;cursor:pointer}
button.b.sec{background:transparent;color:var(--primary-color);border:1px solid var(--primary-color)}
button.b.danger{background:var(--error-color,#c62828)}
button.b:disabled{opacity:.5;cursor:default}
.scroll{overflow-x:auto}.grid{min-width:760px}
.axis,.dayrow{display:grid;grid-template-columns:86px 1fr;align-items:center}
.axis .hours{position:relative;height:16px;font-size:10px;opacity:.7}
.axis .hours span{position:absolute;transform:translateX(-50%)}.axis .hours span:last-child{transform:translateX(-100%)}
.dayrow{margin-bottom:3px}.dayrow .lbl{font-size:12px}.dayrow.today .lbl{font-weight:700;color:var(--primary-color)}
.track{position:relative;height:30px;border-radius:4px;cursor:copy;background:
 repeating-linear-gradient(90deg,var(--divider-color,#ddd) 0 1px,transparent 1px calc(100%/24)),var(--secondary-background-color,#f3f3f3)}
.seg{position:absolute;top:2px;bottom:2px;border-radius:4px;color:#fff;font-size:11px;line-height:26px;text-align:center;overflow:hidden;white-space:nowrap;cursor:pointer;box-sizing:border-box}
.seg.dyn{background-image:repeating-linear-gradient(45deg,rgba(255,255,255,.22) 0 5px,transparent 5px 10px)}
.now{position:absolute;top:-2px;bottom:-2px;width:2px;background:var(--error-color,red);z-index:2;pointer-events:none}
.legend{display:flex;gap:14px;flex-wrap:wrap;font-size:12px;margin-bottom:12px}
.legend i{display:inline-block;width:12px;height:12px;border-radius:3px;margin-right:5px;vertical-align:-1px}
.form{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px 16px}
.form label,.fld{display:flex;flex-direction:column;font-size:12px;gap:4px}
.form .wide{grid-column:1/-1}
input,select{font:inherit;padding:6px 8px;border-radius:6px;border:1px solid var(--divider-color,#bbb);background:var(--card-background-color,#fff);color:inherit;min-width:0}
input[type=checkbox]{width:auto}
.chk{flex-direction:row!important;align-items:center;gap:8px!important;font-size:13px!important}
.chips{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.chip{background:var(--secondary-background-color,#eee);border-radius:14px;padding:3px 4px 3px 10px;font-size:12px;display:inline-flex;align-items:center;gap:4px}
.chip button{border:0;background:none;color:inherit;cursor:pointer;font-size:14px;line-height:1}
.chip.bad{outline:1px solid var(--error-color,#c62828)}
.days{display:flex;gap:6px;flex-wrap:wrap}.days label{flex-direction:row;align-items:center;gap:3px;font-size:13px}
.toolbar{position:sticky;top:56px;z-index:4;background:var(--card-background-color,#fff);border:1px solid var(--divider-color,#ccc);border-radius:10px;padding:8px 12px;margin-bottom:16px;display:flex;gap:10px;align-items:center;justify-content:flex-end;flex-wrap:wrap}
.toolbar.bottom{position:static}
.savestate{flex:1;font-size:13px}.savestate.dirty{color:#ef6c00;font-weight:600}.savestate.err{color:var(--error-color,#c62828)}
.err{color:var(--error-color,#c62828);font-size:13px;flex:1}
.modal{position:fixed;inset:0;background:rgba(0,0,0,.5);display:flex;align-items:center;justify-content:center;z-index:10;padding:16px}
.modal .card{max-width:440px;width:100%;margin:0}
.modal .actions{display:flex;gap:8px;justify-content:flex-end;margin-top:14px;flex-wrap:wrap}
.hint{font-size:12px;opacity:.75;margin:4px 0 0}
`;

class HeatingSchedulePanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._tab = "calendar";
    this._data = null;      // odpowiedź serwera
    this._draft = null;     // edytowana kopia konfiguracji
    this._dirty = false;
    this._dialog = null;    // {zone, index|null, block} albo {info}
    this._error = "";
    this._busy = false;
    this.shadowRoot.addEventListener("click", (e) => this._onClick(e));
    this.shadowRoot.addEventListener("change", (e) => this._onChange(e));
    // tekst i liczby zapisujemy do szkicu już w trakcie pisania, nie dopiero po wyjściu z pola
    this.shadowRoot.addEventListener("input", (e) => { if (e.target.dataset && e.target.dataset.path && e.target.type !== "checkbox") this._onChange(e); });
    this._savedAt = "";
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) this._load();
    const menu = this.shadowRoot.querySelector("ha-menu-button");
    if (menu) menu.hass = hass;
  }
  set narrow(v) { this._narrow = v; const m = this.shadowRoot.querySelector("ha-menu-button"); if (m) m.narrow = v; }
  set panel(v) { this._panel = v; }

  connectedCallback() {
    this._timer = setInterval(() => this._load(true), 30000);
    if (this._hass) this._load(true);
  }
  disconnectedCallback() { clearInterval(this._timer); }

  // ------------------------------------------------------------ dane
  async _load(background = false) {
    if (!this._hass || this._busy) return;
    try {
      const res = await this._hass.callWS({ type: `${DOMAIN}/get` });
      this._apply(res, background);
    } catch (err) {
      if (!background) { this._error = err.message || String(err); this._render(); }
    }
  }

  _apply(res, background = false) {
    this._data = { ...(this._data || {}), ...res };
    if (!this._dirty && res.config) this._draft = clone(res.config);
    // odświeżanie w tle nie może zamazać formularza ani otwartego okna
    if (background && (this._dialog || this._tab !== "calendar")) return;
    this._render();
  }

  async _save() {
    this._busy = true; this._error = ""; this._render();
    try {
      const res = await this._hass.callWS({ type: `${DOMAIN}/set_config`, config: this._draft });
      this._dirty = false; this._dialog = null; this._busy = false;
      this._savedAt = new Date().toLocaleTimeString("pl-PL", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
      this._apply(res);
    } catch (err) {
      this._busy = false;
      this._error = err.message || String(err);
      this._render();
    }
  }

  async _override(zone, kind) {
    try {
      const res = await this._hass.callWS({ type: `${DOMAIN}/override`, zone, kind });
      this._apply(res);
    } catch (err) { this._error = err.message || String(err); this._render(); }
  }

  // ------------------------------------------------------------ zdarzenia
  _onClick(e) {
    const t = e.target.closest("[data-act]");
    if (!t) return;
    const act = t.dataset.act;
    const d = this._draft;
    if (act === "tab") { this._tab = t.dataset.tab; this._render(); }
    else if (act === "toggle-dry") {
      const next = !d.dry_run;
      const msg = next ? "Włączyć tryb testowy? Integracja przestanie sterować głowicami."
        : "Wyłączyć tryb testowy? Integracja zacznie realnie sterować głowicami i klimatyzatorami.";
      if (confirm(msg)) { d.dry_run = next; this._save(); }
    }
    else if (act === "override") this._override(t.dataset.zone, t.dataset.kind);
    else if (act === "seg") {
      e.stopPropagation();
      const zone = t.dataset.zone;
      if (t.dataset.block) {
        const index = d.zones[zone].blocks.findIndex((b) => b.id === t.dataset.block);
        if (index >= 0) this._dialog = { zone, index, block: clone(d.zones[zone].blocks[index]) };
      } else if (RULE_FIELDS[t.dataset.source]) {
        this._dialog = { rule: t.dataset.source, title: t.title };
      } else {
        this._dialog = { info: t.dataset.source, title: t.title };
      }
      this._render();
    }
    else if (act === "track" || act === "add") {
      const zone = t.dataset.zone;
      let start = 8 * 60;
      let day = Number(t.dataset.weekday ?? new Date().getDay() + 6) % 7;
      if (act === "track") {
        const rect = t.getBoundingClientRect();
        start = Math.floor(((e.clientX - rect.left) / rect.width) * 24) * 60;
      }
      const end = Math.min(start + 120, 1440);
      const fmt = (m) => `${String(Math.floor(m / 60) % 24).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
      this._dialog = { zone, index: null, isNew: true, block: { id: "", days: [day], start: fmt(start), end: fmt(end), t_min: 21.7, t_max: 22.2, presence: [] } };
      this._render();
    }
    else if (act === "bulk") { this._dialog = { bulk: t.dataset.zone }; this._render(); }
    else if (act === "dlg-cancel") {
      if (this._dialog.rule) this._draft = this._dirty ? this._draft : clone(this._data.config);
      if (this._dialog.isNew && this._dialog.index != null) d.zones[this._dialog.zone].blocks.splice(this._dialog.index, 1);
      this._dialog = null; this._error = ""; this._render();
    }
    else if (act === "dlg-save") this._dialogSave();
    else if (act === "dlg-delete") {
      const { zone, index } = this._dialog;
      d.zones[zone].blocks.splice(index, 1);
      this._save();
    }
    else if (act === "goto-rules") { this._dialog = null; this._tab = "rules"; this._render(); }
    else if (act === "remove") {
      getPath(d, t.dataset.path).splice(Number(t.dataset.idx), 1);
      this._dirty = true; this._render();
    }
    else if (act === "kid-add") { d.rules.kids.kids.push({ name: "Dziecko", sensors: [] }); this._dirty = true; this._render(); }
    else if (act === "save") this._save();
    else if (act === "discard") { this._draft = clone(this._data.config); this._dirty = false; this._error = ""; this._render(); }
  }

  _dialogSave() {
    const root = this.shadowRoot.querySelector(".modal");
    if (this._dialog.rule) {
      const spec = RULE_FIELDS[this._dialog.rule];
      for (const [, key, type] of spec.fields) {
        const raw = root.querySelector(`[data-rule-field="${key}"]`).value;
        if (!raw) { this._error = "Uzupełnij wszystkie pola."; this._render(); return; }
        setPath(this._draft, `${spec.base}.${key}`, type === "num" ? Number(raw.replace(",", ".")) : raw);
      }
      if (spec.days) setPath(this._draft, `${spec.base}.${spec.days}`,
        [...root.querySelectorAll("[data-rule-day]")].filter((c) => c.checked).map((c) => Number(c.dataset.ruleDay)));
      this._save();
      return;
    }
    if (this._dialog.bulk) {
      const lo = Number(root.querySelector("[data-dlg=t_min]").value.replace(",", "."));
      const hi = Number(root.querySelector("[data-dlg=t_max]").value.replace(",", "."));
      for (const blk of this._draft.zones[this._dialog.bulk].blocks) { blk.t_min = lo; blk.t_max = hi; }
      this._save();
      return;
    }
    const b = this._dialog.block;
    b.presence = [...root.querySelectorAll("[data-dlg-presence]")].filter((c) => c.checked).map((c) => c.dataset.dlgPresence);
    b.days = [...root.querySelectorAll("[data-dlg-day]")].filter((c) => c.checked).map((c) => Number(c.dataset.dlgDay));
    b.start = root.querySelector("[data-dlg=start]").value;
    b.end = root.querySelector("[data-dlg=end]").value;
    b.t_min = Number(root.querySelector("[data-dlg=t_min]").value.replace(",", "."));
    b.t_max = Number(root.querySelector("[data-dlg=t_max]").value.replace(",", "."));
    if (!b.start || !b.end) { this._error = "Podaj godziny początku i końca."; this._render(); return; }
    const blocks = this._draft.zones[this._dialog.zone].blocks;
    if (this._dialog.index == null) { blocks.push(b); this._dialog.index = blocks.length - 1; } else blocks[this._dialog.index] = b;
    this._save();
  }

  _onChange(e) {
    const t = e.target;
    const d = this._draft;
    if (t.dataset.dlg || t.dataset.dlgDay !== undefined || t.dataset.dlgPresence !== undefined || t.dataset.ruleField || t.dataset.ruleDay !== undefined) return;   // pola okna czytamy przy zapisie
    if (t.dataset.add) {
      if (t.value) { getPath(d, t.dataset.add).push(t.value); this._dirty = true; this._render(); }
      return;
    }
    if (t.dataset.daysPath) {
      const list = new Set(getPath(d, t.dataset.daysPath));
      const day = Number(t.dataset.day);
      if (t.checked) list.add(day); else list.delete(day);
      setPath(d, t.dataset.daysPath, [...list].sort());
      this._dirty = true; this._renderSaveBar(); return;
    }
    if (t.dataset.setPath) {
      const list = new Set(getPath(d, t.dataset.setPath));
      if (t.checked) list.add(t.dataset.value); else list.delete(t.dataset.value);
      setPath(d, t.dataset.setPath, [...list]);
      this._dirty = true; this._renderSaveBar(); return;
    }
    if (!t.dataset.path) return;
    let value;
    switch (t.dataset.type) {
      case "bool": value = t.checked; break;
      case "num": if (String(t.value).trim() === "") return; value = Number(String(t.value).replace(",", ".")); if (Number.isNaN(value)) return; break;
      case "csv": value = t.value.split(",").map((s) => s.trim()).filter(Boolean); break;
      case "ent": value = t.value || null; break;
      default: value = t.value;
    }
    setPath(d, t.dataset.path, value);
    this._dirty = true;
    this._renderSaveBar();
  }

  // ------------------------------------------------------------ render
  _render() {
    if (!this._data || !this._draft) {
      this.shadowRoot.innerHTML = `<style>${STYLE}</style><main><div class="card">${this._error ? `<span class="err">${esc(this._error)}</span>` : "Ładowanie…"}</div></main>`;
      return;
    }
    const st = this._data.status;
    const dry = this._data.config.dry_run;
    const tabs = [["calendar", "Kalendarz"], ["devices", "Urządzenia"], ["rules", "Reguły"]];
    const bar = (cls) => `<div class="toolbar ${cls}"><span class="savestate"></span>
      <button class="b sec" data-act="discard">Odrzuć zmiany</button>
      <button class="b" data-act="save" ${this._busy ? "disabled" : ""}>Zapisz</button></div>`;
    const body = this._tab === "calendar" ? this._calendar()
      : bar("") + (this._tab === "devices" ? this._devices() : this._rules()) + bar("bottom");
    this.shadowRoot.innerHTML = `<style>${STYLE}</style>
      <header><ha-menu-button></ha-menu-button><h1>Ogrzewanie</h1>
        <button class="badge ${dry ? "dry" : "live"}" data-act="toggle-dry" title="Kliknij, aby przełączyć">${dry ? "TRYB TESTOWY: nie steruje" : "STERUJE GŁOWICAMI"}</button>
      </header>
      <nav>${tabs.map(([id, name]) => `<button data-act="tab" data-tab="${id}" class="${this._tab === id ? "on" : ""}">${name}</button>`).join("")}</nav>
      <main>${st.calendar_ok === false ? `<div class="card warn">Kalendarz zmian niedostępny, używam ostatnich znanych wpisów.</div>` : ""}${body}</main>
      <div id="savebar"></div>${this._dialog ? this._dialogHtml() : ""}`;
    const menu = this.shadowRoot.querySelector("ha-menu-button");
    if (menu) { menu.hass = this._hass; menu.narrow = this._narrow; }
    this._renderSaveBar();
  }

  _renderSaveBar() {
    const error = this._dialog ? "" : this._error;
    for (const el of this.shadowRoot.querySelectorAll(".savestate")) {
      el.className = "savestate" + (error ? " err" : this._dirty ? " dirty" : "");
      el.textContent = error ? `Nie zapisano: ${error}`
        : this._busy ? "Zapisuję…"
        : this._dirty ? "Masz niezapisane zmiany. Zaczną działać po kliknięciu Zapisz."
        : this._savedAt ? `Zapisano o ${this._savedAt}. Konfiguracja działa.` : "Brak zmian.";
    }
  }

  _calendar() {
    const { status, timeline, config } = this._data;
    const zones = Object.entries(config.zones);
    const cards = zones.map(([id, z]) => {
      const s = status.zones[id] || {};
      const tg = s.target;
      const trvBad = Object.entries(s.trvs || {}).filter(([, v]) => !v.ok && !v.dry).map(([k]) => k);
      const METHOD_NAMES = { trv: "głowice", ac: "klimatyzator", both: "głowice + klimatyzator", boost: "głowice, klimatyzator na rozruch" };
      const foreign = Object.values(s.trvs || {}).some((v) => v.foreign);
      return `<div class="card zone"><h2>${esc(z.name)} <span class="pill ${s.mode || "off"}">${MODES[s.mode] || "–"}</span></h2>
        <div class="temp">${s.temp == null ? "–" : fmtT(s.temp) + "°C"} <small>${tg ? `cel ${fmtT(tg.t_min)}–${fmtT(tg.t_max)}°C` : "bez celu"}</small></div>
        <div class="row">${esc(s.reason || "")}</div>
        <div class="row" style="opacity:.7">Grzeje: ${esc(METHOD_NAMES[z.method] || z.method)}${foreign ? " · klimatyzator w innym trybie (chłodzenie/osuszanie), nie ruszam go" : ""}</div>
        ${s.ac ? `<div class="row">❄ Szybkie dogrzewanie klimatyzatorem od ${esc(s.ac.since.slice(11))}${s.ac.dry ? " (symulacja)" : ""}${s.ac.quiet ? " · tryb cichy, wyświetlacz zgaszony" : ""}</div>` : ""}
        ${s.enabled && s.temp == null ? `<div class="warn">Brak odczytu termometru${tg ? ": głowica reguluje sama" : ""}.</div>` : ""}
        ${trvBad.length ? `<div class="warn">Czeka na potwierdzenie: ${esc(trvBad.join(", "))}</div>` : ""}
        <div class="btns">
          <button class="b sec" data-act="override" data-zone="${id}" data-kind="heat">Grzej teraz</button>
          <button class="b sec" data-act="override" data-zone="${id}" data-kind="off">Wyłącz teraz</button>
          ${s.manual ? `<button class="b" data-act="override" data-zone="${id}" data-kind="clear">Wróć do harmonogramu</button>` : ""}
        </div></div>`;
    }).join("");

    const first = new Date(timeline.start + "T00:00:00");
    const now = new Date();
    const hours = Array.from({ length: 13 }, (_, i) => `<span style="left:${(i * 2 / 24) * 100}%">${i * 2}</span>`).join("");
    const grids = zones.map(([id, z]) => {
      const segs = (timeline.zones[id] || []).map((s) => ({ ...s, a: new Date(s.start), b: new Date(s.end) }));
      const rows = Array.from({ length: timeline.days }, (_, i) => {
        const day = new Date(first); day.setDate(first.getDate() + i);
        const next = new Date(day); next.setDate(day.getDate() + 1);
        const weekday = (day.getDay() + 6) % 7;
        const today = isoDay(day) === isoDay(now);
        const blocks = segs.filter((s) => s.a < next && s.b > day).map((s) => {
          const a = Math.max(0, (s.a - day) / 60000), b = Math.min(1440, (s.b - day) / 60000);
          const src = SOURCES[s.source] || SOURCES.base;
          const range = `${fmtT(s.t_min)}–${fmtT(s.t_max)}°`;
          const need = (s.presence || []).length ? " (tylko gdy ktoś jest w domu)" : "";
          const title = `${s.label}: ${s.start.slice(11)}–${s.end.slice(11)}, ${range}C${need}`;
          return `<div class="seg ${s.block_id ? "" : "dyn"}" data-act="seg" data-zone="${id}" data-source="${s.source}" ${s.block_id ? `data-block="${esc(s.block_id)}"` : ""}
            title="${esc(title)}" style="left:${(a / 1440) * 100}%;width:${((b - a) / 1440) * 100}%;background-color:${src.color}">${(b - a) >= 90 ? (need ? "⌂ " : "") + range : ""}</div>`;
        }).join("");
        const nowLine = today ? `<div class="now" style="left:${((now.getHours() * 60 + now.getMinutes()) / 1440) * 100}%"></div>` : "";
        return `<div class="dayrow ${today ? "today" : ""}"><div class="lbl">${DAYS[weekday]} ${String(day.getDate()).padStart(2, "0")}.${String(day.getMonth() + 1).padStart(2, "0")}</div>
          <div class="track" data-act="track" data-zone="${id}" data-weekday="${weekday}" title="Kliknij puste miejsce, aby dodać blok">${blocks}${nowLine}</div></div>`;
      }).join("");
      return `<div class="card"><h2>${esc(z.name)} <button class="b sec" data-act="add" data-zone="${id}">+ blok</button>
        ${z.blocks.length ? `<button class="b sec" data-act="bulk" data-zone="${id}">Zakres dla wszystkich bloków</button>` : ""}</h2>
        <div class="scroll"><div class="grid"><div class="axis"><div></div><div class="hours">${hours}</div></div>${rows}</div></div></div>`;
    }).join("");
    const legend = Object.entries(SOURCES).filter(([k]) => !["manual", "light"].includes(k))
      .map(([, v]) => `<span><i style="background:${v.color}"></i>${v.name}</span>`).join("");
    return `<div class="zones">${cards}</div><div class="legend">${legend}<span>Bloki w paski wynikają z reguł (kalendarz Magdy, Vultron). Pełne klikasz i edytujesz.</span></div>${grids}`;
  }

  // ---- pola formularzy
  _in(label, path, type = "text", extra = "") {
    const v = getPath(this._draft, path);
    if (type === "bool") return `<label class="chk"><input type="checkbox" data-path="${path}" data-type="bool" ${v ? "checked" : ""}>${label}</label>`;
    const html = type === "time" ? `type="time" value="${esc(v === "24:00" ? "00:00" : v)}"`
      : type === "num" ? `type="number" step="0.1" value="${esc(v)}"`
      : type === "csv" ? `type="text" value="${esc((v || []).join(", "))}"`
      : `type="text" value="${esc(v)}"`;
    return `<label>${label}<input ${html} data-path="${path}" data-type="${type}" ${extra}></label>`;
  }

  _entities(filter) {
    return Object.values(this._hass.states).filter(filter).map((s) => s.entity_id).sort();
  }

  _opt(id, selected) {
    const s = this._hass.states[id];
    const name = s ? s.attributes.friendly_name || id : `${id} (brak encji)`;
    return `<option value="${esc(id)}" ${selected ? "selected" : ""}>${esc(name)} [${esc(id)}]</option>`;
  }

  _one(label, path, filter) {
    const v = getPath(this._draft, path);
    const ids = this._entities(filter);
    if (v && !ids.includes(v)) ids.unshift(v);
    return `<label>${label}<select data-path="${path}" data-type="ent"><option value="">(brak)</option>${ids.map((id) => this._opt(id, id === v)).join("")}</select></label>`;
  }

  _many(label, path, filter, hint = "") {
    const list = getPath(this._draft, path) || [];
    const chips = list.map((id, idx) => {
      const s = this._hass.states[id];
      const bad = !s || ["unavailable", "unknown"].includes(s.state);
      return `<span class="chip ${bad ? "bad" : ""}" title="${esc(id)}${bad ? " - niedostępna" : ""}">${idx + 1}. ${esc(s ? s.attributes.friendly_name || id : id)}
        <button data-act="remove" data-path="${path}" data-idx="${idx}" title="Usuń">×</button></span>`;
    }).join("");
    const rest = this._entities(filter).filter((id) => !list.includes(id));
    return `<div class="fld wide">${label}<div class="chips">${chips}
      <select data-add="${path}"><option value="">+ dodaj…</option>${rest.map((id) => this._opt(id, false)).join("")}</select></div>
      ${hint ? `<p class="hint">${hint}</p>` : ""}</div>`;
  }

  _daysField(label, path) {
    const list = getPath(this._draft, path) || [];
    return `<div class="fld wide">${label}<div class="days">${DAYS.map((n, i) =>
      `<label><input type="checkbox" data-days-path="${path}" data-day="${i}" ${list.includes(i) ? "checked" : ""}>${n}</label>`).join("")}</div></div>`;
  }

  _zoneSelect(label, path) {
    const v = getPath(this._draft, path);
    return `<label>${label}<select data-path="${path}">${Object.entries(this._draft.zones).map(([id, z]) =>
      `<option value="${id}" ${id === v ? "selected" : ""}>${esc(z.name)}</option>`).join("")}</select></label>`;
  }

  _devices() {
    const isDom = (...d) => (s) => d.includes(s.entity_id.split(".")[0]);
    const isTemp = (s) => s.entity_id.startsWith("sensor.") && s.attributes.device_class === "temperature";
    return Object.keys(this._draft.zones).map((id) => {
      const p = `zones.${id}`;
      return `<div class="card"><h2>${esc(this._draft.zones[id].name)}</h2><div class="form">
        ${this._in("Nazwa strefy", `${p}.name`)}
        ${this._in("Automatyka strefy włączona", `${p}.enabled`, "bool")}
        ${this._many("Głowice (wszystkie dostają tę samą komendę)", `${p}.trvs`, isDom("climate"))}
        ${this._many("Termometry sterujące", `${p}.sensors`, isTemp, "Używany jest pierwszy działający z listy; kolejne to zapas.")}
        ${this._one("Klimatyzator do szybkiego dogrzewania", `${p}.ac`, isDom("climate"))}
        <label>Sposób grzania<select data-path="${p}.method">${[
          ["trv", "Głowice (grzejniki)"], ["ac", "Klimatyzator"], ["both", "Głowice + klimatyzator razem"],
          ["boost", "Głowice + klimatyzator tylko na rozruch"]].map(([v, n]) =>
          `<option value="${v}" ${this._draft.zones[id].method === v ? "selected" : ""}>${n}</option>`).join("")}</select></label>
        <p class="hint wide">Klimatyzator: grzeje tylko on, głowice zamknięte. Razem: oba źródła pracują przez cały czas grzania. Na rozruch: klimatyzator pomaga tylko na starcie bloku, gdy brakuje co najmniej 2°C (jak dotąd). Opcje z klimatyzatorem wymagają jego przypisania poniżej.</p>
        ${this._one("Wyświetlacz klimatyzatora (gaszony w trybie cichym)", `${p}.ac_display`, isDom("switch", "light"))}
        ${this._in("Bieg wentylatora w trybie cichym", `${p}.ac_quiet_fan`)}
        ${this._many("Światła przedłużające grzanie po końcu bloku", `${p}.light_entities`, isDom("switch", "light"))}
        ${this._in("Światło przedłuża najdalej do", `${p}.light_until`, "time")}
        ${this._in("Ręczne grzanie: od °C", `${p}.manual_min`, "num")}
        ${this._in("Ręczne grzanie: do °C", `${p}.manual_max`, "num")}
      </div></div>`;
    }).join("");
  }

  _rules() {
    const d = this._draft;
    const hasPlan = (s) => s.entity_id.startsWith("sensor.") && Array.isArray(s.attributes.lekcje);
    const zoneChecks = Object.entries(d.zones).map(([id, z]) =>
      `<label><input type="checkbox" data-set-path="rules.preheat.zones" data-value="${id}" ${d.rules.preheat.zones.includes(id) ? "checked" : ""}>${esc(z.name)}</label>`).join("");
    const kids = d.rules.kids.kids.map((k, i) => `<div class="form wide" style="grid-column:1/-1">
        ${this._in("Imię", `rules.kids.kids.${i}.name`)}
        <div class="fld" style="justify-content:flex-end"><button class="b sec" data-act="remove" data-path="rules.kids.kids" data-idx="${i}">Usuń dziecko</button></div>
        ${this._many("Sensory planu lekcji (Vultron)", `rules.kids.kids.${i}.sensors`, hasPlan)}</div>`).join("");
    return `
    <div class="card"><h2>Zmiany Magdy (kalendarz)</h2><div class="form">
      ${this._one("Kalendarz", "rules.shifts.calendar", (s) => s.entity_id.startsWith("calendar."))}
      ${this._in("Dojazd w jedną stronę (min)", "rules.shifts.commute_min", "num")}
      ${this._in("Wpis krótszy niż (h) = cała zmiana", "rules.shifts.short_entry_hours", "num")}
      ${this._in("Słowa: zmiana dzienna", "rules.shifts.keywords_day", "csv")}
      ${this._in("Słowa: zmiana krótka", "rules.shifts.keywords_short", "csv")}
      ${this._in("Słowa: zmiana nocna", "rules.shifts.keywords_night", "csv")}
      ${this._in("Dzień: od", "rules.shifts.day_start", "time")}${this._in("Dzień: do", "rules.shifts.day_end", "time")}
      ${this._in("Krótki: od", "rules.shifts.short_start", "time")}${this._in("Krótki: do", "rules.shifts.short_end", "time")}
      ${this._in("Noc: od", "rules.shifts.night_start", "time")}${this._in("Noc: do", "rules.shifts.night_end", "time")}
      <p class="hint wide">Godziny domyślne dotyczą wpisów całodniowych i krótszych niż próg powyżej. Dłuższy wpis z godzinami jest brany dosłownie.</p>
    </div></div>
    <div class="card"><h2>Dogrzewanie przed zmianą dzienną / krótką</h2><div class="form">
      ${this._in("Włączone", "rules.preheat.enabled", "bool")}
      <div class="fld wide">Strefy<div class="days">${zoneChecks}</div></div>
      ${this._in("Od", "rules.preheat.start", "time")}${this._in("Do", "rules.preheat.end", "time")}
      ${this._in("Grzej poniżej °C", "rules.preheat.t_min", "num")}${this._in("Grzej do °C", "rules.preheat.t_max", "num")}
    </div></div>
    <div class="card"><h2>Magda w domu (salon w dni robocze)</h2><div class="form">
      ${this._in("Włączone", "rules.presence.enabled", "bool")}
      ${this._zoneSelect("Strefa", "rules.presence.zone")}
      ${this._daysField("Dni", "rules.presence.days")}
      ${this._in("Okno od", "rules.presence.start", "time")}${this._in("Okno do", "rules.presence.end", "time")}
      ${this._in("Grzej poniżej °C", "rules.presence.t_min", "num")}${this._in("Grzej do °C", "rules.presence.t_max", "num")}
      <p class="hint wide">Grzeje w oknie zawsze, gdy Magda nie jest w pracy ani w drodze. Twoje „po 16” to zwykły blok w kalendarzu.</p>
    </div></div>
    <div class="card"><h2>Chłopcy (plan lekcji Vultron)</h2><div class="form">
      ${this._in("Włączone", "rules.kids.enabled", "bool")}
      ${this._zoneSelect("Strefa", "rules.kids.zone")}
      ${this._in("Dojazd do/ze szkoły (min)", "rules.kids.commute_min", "num")}
      ${this._in("Dzień z wszystkimi lekcjami odwołanymi = poza domem (wyjście klasy)", "rules.kids.cancelled_day_away", "bool")}
      ${this._in("Komfort od", "rules.kids.comfort_start", "time")}${this._in("Komfort do", "rules.kids.comfort_end", "time")}
      ${this._in("Komfort: grzej poniżej °C", "rules.kids.t_min", "num")}${this._in("Komfort: grzej do °C", "rules.kids.t_max", "num")}
      ${this._in("Noc: grzej poniżej °C", "rules.kids.night_min", "num")}${this._in("Noc: grzej do °C", "rules.kids.night_max", "num")}
      ${kids}
      <div class="fld wide"><div><button class="b sec" data-act="kid-add">+ dziecko</button></div>
      <p class="hint">Pokój uznaję za pusty tylko wtedy, gdy wszyscy są w szkole. Brak danych planu = w domu.</p></div>
    </div></div>
    <div class="card"><h2>Sterowanie</h2><div class="form">
      ${this._in("Nastawa głowicy przy grzaniu (°C)", "control.boost_temp", "num")}
      ${this._in("Min. odstęp przełączeń (min)", "control.min_switch_min", "num")}
      ${this._in("Termometr nieważny po (min)", "control.sensor_stale_min", "num")}
      ${this._in("Ponowienia komendy", "control.verify_retries", "num")}
      ${this._in("Ręczne sterowanie: maks. (h)", "control.manual_max_hours", "num")}
      ${this._in("Klimatyzator: start gdy brakuje (°C)", "control.ac_delta", "num")}
      ${this._in("Klimatyzator: nastawa (°C)", "control.ac_setpoint", "num")}
      ${this._in("Klimatyzator: limit pracy (min)", "control.ac_max_min", "num")}
      ${this._in("Nieobecność liczona po (min) bez telefonu", "control.away_delay_min", "num")}
      ${this._in("Tryb cichy klimatyzatorów w nocy", "control.quiet_enabled", "bool")}
      ${this._in("Tryb cichy od", "control.quiet_start", "time")}
      ${this._in("Tryb cichy do", "control.quiet_end", "time")}
    </div></div>`;
  }

  _dialogHtml() {
    const dlg = this._dialog;
    if (dlg.rule) {
      const spec = RULE_FIELDS[dlg.rule];
      const src = SOURCES[dlg.rule] || {};
      const inputs = spec.fields.map(([label, key, type]) => {
        const v = getPath(this._draft, `${spec.base}.${key}`);
        return `<label>${label}<input ${type === "time" ? `type="time" value="${esc(v === "24:00" ? "00:00" : v)}"` : `type="number" step="0.1" value="${esc(v)}"`} data-rule-field="${key}"></label>`;
      }).join("");
      const dayList = spec.days ? getPath(this._draft, `${spec.base}.${spec.days}`) : null;
      const days = dayList ? `<div class="fld wide">Dni<div class="days">${DAYS.map((n, i) =>
        `<label><input type="checkbox" data-rule-day="${i}" ${dayList.includes(i) ? "checked" : ""}>${n}</label>`).join("")}</div></div>` : "";
      return `<div class="modal"><div class="card"><h2>Reguła: ${esc(src.name || dlg.rule)}</h2>
        <p class="hint">${esc(dlg.title)}</p>
        <div class="form">${days}${inputs}</div>
        <p class="hint">${esc(spec.note)} Zmiana obowiązuje dla całej reguły, nie tylko dla klikniętego dnia.</p>
        ${this._error ? `<p class="err">${esc(this._error)}</p>` : ""}
        <div class="actions"><button class="b sec" data-act="goto-rules">Wszystkie ustawienia reguły</button>
        <button class="b sec" data-act="dlg-cancel">Anuluj</button>
        <button class="b" data-act="dlg-save" ${this._busy ? "disabled" : ""}>Zapisz</button></div></div></div>`;
    }
    if (dlg.info) {
      const src = SOURCES[dlg.info] || {};
      return `<div class="modal"><div class="card"><h2>${esc(src.name || dlg.info)}</h2>
        <p>${esc(dlg.title)}</p><p class="hint">Ten blok wynika z reguły, nie z ręcznego harmonogramu. Godziny i temperatury zmienisz w zakładce Reguły.</p>
        <div class="actions"><button class="b sec" data-act="dlg-cancel">Zamknij</button>
        ${RULE_OF_SOURCE[dlg.info] ? `<button class="b" data-act="goto-rules">Otwórz reguły</button>` : ""}</div></div></div>`;
    }
    if (dlg.bulk) {
      const z = this._draft.zones[dlg.bulk];
      const f = z.blocks[0] || { t_min: 21, t_max: 22 };
      return `<div class="modal"><div class="card"><h2>Zakres dla wszystkich bloków: ${esc(z.name)}</h2>
        <div class="form">
          <label>Grzej poniżej °C<input type="number" step="0.1" data-dlg="t_min" value="${esc(f.t_min)}"></label>
          <label>Grzej do °C<input type="number" step="0.1" data-dlg="t_max" value="${esc(f.t_max)}"></label>
        </div>
        <p class="hint">Ustawi ten sam zakres we wszystkich ${z.blocks.length} blokach harmonogramu tej strefy. Bloków z reguł (w paski) nie zmienia.</p>
        ${this._error ? `<p class="err">${esc(this._error)}</p>` : ""}
        <div class="actions"><button class="b sec" data-act="dlg-cancel">Anuluj</button>
        <button class="b" data-act="dlg-save" ${this._busy ? "disabled" : ""}>Zapisz</button></div></div></div>`;
    }
    const b = dlg.block;
    const zone = this._draft.zones[dlg.zone];
    const chosen = b.presence || [];
    const who = Object.values(this._hass.states)
      .filter((s) => /^(person|device_tracker)\./.test(s.entity_id) && (chosen.includes(s.entity_id) || s.state !== "unavailable"))
      .map((s) => s.entity_id).sort();
    for (const id of chosen) if (!who.includes(id)) who.unshift(id);
    const presence = who.map((id) => {
      const s = this._hass.states[id];
      return `<label class="chk"><input type="checkbox" data-dlg-presence="${esc(id)}" ${chosen.includes(id) ? "checked" : ""}>${esc(s ? s.attributes.friendly_name || id : id)} <small>(${esc(s ? s.state : "brak")})</small></label>`;
    }).join("");
    return `<div class="modal"><div class="card"><h2>${dlg.isNew ? "Nowy blok" : "Edycja bloku"}: ${esc(zone.name)}</h2>
      <div class="form">
        <div class="fld wide">Dni<div class="days">${DAYS.map((n, i) => `<label><input type="checkbox" data-dlg-day="${i}" ${b.days.includes(i) ? "checked" : ""}>${n}</label>`).join("")}</div></div>
        <label>Od<input type="time" data-dlg="start" value="${esc(b.start)}"></label>
        <label>Do<input type="time" data-dlg="end" value="${esc(b.end === "24:00" ? "00:00" : b.end)}"></label>
        <label>Grzej poniżej °C<input type="number" step="0.1" data-dlg="t_min" value="${esc(b.t_min)}"></label>
        <label>Grzej do °C<input type="number" step="0.1" data-dlg="t_max" value="${esc(b.t_max)}"></label>
      </div>
      <p class="hint">Koniec 00:00 oznacza północ. Koniec wcześniejszy niż początek = blok przechodzi przez północ.</p>
      <details ${chosen.length ? "open" : ""}><summary>Tylko gdy ktoś jest w domu ${chosen.length ? `(${chosen.length})` : "(wyłączone)"}</summary>
        <p class="hint">Zaznacz telefon lub osobę. Blok grzeje tylko, gdy któraś z zaznaczonych encji ma stan „home”. Nic nie zaznaczone = blok działa zawsze.</p>
        <div style="max-height:180px;overflow:auto;display:grid;gap:4px">${presence}</div></details>
      ${this._error ? `<p class="err">${esc(this._error)}</p>` : ""}
      <div class="actions">
        ${dlg.isNew ? "" : `<button class="b danger" data-act="dlg-delete">Usuń</button>`}
        <button class="b sec" data-act="dlg-cancel">Anuluj</button>
        <button class="b" data-act="dlg-save" ${this._busy ? "disabled" : ""}>Zapisz</button>
      </div></div></div>`;
  }
}

if (!customElements.get("heating-schedule-panel")) customElements.define("heating-schedule-panel", HeatingSchedulePanel);
