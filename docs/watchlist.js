"use strict";
/* Pagina Watchlist. Tutti i testi (note dell'utente, dati, notizie) entrano nel DOM solo come testo
   (textContent / value), mai come HTML. La logica sta in store.js, lean.js, monitor.js, csv.js. */
(function () {
  const REGIONS = ["asia", "europe", "us"];
  const SETTINGS_KEY = "screener.settings.v2";      // commissioni inserite nella pagina delle scansioni
  const diario = Diario.create({});
  const DT = { dateStyle: "short", timeStyle: "short" };
  const ui = { applying: false, open: new Set(), sections: new Set(), prices: {}, maxSedute: 10, drafts: diario.drafts(), stale: false, csv: null };
  const $ = (id) => document.getElementById(id);

  /* ---------- DOM ---------- */
  function h(tag, props, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") e.className = v;
      else if (k === "text") e.textContent = v;
      else if (k === "value") e.value = v;
      else if (k === "checked") e.checked = !!v;
      else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v === true ? "" : String(v));
    }
    for (const kid of kids.flat(Infinity)) {
      if (kid === null || kid === undefined || kid === false) continue;
      e.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
    }
    return e;
  }
  const svg = (tag, attrs, ...kids) => {
    const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, String(v));
    for (const kid of kids) e.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
    return e;
  };

  /* ---------- formati ---------- */
  const nf = new Intl.NumberFormat("it-IT", { minimumFractionDigits: 2, maximumFractionDigits: 2, useGrouping: "always" });
  const nf0 = new Intl.NumberFormat("it-IT", { maximumFractionDigits: 0 });
  const isNum = (x) => typeof x === "number" && isFinite(x);
  const fmt = (x) => (isNum(x) ? nf.format(x) : "n/d");
  const sign = (x) => (isNum(x) ? (x >= 0 ? "+" : "−") + nf.format(Math.abs(x)) : "n/d");
  const itDate = (d) => (/^\d{4}-\d{2}-\d{2}/.test(d || "") ? `${d.slice(8, 10)}/${d.slice(5, 7)}/${d.slice(0, 4)}` : "n/d");
  const nowIso = () => new Date().toISOString();
  const today = () => { const d = new Date(); return new Date(d - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 10); };
  const stateLabel = (s) => (Lean.STATI.find((x) => x[0] === s) || [s, s])[1];

  function feeFor(region) {
    try { return Money.normFee(JSON.parse(localStorage.getItem(SETTINGS_KEY) || "{}").fees[region]); }
    catch (_) { return Money.normFee(null); }
  }
  const items = (file) => diario.items(file);

  /* ---------- stato di sincronizzazione ---------- */
  function renderStatus() {
    const s = diario.syncState();
    const el = $("sync-state");
    el.textContent = s.testo;
    el.className = "sync " + s.cls;
    $("sync-now").hidden = !diario.connected();
    $("not-connected").hidden = diario.connected();
    $("c-token").placeholder = diario.connected() ? "token salvato su questo dispositivo" : "incolla qui il token";
    $("disconnect").hidden = !diario.connected();
  }

  const itDateTime = (iso) => (isFinite(Date.parse(iso)) ? new Date(iso).toLocaleString("it-IT", DT) : "n/d");
  const ext = (href, text) => h("a", { href, target: "_blank", rel: "noopener noreferrer", text });

  /* ---------- verifica del salvataggio ---------- */
  function renderSaveInfo() {
    const box = $("save-info"), doc = diario.auto(), on = diario.connected();
    box.hidden = !on && !doc;
    if (box.hidden) return;
    const { owner, repo } = diario.connection();
    const base = `https://github.com/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}`;
    const saved = diario.lastSaved();
    box.replaceChildren(
      h("p", {}, "Ultimo salvataggio: ", h("b", { text: saved ? itDateTime(saved) : "nessuno finora" }), " — ",
        ext(base + "/commits/main/watchlist.json", "vedi su GitHub")),
      h("p", {}, "Ultimo aggiornamento automatico: ", h("b", { text: doc ? itDateTime(doc.updated_utc) : "non ancora eseguito" }), " — ",
        ext(base + "/actions", "vedi le esecuzioni")));
  }

  /* ---------- esito automatico ---------- */
  const outcomeOf = (id) => Auto.outcomeFor(diario.auto(), id);
  const eurOf = (o) => (isNum(o.netto_eur) ? sign(o.netto_eur) + (o.commissioni_mancanti ? " € lordi" : " € netti") : null);
  function outcomeSummary(o) {
    if (!o) return "";
    const diag = (o.diagnosi || []).map((d) => (Auto.DIAGNOSI.find((x) => x[0] === d.codice) || [d.codice, d.codice])[1]);
    return [o.modo ? (o.modo === "reale" ? "reale" : "teorico") : null, Auto.STATUS[o.status] || o.status,
      isNum(o.r) ? sign(o.r) + " R" : null, eurOf(o), ...diag].filter(Boolean).join(" · ");
  }

  function outcomeBox(it, ed, rebuild) {
    const o = outcomeOf(it.id);
    const box = h("section", { class: "autobox", "aria-label": "Esito automatico" });
    if (!o) {
      box.append(h("h4", { text: "Esito automatico" }), h("p", { class: "hint" }, "Non ancora calcolato: lo scrive il programma automatico del tuo repository privato dopo le scansioni. ",
        h("a", { href: "guida.html#esito-automatico", text: "Come funziona" })));
      return box;
    }
    box.append(h("h4", {}, "Esito automatico ",
      o.modo ? h("span", { class: "badge", text: o.modo === "reale" ? "Reale" : "Teorico" }) : null,
      h("span", { class: "badge st", text: Auto.STATUS[o.status] || String(o.status) })));
    if (o.status === "ignorata") box.append(h("p", { class: "hint", text: "Motivo: " + (o.motivo || "n/d") }));
    const facts = [["Risultato", isNum(o.r) ? sign(o.r) + " R" : null], ["Euro", eurOf(o)], ["Azioni", isNum(o.azioni) ? String(o.azioni) : null],
      ["Sedute", o.sessions ? String(o.sessions) : null], ["Massimo a favore", isNum(o.mfe) && o.sessions ? sign(o.mfe) + " R" : null],
      ["Massimo contro", isNum(o.mae) && o.sessions ? sign(o.mae) + " R" : null]].filter((x) => x[1] !== null);
    if (facts.length) box.append(h("dl", { class: "facts" }, facts.map(([t, v]) => h("div", {}, h("dt", { text: t }), h("dd", { text: v })))));
    if ((o.eventi || []).length) box.append(h("ul", { class: "events" }, o.eventi.map((e) => h("li", {},
      h("b", { text: (Auto.EVENTI[e.tipo] || e.tipo) + " " }),
      `${fmt(e.prezzo)} — ${itDate(e.data)}${e.ora ? " alle " + e.ora : " (ora non nota)"}`))));
    if (o.risoluzione === "prudente") box.append(h("p", { class: "hint", text: "Ordine dei prezzi non ricostruibile: registrato il caso peggiore" + (isNum(o.r_max) && isNum(o.r) && o.r_max !== o.r ? ` (nel migliore ${sign(o.r_max)} R).` : ".") }));
    if ((o.diagnosi || []).length) box.append(h("b", { class: "sub-h", text: "Diagnosi del metodo" }),
      h("ul", { class: "diag" }, o.diagnosi.map((d) => h("li", { text: d.testo }))));
    for (const a of [...(o.avvisi || []), o.note].filter(Boolean)) box.append(h("p", { class: "warnline", text: "⚠ " + a }));
    box.append(h("p", { class: "hint", text: "Aggiornato il " + itDateTime(o.aggiornato) + ". Stima sui prezzi di borsa: fanno fede i dati del broker." }));
    if (o.status === "aperto" || o.status === "chiuso") {
      const msg = h("span", { class: "hint", role: "status", text: ed.copied || "" });
      box.append(h("div", { class: "btnrow" }, h("button", { type: "button", class: "btn use-auto", text: "Usa questi dati", onclick: () => {
        const r = Auto.useData(ed.draft.item, o, nowIso());
        if (!r.filled) { msg.textContent = "Nessun campo vuoto da riempire: i tuoi dati restano come sono."; return; }
        ed.draft.item = r.item; ed.changed(); ui.sections.add(it.id + ":do"); ui.sections.add(it.id + ":check");
        rebuild(`Copiati ${r.filled} campi vuoti: controlla e premi «Salva scheda».`);
      } }), msg));
    }
    return box;
  }

  /* schede chiuse in automatico -> «chiusa» (solo dopo aver riletto il repository, per non sovrascrivere altro) */
  function applyAuto() {
    if (ui.applying || (diario.connected() && !diario.synced())) return;
    ui.applying = true;
    for (const card of items("watchlist")) {
      if (ui.drafts[card.id] && ui.drafts[card.id].dirty) continue;
      const next = Auto.transition(card, outcomeOf(card.id), nowIso());
      if (next) { delete ui.drafts[card.id]; diario.save("watchlist", next); }
    }
    ui.applying = false;
  }

  /* ---------- da analizzare ---------- */
  function renderTodo() {
    const list = items("watchlist").filter((x) => x.stato === "chiusa").sort((a, b) => String(a.updated_at).localeCompare(String(b.updated_at)));
    $("todo-panel").hidden = !list.length;
    $("todo-title").textContent = `Da analizzare (${list.length})`;
    $("todo").replaceChildren(...list.map((x) => h("li", { class: "act u2" },
      h("button", { type: "button", class: "linklike", onclick: () => openItem(x.id) }, h("b", { text: x.ticker + " " }), outcomeSummary(outcomeOf(x.id)) || "chiusa: compila «Agisci»"))));
  }

  /* ---------- azioni da fare ---------- */
  function renderActions() {
    const list = Monitor.allActions(items("watchlist"), ui.prices, { maxSedute: ui.maxSedute });
    const ul = $("actions");
    ul.replaceChildren(...list.map((a) => h("li", { class: "act u" + Math.min(a.urgenza, 4) },
      h("button", { type: "button", class: "linklike", onclick: () => openItem(a.id), text: a.testo }))));
    if (!list.length) ul.append(h("li", { class: "none", text: "Niente da fare: nessuna scheda pianificata, in corso o da analizzare." }));
  }
  function openItem(id) {
    ui.open.add(id);
    $("w-state").value = ""; $("w-search").value = "";
    renderCards();
    const el = document.querySelector(`[data-id="${CSS.escape(id)}"]`);
    if (el) el.scrollIntoView({ block: "start", behavior: "smooth" });
  }

  /* ---------- bozze ---------- */
  const clone = (x) => JSON.parse(JSON.stringify(x));
  function draftFor(item) {
    if (!ui.drafts[item.id]) return { base: item.updated_at, baseStato: item.stato, item: clone(item), dirty: false };
    return ui.drafts[item.id];
  }
  const persistDrafts = () => diario.setDrafts(ui.drafts);
  const getPath = (o, path) => path.split(".").reduce((x, k) => (x == null ? undefined : x[k]), o);
  function setPath(o, path, v) {
    const keys = path.split("."), last = keys.pop();
    let x = o;
    for (const k of keys) x = x[k] || (x[k] = {});
    x[last] = v;
  }
  const toNum = (s) => { const v = parseFloat(String(s).replace(",", ".")); return isFinite(v) ? v : null; };

  /* ---------- campi dell'editor ---------- */
  function field(ed, label, path, type = "text", extra = {}) {
    const val = getPath(ed.draft.item, path);
    const set = (v) => { setPath(ed.draft.item, path, v); ed.changed(); };
    if (type === "check") {
      return h("label", { class: "check" }, h("input", { type: "checkbox", checked: val === true, onchange: (e) => set(e.target.checked) }), label);
    }
    let input;
    if (type === "area") input = h("textarea", { rows: extra.rows || 3, value: val || "", oninput: (e) => set(e.target.value) });
    else if (type === "select") {
      input = h("select", { onchange: (e) => set(e.target.value) }, extra.options.map(([v, t]) => h("option", { value: v, text: t })));
      input.value = val === true ? "si" : val === false ? "no" : val || "";
    } else if (type === "number") {
      input = h("input", { type: "text", inputmode: "decimal", value: isNum(val) ? String(val).replace(".", ",") : "", oninput: (e) => set(toNum(e.target.value)) });
    } else input = h("input", { type, value: val || "", oninput: (e) => set(e.target.value) });
    return h("label", { class: type === "area" ? "wide" : "" }, label, input);
  }

  /* ---------- scheda di scansione originale ---------- */
  function renderSnapshot(it) {
    const o = it.origine || {}, r = o.snapshot;
    if (!r) return null;
    const p = r.profile || {};
    const marks = { true: "✓", false: "✗", null: "n/d" };
    const li = (a) => h("ul", {}, a.map((t) => h("li", { text: t })));
    return section(it.id, "snap", `Scheda di scansione del ${itDate(o.scan_date)} (copia originale)`,
      h("p", { text: p.classe_motivo || "" }),
      h("p", { class: "hint", text: `Prezzo ${fmt(r.price)} ${r.currency} · catalizzatore ${itDate(r.catalyst && r.catalyst.date)} · ${r.score}/8 filtri` }),
      (p.punti_deboli || []).length ? [h("b", { text: "Punti deboli" }), li(p.punti_deboli)] : null,
      (p.punti_forza || []).length ? [h("b", { text: "Punti di forza" }), li(p.punti_forza)] : null,
      h("b", { text: "Filtri" }),
      li(Object.entries(r.filters || {}).map(([k, f]) => `${marks[f.ok]} ${k.replace(/_/g, " ")}${f.note ? " — " + f.note : ""}`)),
      h("b", { text: "Setup proposti" }),
      li((r.setups || []).map((s) => `${s.type === "retest_13ema" ? "Retest 13EMA" : "Rottura massimo"} (${s.direction}): ingresso ${fmt(s.entry)}, stop ${fmt(s.stop)}, T1 ${fmt(s.t1)}, T2 ${fmt(s.t2)}`)),
      r.tradingview ? h("a", { href: "https://www.tradingview.com/chart/?symbol=" + encodeURIComponent(r.tradingview), target: "_blank", rel: "noopener noreferrer", text: "Grafico su TradingView" }) : null);
  }

  function renderItemNews(it) {
    if (!diario.newsEnabled()) return null;
    const snap = (it.origine && it.origine.snapshot) || {};
    const found = Csv.matchNews(items("notizie"), { ticker: it.ticker, name: it.name, date: (snap.catalyst && snap.catalyst.date) || (it.origine && it.origine.scan_date) });
    if (!found.length) return null;
    return section(it.id, "news", `Notizie importate (${found.length})`, h("ul", {}, found.map(newsLi)));
  }
  function newsLi(n) {
    const link = Csv.safeLink(n.link);
    return h("li", {}, h("b", { text: itDate(n.data) + " " }),
      link ? h("a", { href: link, target: "_blank", rel: "noopener noreferrer", text: n.titolo }) : n.titolo,
      n.fonte ? h("span", { class: "hint", text: " · " + n.fonte }) : null,
      n.testo ? h("span", { class: "note", text: n.testo }) : null);
  }

  function section(id, key, title, ...body) {
    const k = id + ":" + key;
    return h("details", { class: "sec sec-" + key, open: ui.sections.has(k),
      ontoggle: (e) => { if (e.target.open) ui.sections.add(k); else ui.sections.delete(k); } },
      h("summary", { text: title }), body);
  }

  /* ---------- editor ---------- */
  function renderEditor(it, copied = "") {
    const ed = { draft: draftFor(it), copied };
    const msg = h("p", { class: "info", hidden: true, role: "alert" });
    const resultBox = h("div", { class: "resultbox" });
    const dirtyTag = h("span", { class: "dirty", text: "Modifiche non salvate", hidden: !ed.draft.dirty });
    ed.changed = () => { ed.draft.dirty = true; ui.drafts[it.id] = ed.draft; persistDrafts(); dirtyTag.hidden = false; updateResult(); };

    function updateResult() {
      const m = Lean.metrics(ed.draft.item, feeFor(it.region));
      resultBox.replaceChildren(...[
        h("b", { text: "Risultato calcolato: " }),
        m.r === null && m.eur === null ? "inserisci prezzo e azioni d'ingresso e almeno un'uscita." :
          `${m.r === null ? "R n/d" : sign(m.r) + " R"} · ${m.eur === null ? "€ n/d" : sign(m.eur) + " € netti"}` +
          (m.commissioni !== null ? ` (commissioni ${fmt(m.commissioni)} €${m.commissioniReali ? " reali" : " stimate dalle impostazioni"})` : ""),
        m.parziale ? h("div", { class: "info", text: "Uscita parziale: il risultato riguarda solo le azioni già vendute." }) : null,
        m.troppe ? h("div", { class: "info", text: "Le azioni uscite superano quelle comprate: controlla i numeri." }) : null,
      ].filter(Boolean));
    }

    const yesNo = [["", "—"], ["si", "Sì"], ["no", "No"]];
    const exitsBox = h("div", { class: "exits" });
    function renderExits() {
      const list = ed.draft.item.check.prezzi_uscita || (ed.draft.item.check.prezzi_uscita = []);
      exitsBox.replaceChildren(...list.map((x, i) => h("fieldset", { class: "exit" },
        h("legend", { text: "Uscita " + (i + 1) }),
        h("div", { class: "fields" },
          field(ed, "Data", `check.prezzi_uscita.${i}.data`, "date"),
          field(ed, "Ora", `check.prezzi_uscita.${i}.ora`, "time"),
          field(ed, "Prezzo", `check.prezzi_uscita.${i}.prezzo`, "number"),
          field(ed, "Azioni", `check.prezzi_uscita.${i}.azioni`, "number"),
          field(ed, "Motivo", `check.prezzi_uscita.${i}.motivo`, "select", { options: [["", "—"], ...Lean.MOTIVI] }),
          h("button", { type: "button", class: "btn", text: "Togli", onclick: () => { list.splice(i, 1); ed.changed(); renderExits(); } })))));
    }

    const draft = ed.draft.item;
    for (const k of ["plan", "do", "check", "act", "scarto"]) draft[k] = draft[k] || {};
    draft.plan.checklist = draft.plan.checklist || {};
    draft.check.regole_rispettate = draft.check.regole_rispettate || {};
    renderExits();

    /* regole: il menu scrive "si"/"no", nel dato restano vero/falso */
    const regole = Lean.REGOLE.map(([k, t]) => {
      const sel = h("select", { onchange: (e) => {
        if (e.target.value) draft.check.regole_rispettate[k] = e.target.value === "si"; else delete draft.check.regole_rispettate[k];
        ed.changed();
      } }, yesNo.map(([v, label]) => h("option", { value: v, text: label })));
      sel.value = draft.check.regole_rispettate[k] === true ? "si" : draft.check.regole_rispettate[k] === false ? "no" : "";
      return h("label", {}, t, sel);
    });

    const errori = Lean.ERRORI.map(([k, t]) => h("label", { class: "check" }, h("input", { type: "checkbox", checked: (draft.act.errori || []).includes(k),
      onchange: (e) => { const s = new Set(draft.act.errori || []); if (e.target.checked) s.add(k); else s.delete(k); draft.act.errori = [...s]; ed.changed(); } }), t));

    const whys = [0, 1, 2, 3, 4].map((i) => {
      draft.act.cinque_perche = draft.act.cinque_perche || ["", "", "", "", ""];
      return field(ed, `Perché ${i + 1}`, `act.cinque_perche.${i}`);
    });

    const logInput = h("input", { type: "text", placeholder: "Scrivi un appunto e premi «Aggiungi»", "aria-label": "Nuovo appunto" });

    function save() {
      const item = clone(ed.draft.item);
      const current = items("watchlist").find((x) => x.id === it.id) || it;
      msg.hidden = true;
      if (item.stato === "analizzata" && !Lean.canAnalyze(item)) {
        msg.textContent = "Per passare ad «Analizzata» scrivi almeno la lezione nella sezione «Agisci» (l'analisi chiude il ciclo).";
        msg.hidden = false; return false;
      }
      const ts = nowIso();
      /* chiusa in automatico mentre scrivevi: lo stato che non hai toccato non torna indietro */
      if (ed.draft.baseStato && item.stato === ed.draft.baseStato) item.stato = current.stato;
      if (current.auto_chiusa !== undefined) item.auto_chiusa = current.auto_chiusa;
      item.log = Store.mergeLog(current.log, item.log);
      if (item.stato !== current.stato) item.log.push({ ts, testo: `Stato: ${stateLabel(current.stato)} → ${stateLabel(item.stato)}` });
      if (item.stato === "analizzata" && !item.act.data_analisi) item.act.data_analisi = today();
      if (item.stato === "scartata" && !item.scarto.data) item.scarto.data = today();
      const m = Lean.metrics(item, feeFor(item.region));
      item.check.risultato_eur = m.eur === null ? null : Math.round(m.eur * 100) / 100;
      item.check.risultato_r = m.r === null ? null : Math.round(m.r * 1000) / 1000;
      item.updated_at = ts;
      delete ui.drafts[it.id]; persistDrafts();
      if (!diario.save("watchlist", item)) { ui.drafts[it.id] = ed.draft; persistDrafts(); return false; }
      renderAll(true);
      return true;
    }

    const conflict = ed.draft.dirty && ed.draft.base !== it.updated_at
      ? h("p", { class: "info", text: "Questa scheda è stata modificata altrove dopo che hai iniziato a scrivere: salvando, vale la tua versione." }) : null;

    const body = h("div", { class: "wl-body" }, conflict,
      h("div", { class: "fields" },
        field(ed, "Stato della scheda", "stato", "select", { options: Lean.STATI })),
      renderSnapshot(it), renderItemNews(it),
      outcomeBox(it, ed, (note) => { body.replaceWith(renderEditor(it, note)); }),
      section(it.id, "plan", "1. Pianifica (Plan)",
        field(ed, "Perché questo titolo?", "plan.perche", "area"),
        h("div", { class: "checks" }, Lean.CHECKLIST.map(([k, t]) => field(ed, t, "plan.checklist." + k, "check"))),
        h("div", { class: "fields" },
          field(ed, "Setup", "plan.setup", "select", { options: [["", "—"], ["retest_13ema", "Retest 13EMA"], ["rottura_massimo", "Rottura massimo"]] }),
          field(ed, "Direzione", "plan.direzione", "select", { options: [["long", "Long"], ["short", "Short"]] }),
          field(ed, "Tipo di ordine", "plan.order_type", "select", { options: [["", "—"], ["LIMIT", "LIMIT"], ["STOP-LIMIT", "STOP-LIMIT"]] }),
          field(ed, "Ingresso", "plan.ingresso", "number"), field(ed, "Prezzo limite", "plan.limite", "number"),
          field(ed, "Stop", "plan.stop", "number"), field(ed, "T1", "plan.t1", "number"), field(ed, "T2", "plan.t2", "number"),
          field(ed, "Importo (€)", "plan.importo_eur", "number"),
          field(ed, "Ordine valido per la seduta dopo il", "plan.data_piano", "date")),
        field(ed, "Note del piano", "plan.note", "area")),
      section(it.id, "do", "2. Esegui (Do)",
        h("div", { class: "fields" },
          field(ed, "Data d'ingresso", "do.data_ingresso", "date"), field(ed, "Ora", "do.ora_ingresso", "time"),
          field(ed, "Prezzo d'ingresso", "do.prezzo_ingresso", "number"), field(ed, "Azioni", "do.azioni", "number"),
          field(ed, "Commissioni totali reali (€)", "do.commissioni_eur", "number"), field(ed, "Ordini usati", "do.ordini_usati")),
        draft.do.auto && draft.do.auto.modo === "teorico" ? [field(ed, "Confermo: sono i dati del mio broker", "do.auto.confermato", "check"),
          h("p", { class: "hint", text: "Dati copiati dall'esito teorico: finché non li correggi o non li confermi, non contano come operazione reale." })] : null,
        field(ed, "Note di esecuzione", "do.note", "area")),
      section(it.id, "check", "3. Verifica (Check)",
        exitsBox,
        h("button", { type: "button", class: "btn", text: "Aggiungi uscita", onclick: () => {
          const bought = draft.do.azioni, sold = draft.check.prezzi_uscita.reduce((s, x) => s + (x.azioni || 0), 0);
          draft.check.prezzi_uscita.push({ data: today(), ora: "", prezzo: null, azioni: bought > sold ? bought - sold : null, motivo: "" });
          ed.changed(); renderExits();
        } }),
        h("div", { class: "fields" }, field(ed, "Data di chiusura", "check.data_uscita", "date")),
        resultBox,
        h("b", { class: "sub-h", text: "Regole rispettate?" }), h("div", { class: "fields" }, regole),
        field(ed, "Note di verifica", "check.note", "area")),
      section(it.id, "act", "4. Agisci (Act)",
        h("b", { class: "sub-h", text: "Che errori ci sono stati?" }), h("div", { class: "checks" }, errori),
        h("b", { class: "sub-h", text: "I 5 perché (parti dal problema e chiedi «perché?» a ogni risposta)" }), whys,
        field(ed, "Lezione imparata", "act.lezione", "area"),
        field(ed, "Miglioramento collegato", "act.miglioramento_id", "select",
          { options: [["", "— nessuno —"], ...items("miglioramenti").map((m) => [m.id, (m.problema || m.proposta || "senza titolo").slice(0, 70)])] }),
        h("button", { type: "button", class: "btn", text: "Crea un miglioramento da questa lezione", onclick: () => {
          const m = newImprovement({ origine: [it.id], problema: draft.act.lezione || "", causa: (draft.act.cinque_perche || []).filter(Boolean).join(" → ") });
          draft.act.miglioramento_id = m.id; ed.changed();
          if (save()) $("improvements-panel").scrollIntoView({ behavior: "smooth" });
        } })),
      draft.stato === "scartata" || it.stato === "scartata"
        ? section(it.id, "scarto", "Perché è stata scartata", field(ed, "Motivo", "scarto.motivo", "area"), h("div", { class: "fields" }, field(ed, "Data", "scarto.data", "date"))) : null,
      section(it.id, "log", `Diario della scheda (${(it.log || []).length})`,
        h("ul", { class: "log" }, (it.log || []).map((e) => h("li", {}, h("b", { text: new Date(e.ts).toLocaleString("it-IT", { dateStyle: "short", timeStyle: "short" }) + " " }), e.testo))),
        logInput, h("button", { type: "button", class: "btn", text: "Aggiungi", onclick: () => {
          const t = logInput.value.trim();
          if (!t) return;
          draft.log = [...(draft.log || []), { ts: nowIso(), testo: t }];
          ed.changed(); save();
        } })),
      msg,
      h("div", { class: "btnrow" },
        h("button", { type: "button", class: "btn primary save", text: "Salva scheda", onclick: save }),
        h("button", { type: "button", class: "btn", text: "Annulla modifiche", onclick: () => { delete ui.drafts[it.id]; persistDrafts(); renderAll(true); } }),
        h("button", { type: "button", class: "btn danger", text: "Elimina", onclick: () => {
          if (!confirm(`Eliminare la scheda ${it.ticker}? Per archiviare un'idea non usata preferisci lo stato «Scartata».`)) return;
          delete ui.drafts[it.id]; persistDrafts(); diario.remove("watchlist", it.id); ui.open.delete(it.id); renderAll(true);
        } }),
        dirtyTag));
    updateResult();
    return body;
  }

  function renderItem(it) {
    const m = Lean.metrics(it, feeFor(it.region));
    const o = outcomeOf(it.id);
    let res = m.r !== null || m.eur !== null ? `${m.r === null ? "" : sign(m.r) + " R"}${m.eur === null ? "" : " · " + sign(m.eur) + " €"}` : "";
    if (res && Lean.theoryCopy(it)) res += " (da automatico)";
    else if (!res && o && o.status !== "ignorata") res = "automatico: " + outcomeSummary({ ...o, diagnosi: [] });
    const el = h("details", { class: "wl-item st-" + it.stato, "data-id": it.id, open: ui.open.has(it.id) },
      h("summary", {},
        h("span", { class: "wl-name" }, h("b", { text: it.ticker + " " }), it.name || ""),
        h("span", { class: "badge wl-badge", text: stateLabel(it.stato) }),
        h("span", { class: "wl-meta", text: `scansione ${itDate(it.origine && it.origine.scan_date)}${res ? " · " + res : ""}` })));
    const fill = () => { if (!el.querySelector(".wl-body")) el.append(renderEditor(it)); };
    el.addEventListener("toggle", () => { if (el.open) { ui.open.add(it.id); fill(); } else ui.open.delete(it.id); });
    if (el.open) fill();
    return el;
  }

  function renderCards() {
    const all = items("watchlist");
    const fs = $("w-state").value, q = $("w-search").value.trim().toLowerCase();
    const shown = all.filter((x) => (!fs || x.stato === fs) && (!q || JSON.stringify(
      [x.ticker, x.name, x.plan && x.plan.perche, x.plan && x.plan.note, x.act && x.act.lezione, x.check && x.check.note, x.log]).toLowerCase().includes(q)));
    $("wl-count").textContent = all.length ? `${shown.length} di ${all.length} schede` : "";
    const box = $("cards");
    box.replaceChildren();
    for (const [key, label] of Lean.STATI) {
      const group = shown.filter((x) => x.stato === key).sort((a, b) => String(b.created_at).localeCompare(String(a.created_at)));
      if (group.length) box.append(h("h2", { class: "group", text: `${label} (${group.length})` }), ...group.map(renderItem));
    }
    if (!all.length) box.append(h("p", { class: "empty" }, "La watchlist è vuota. Apri le ", h("a", { href: "index.html", text: "scansioni" }), " e premi «Aggiungi alla watchlist» su una scheda (anche di una data passata, dall'Archivio)."));
    else if (!shown.length) box.append(h("p", { class: "empty", text: "Nessuna scheda con questi filtri." }));
  }

  /* ---------- cruscotto ---------- */
  function renderDashboard() {
    const s = Lean.stats(items("watchlist"), feeFor);
    const tile = (t, v, sub) => h("dl", { class: "tile" }, h("dt", { text: t }), h("dd", {}, h("b", { text: v }), sub ? h("span", { text: sub }) : null));
    const box = $("dash");
    box.replaceChildren(h("div", { class: "tiles" },
      tile("Piani rispettati", s.piani_rispettati_pct === null ? "n/d" : nf0.format(s.piani_rispettati_pct) + "%", `su ${s.piani_valutati} operazioni valutate`),
      tile("R medio reale", s.r_medio === null ? "n/d" : sign(s.r_medio) + " R", `su ${s.r_n} operazioni`),
      tile("Risultato in €", s.eur_totale === null ? "n/d" : sign(s.eur_totale) + " €", s.eur_n ? `media ${sign(s.eur_medio)} € · ${s.in_guadagno} in guadagno, ${s.in_perdita} in perdita` : "nessuna chiusa con dati tuoi"),
      tile("Da analizzare", String(s.da_analizzare), "chiuse senza analisi"),
      tile("Segnale → analisi", s.giorni_analisi === null ? "n/d" : nf0.format(s.giorni_analisi) + " giorni", "tempo medio"),
      tile("Schede", String(s.schede), `${s.chiuse} chiuse · ${s.scartate} scartate`)));
    if (s.da_analizzare) box.append(h("p", { class: "info", text: `${s.da_analizzare} ${s.da_analizzare === 1 ? "operazione chiusa aspetta" : "operazioni chiuse aspettano"} l'analisi: è obbligatoria per chiudere il ciclo.` }));
    if (s.esiti.length) box.append(h("p", { class: "hint", text: "Esiti (motivo dell'ultima uscita): " + s.esiti.map((e) => `${e.label} ${e.n}`).join(" · ") }));
    renderAutoStats(box, tile);
    box.append(h("h3", { text: "Pareto degli errori personali" }));
    if (!s.pareto.total) box.append(h("p", { class: "hint", text: "Nessun errore registrato: compare quando analizzi le operazioni (sezione «Agisci»)." }));
    else box.append(paretoChart(s.pareto), paretoTable(s.pareto));
  }

  function renderAutoStats(box, tile) {
    const doc = diario.auto(), a = Auto.stats(items("watchlist"), doc), p = Auto.pareto(items("watchlist"), doc);
    box.append(h("h3", { text: "Esiti automatici" }));
    if (!a.seguite) { box.append(h("p", { class: "hint", text: "Ancora nessun esito automatico." })); return; }
    const r = (x) => (x === null ? "n/d" : sign(x) + " R");
    box.append(h("div", { class: "tiles" },
      tile("Vincenti", a.chiuse ? `${a.vincenti} su ${a.chiuse}` : "n/d", `${a.aperte} aperte · ${a.non_eseguite} non eseguite`),
      tile("R medio teorico", r(a.r_teorico), `su ${a.n_teorico} chiuse`),
      tile("R medio reale", r(a.r_reale), `su ${a.n_reale} con ingresso tuo`),
      tile(a.al_lordo ? "Euro (in parte lordi)" : "Euro netti", a.netto_eur === null ? "n/d" : sign(a.netto_eur) + " €", `su ${a.netto_n} chiuse`)));
    box.append(h("h3", { text: "Pareto delle diagnosi (esiti del metodo)" }));
    if (!p.total) box.append(h("p", { class: "hint", text: "Nessuna diagnosi per ora." }));
    else box.append(paretoChart(p, "Pareto delle diagnosi", "della diagnosi"), paretoTable(p, "Diagnosi"));
  }

  /* barre = quota di ciascun errore, linea = cumulata: stessa scala 0-100% */
  function paretoChart(p, title = "Pareto degli errori", what = "dell'errore") {
    const W = Math.max(280, Math.min(760, $("dash").clientWidth || 340)), H = 220, L = 40, R = 10, T = 20, B = 40;
    const step = (W - L - R) / p.rows.length, bw = Math.min(46, step * 0.6);
    const y = (v) => T + (H - T - B) * (1 - v / 100), cx = (i) => L + step * (i + 0.5);
    const tip = h("div", { class: "c-tip", hidden: true });
    const root = svg("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: "img",
      "aria-label": title + ": " + p.rows.map((r) => `${r.label} ${r.n}`).join(", ") });
    for (const v of [0, 50, 80, 100]) root.append(svg("line", { x1: L, x2: W - R, y1: y(v), y2: y(v), class: v === 80 ? "c-ref" : "c-grid" }),
      svg("text", { x: L - 5, y: y(v) + 4, "text-anchor": "end", class: "c-tick" }, v + "%"));
    p.rows.forEach((r, i) => {
      const top = y(r.pct), base = y(0), x = cx(i) - bw / 2, rad = Math.min(4, base - top);
      root.append(svg("path", { class: "c-bar", d: `M${x} ${base}V${top + rad}Q${x} ${top} ${x + rad} ${top}H${x + bw - rad}Q${x + bw} ${top} ${x + bw} ${top + rad}V${base}Z` }),
        svg("text", { x: cx(i), y: H - B + 15, "text-anchor": "middle", class: "c-tick" }, (r.short || r.label.split(" ")[0]).slice(0, Math.max(3, Math.floor(step / 6)))),
        svg("text", { x: cx(i), y: H - B + 29, "text-anchor": "middle", class: "c-tick" }, "n=" + r.n));
    });
    if (p.rows.length > 1) root.append(svg("path", { class: "c-line", d: p.rows.map((r, i) => `${i ? "L" : "M"}${cx(i)} ${y(r.cum)}`).join("") }));
    p.rows.forEach((r, i) => {
      root.append(svg("circle", { class: "c-pt", cx: cx(i), cy: y(r.cum), r: 4 }));
      const hit = svg("rect", { x: L + step * i, y: T, width: step, height: H - T - B, fill: "transparent", tabindex: 0, "aria-label": `${r.label}: ${r.n}` });
      const show = () => { tip.replaceChildren(h("b", { text: r.label }), h("span", { text: `${r.n} volte (${nf0.format(r.pct)}%)` }), h("span", { text: `cumulata ${nf0.format(r.cum)}%` })); tip.style.left = Math.max(0, Math.min(W - 130, cx(i) - 60)) + "px"; tip.hidden = false; };
      for (const ev of ["pointerenter", "pointerdown", "focus"]) hit.addEventListener(ev, show);
      for (const ev of ["pointerleave", "blur"]) hit.addEventListener(ev, () => { tip.hidden = true; });
      root.append(hit);
    });
    return h("div", { class: "chart pareto" },
      h("div", { class: "legend" }, h("span", {}, h("i", { class: "k-bar" }), "quota " + what), h("span", {}, h("i", { class: "k-line" }), "cumulata")),
      root, tip);
  }
  const paretoTable = (p, what = "Errore") => h("table", { class: "stat-tbl" },
    h("thead", {}, h("tr", {}, [what, "Volte", "Quota", "Cumulata"].map((t) => h("th", { text: t })))),
    h("tbody", {}, p.rows.map((r) => h("tr", {}, h("td", { text: r.label }), h("td", { text: String(r.n) }), h("td", { text: nf0.format(r.pct) + "%" }), h("td", { text: nf0.format(r.cum) + "%" })))));

  /* ---------- miglioramenti ---------- */
  const IMP_STATES = [["proposta", "Proposta"], ["in_prova", "In prova"], ["adottata", "Adottata"], ["scartata", "Scartata"]];
  function newImprovement(data = {}) {
    const ts = nowIso();
    const m = { id: Store.newId("m"), created_at: ts, updated_at: ts, data: today(), origine: [], problema: "", causa: "", proposta: "", verifica: "", stato: "proposta", esito: "", ...data };
    diario.save("miglioramenti", m);
    ui.sections.add(m.id + ":imp");
    return m;
  }
  function renderImprovements() {
    const list = items("miglioramenti").sort((a, b) => String(b.created_at).localeCompare(String(a.created_at)));
    const cards = items("watchlist");
    const box = $("improvements");
    box.replaceChildren(...list.map((m) => {
      const key = "imp:" + m.id;
      const ed = { draft: ui.drafts[key] || { base: m.updated_at, item: clone(m), dirty: false } };
      const tag = h("span", { class: "dirty", text: "Modifiche non salvate", hidden: !ed.draft.dirty });
      ed.changed = () => { ed.draft.dirty = true; ui.drafts[key] = ed.draft; persistDrafts(); tag.hidden = false; };
      const origin = (m.origine || []).map((id) => (cards.find((c) => c.id === id) || {}).ticker).filter(Boolean).join(", ");
      const stateName = (IMP_STATES.find((x) => x[0] === m.stato) || ["", m.stato])[1];
      return section(m.id, "imp", `${stateName} · ${m.problema || m.proposta || "Nuovo miglioramento"}`.slice(0, 110),
        h("p", { class: "hint", text: `Creato il ${itDate(m.data)}${origin ? " · dalle schede: " + origin : ""}` }),
        field(ed, "Problema", "problema", "area", { rows: 2 }), field(ed, "Causa (i 5 perché)", "causa", "area", { rows: 2 }),
        field(ed, "Proposta", "proposta", "area", { rows: 2 }), field(ed, "Come verificarla (backtest / diario)", "verifica", "area", { rows: 2 }),
        h("div", { class: "fields" }, field(ed, "Stato", "stato", "select", { options: IMP_STATES })),
        field(ed, "Esito", "esito", "area", { rows: 2 }),
        h("div", { class: "btnrow" },
          h("button", { type: "button", class: "btn primary save", text: "Salva", onclick: () => {
            const item = { ...clone(ed.draft.item), updated_at: nowIso() };
            delete ui.drafts[key]; persistDrafts(); diario.save("miglioramenti", item); renderAll(true);
          } }),
          h("button", { type: "button", class: "btn danger", text: "Elimina", onclick: () => {
            if (!confirm("Eliminare questo miglioramento?")) return;
            delete ui.drafts[key]; persistDrafts(); diario.remove("miglioramenti", m.id); renderAll(true);
          } }), tag));
    }));
    if (!list.length) box.append(h("p", { class: "hint", text: "Ancora nessun miglioramento registrato." }));
  }

  /* ---------- collegamento, backup, notizie ---------- */
  function show(el, text) { el.textContent = text; el.hidden = !text; }

  function bindConnection() {
    const conn = diario.connection();
    $("c-owner").value = conn.owner;
    $("c-repo").value = conn.repo;
    $("go-connect").addEventListener("click", () => { $("collegamento").open = true; });
    $("conn-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const msg = $("conn-msg");
      msg.className = "info"; show(msg, "Verifica in corso…");
      try {
        const info = await diario.connect({ owner: $("c-owner").value, repo: $("c-repo").value, tok: $("c-token").value });
        $("c-token").value = "";
        const ok = await diario.sync();
        msg.className = ok ? "info ok" : "info";
        show(msg, ok ? `Collegato a ${info.fullName}: il repository è privato. Dati sincronizzati.`
          : `Collegato a ${info.fullName} (privato), ma la sincronizzazione non è riuscita: ${diario.syncState().testo}`);
      } catch (err) {
        msg.className = err.kind === "public" ? "info danger-box" : "info";
        show(msg, err.message);
      }
      renderStatus();
    });
    $("disconnect").addEventListener("click", () => {
      diario.disconnect(); $("c-token").value = "";
      show($("conn-msg"), "Token cancellato da questo dispositivo.");
      renderStatus();
    });
    $("clear-local").addEventListener("click", () => {
      const n = diario.queue().length;
      if (!confirm((n ? `ATTENZIONE: ${n} modifiche non sono ancora state salvate nel repository e andranno perse. ` : "") + "Cancellare schede, bozze e notizie da questo dispositivo?")) return;
      diario.clearLocal(); ui.drafts = {}; ui.open.clear(); renderAll(true);
    });
    $("sync-now").addEventListener("click", () => diario.sync());
  }

  function bindBackup() {
    $("export").addEventListener("click", () => {
      const files = Object.fromEntries(Store.KEYS.map((f) => [f, { version: 1, items: diario.items(f, { withDeleted: true }) }]));
      const blob = new Blob([JSON.stringify({ format: "screener-diario", version: 1, exported_at: nowIso(), files }, null, 2)], { type: "application/json" });
      const a = h("a", { href: URL.createObjectURL(blob), download: `diario-trade-backup-${today()}.json` });
      document.body.append(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 2000);
    });
    $("import").addEventListener("change", async (e) => {
      const file = e.target.files[0];
      if (!file) return;
      try {
        const data = JSON.parse(await file.text());
        if (!data || data.format !== "screener-diario" || !data.files) throw new Error("non è un backup di questo strumento");
        let n = 0;
        for (const f of Store.KEYS) {
          if (!data.files[f]) continue;
          const mine = new Map(diario.items(f, { withDeleted: true }).map((x) => [x.id, x]));
          for (const it of Store.parseDoc(JSON.stringify(data.files[f])).items) {
            const merged = mine.has(it.id) ? Store.mergeItems([mine.get(it.id)], [it])[0] : it;
            if (JSON.stringify(merged) !== JSON.stringify(mine.get(it.id))) { diario.save(f, merged); n++; }
          }
        }
        show($("backup-msg"), `Reimport completato: ${n} elementi aggiunti o aggiornati.`);
        renderAll(true);
      } catch (err) { show($("backup-msg"), "Impossibile reimportare: " + err.message); }
      e.target.value = "";
    });
  }

  function renderNewsArea() {
    const box = $("news-area");
    const on = diario.newsEnabled();
    $("news-on").checked = on;
    box.replaceChildren();
    if (!on) { ui.csv = null; return; }
    const msg = h("p", { class: "info", hidden: true, role: "status" });
    const mapBox = h("div", {});
    const saved = items("config").find((x) => x.id === "mappatura_notizie");
    function renderMapping() {
      mapBox.replaceChildren();
      if (!ui.csv) return;
      const { parsed, mapping } = ui.csv;
      const preview = Csv.toNews(parsed, mapping, nowIso());
      mapBox.append(
        h("p", { class: "hint", text: `Righe nel file: ${parsed.rows.length}, separatore «${parsed.delimiter === "\t" ? "tabulazione" : parsed.delimiter}». Indica quale colonna contiene ogni informazione.` }),
        h("div", { class: "fields" }, Csv.FIELDS.map(([f, label]) => {
          const sel = h("select", { onchange: (e) => { mapping[f] = e.target.value; renderMapping(); } },
            h("option", { value: "", text: "— non usare —" }), parsed.header.map((c) => h("option", { value: c, text: c })));
          sel.value = mapping[f] || "";
          return h("label", {}, label, sel);
        })),
        h("p", { class: "hint", text: `Notizie riconosciute: ${preview.items.length} · righe senza data o titolo: ${preview.skipped} · doppioni: ${preview.duplicates}.` }),
        h("ul", { class: "newslist" }, preview.items.slice(0, 3).map(newsLi)),
        h("button", { type: "button", class: "btn primary", text: `Importa ${preview.items.length} notizie`, disabled: !preview.items.length, onclick: () => {
          const old = new Map(diario.items("notizie", { withDeleted: true }).map((x) => [x.id, x]));
          let n = 0;
          for (const it of preview.items) {
            const prev = old.get(it.id);
            if (prev && !prev.deleted && ["ticker", "societa", "fonte", "link", "testo"].every((k) => prev[k] === it[k])) continue;
            if (!diario.save("notizie", it)) break;
            n++;
          }
          diario.save("config", { id: "mappatura_notizie", updated_at: nowIso(), mappatura: mapping });
          ui.csv = null; renderAll(true);
          const m = $("news-area").querySelector(".info");
          show(m, `Importate ${n} notizie nuove o aggiornate.`);
        } }));
    }
    const input = h("input", { type: "file", accept: ".csv,.txt,.xlsx,.xls,text/csv", onchange: async (e) => {
      const file = e.target.files[0];
      if (!file) return;
      msg.hidden = true;
      try {
        if (file.size > 3e6) throw new Error("File troppo grande (oltre 3 MB): esporta un periodo più breve.");
        const parsed = Csv.parse(Csv.decode(await file.arrayBuffer()));
        if (!parsed.rows.length) throw new Error("Il file non contiene righe.");
        ui.csv = { parsed, mapping: Csv.guessMapping(parsed.header, saved && saved.mappatura) };
      } catch (err) { ui.csv = null; show(msg, err.message); }
      renderMapping();
    } });
    const total = items("notizie").length;
    box.append(h("label", { class: "filebtn" }, "Scegli il file CSV", input), msg, mapBox,
      h("p", { class: "hint", text: `Notizie in archivio: ${total}. Compaiono nelle schede con lo stesso titolo e data vicina (±3 giorni) al catalizzatore. Restano nel tuo repository privato.` }));
    renderMapping();
  }

  /* ---------- tutto ---------- */
  const typing = () => {
    const a = document.activeElement;
    return !!a && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName) && !!a.closest("#cards, #improvements, #news-area");
  };
  function renderAll(force) {
    renderStatus(); renderSaveInfo(); renderTodo(); renderActions(); renderDashboard();
    if (!force && typing()) { ui.stale = true; return; }     // non strappare il campo da sotto le dita
    ui.stale = false;
    renderCards(); renderImprovements(); renderNewsArea();
  }

  async function loadPublic() {
    const json = (u) => fetch(u, { cache: "no-cache" }).then((r) => (r.ok ? r.json() : null)).catch(() => null);
    const [settings, ...prices] = await Promise.all([json("data/settings.json"), ...REGIONS.map((r) => json(`data/recent_prices/${r}.json`))]);
    REGIONS.forEach((r, i) => { if (prices[i]) ui.prices[r] = prices[i]; });
    ui.maxSedute = (settings && settings.simulator && settings.simulator.max_sedute) || 10;
    renderActions();
  }

  function init() {
    $("w-state").append(h("option", { value: "", text: "Tutti" }), ...Lean.STATI.map(([v, t]) => h("option", { value: v, text: t })));
    $("w-state").addEventListener("change", renderCards);
    $("w-search").addEventListener("input", renderCards);
    $("new-improvement").addEventListener("click", () => { newImprovement(); renderAll(true); });
    $("news-on").addEventListener("change", (e) => { diario.setNewsEnabled(e.target.checked); renderAll(true); });
    bindConnection();
    bindBackup();
    diario.on((kind) => {
      if (kind === "status") { renderStatus(); return; }
      applyAuto(); renderAll(false);
    });
    document.addEventListener("focusout", () => setTimeout(() => { if (ui.stale && !typing()) renderAll(false); }, 200));
    window.addEventListener("online", () => diario.sync());
    document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") diario.sync(); });
    if (location.hash === "#collegamento") $("collegamento").open = true;
    applyAuto();
    renderAll(true);
    loadPublic();
    diario.sync();
    window.__watchlist = { diario, ui };
  }
  init();
})();
