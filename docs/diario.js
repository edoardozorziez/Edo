"use strict";
/* Strato del browser per il diario privato: impostazioni, token, copia locale, coda e sincronizzazione.
   Usato da index.html e watchlist.html. Tutta la logica di fusione sta in store.js (testata);
   qui c'è il collegamento a localStorage (iniettabile nei test) e al client GitHub. */
const Diario = (() => {
  const isNode = typeof module !== "undefined" && !!module.exports;
  const S = isNode ? require("./store.js") : Store;
  const A = isNode ? require("./auto.js") : null;      // nel browser: Auto (solo nella pagina watchlist)
  const parseAuto = (text) => {
    const mod = A || (typeof Auto !== "undefined" ? Auto : null);
    if (mod) return mod.parse(text);
    try { return JSON.parse(text); } catch (_) { return null; }
  };
  const GH = isNode ? require("./github.js") : GitHubClient;

  const K = {
    conn: "screener.diario.conn", token: "screener.diario.token", cache: "screener.diario.cache",
    queue: "screener.diario.queue", drafts: "screener.diario.drafts", news: "screener.diario.news",
    auto: "screener.diario.auto", saved: "screener.diario.saved", settings: "screener.settings.v2",
  };
  const DEFAULT_CONN = { owner: "edoardozorziez", repo: "Edo---Diario-Trade" };

  function create({ storage, fetchImpl, onChange } = {}) {
    const ls = storage || localStorage;
    let status = { stato: "idle", errore: null, last: null };
    let running = null, again = false;
    const listeners = onChange ? [onChange] : [];

    const read = (key, dflt) => {
      try { const v = ls.getItem(key); return v === null || v === undefined ? dflt : JSON.parse(v); } catch (_) { return dflt; }
    };
    const write = (key, val) => {
      try { ls.setItem(key, JSON.stringify(val)); return true; }
      catch (_) { setStatus("errore", "Memoria del browser piena o bloccata: la modifica NON è stata salvata su questo dispositivo."); return false; }
    };
    const emit = (kind) => { for (const f of listeners) f(kind); };
    function setStatus(stato, errore = null) { status = { stato, errore, last: status.last }; emit("status"); }

    const connection = () => ({ ...DEFAULT_CONN, ...(read(K.conn, {}) || {}) });
    const token = () => { try { return ls.getItem(K.token) || ""; } catch (_) { return ""; } };
    const connected = () => token() !== "";
    const queue = () => read(K.queue, []) || [];
    const cache = () => read(K.cache, {}) || {};

    /* elementi visti dall'utente: copia locale + modifiche in coda */
    function items(file, { withDeleted = false } = {}) {
      const all = S.mergeItems(cache()[file] || [], S.pendingItems(queue(), file));
      return withDeleted ? all : S.live(all);
    }

    /* salva un elemento: subito in coda sul dispositivo, poi (se collegato) su GitHub */
    function save(file, item) {
      const ok = write(K.queue, S.enqueue(queue(), file, item));
      if (ok) { emit("data"); if (connected()) sync(); }
      return ok;
    }
    const remove = (file, id, now = new Date().toISOString()) => save(file, { id, updated_at: now, deleted: true });

    function client(conn = connection(), tok = token()) {
      return GH.create({ owner: conn.owner, repo: conn.repo, token: tok, fetchImpl });
    }

    /* prova il collegamento e, solo se il repository è privato, salva impostazioni e token */
    async function connect({ owner, repo, tok }) {
      const conn = { owner: String(owner || "").trim(), repo: String(repo || "").trim() };
      const t = String(tok || "").trim() || token();
      const info = await client(conn, t).checkRepo();
      write(K.conn, conn);
      try { ls.setItem(K.token, t); } catch (_) { throw new Error("Impossibile salvare il token su questo browser (modalità privata?)."); }
      setStatus("idle");
      return info;
    }
    function disconnect() { try { ls.removeItem(K.token); } catch (_) { /* niente */ } status.last = null; setStatus("idle"); }
    function clearLocal() {
      for (const k of [K.cache, K.queue, K.drafts, K.auto, K.saved]) { try { ls.removeItem(k); } catch (_) { /* niente */ } }
      emit("data");
    }

    async function syncOnce() {
      const c = client();
      await c.checkRepo();                       // mai scrivere su un repository pubblico
      for (const file of S.KEYS) {
        const sent = S.pendingItems(queue(), file);
        const res = await S.syncFile(c, file, sent);
        const all = cache();
        all[file] = res.items;
        if (write(K.cache, all)) write(K.queue, S.ack(queue(), file, sent));
        if (res.written && file === "watchlist") write(K.saved, new Date().toISOString());
      }
      /* automatico.json: lo scrive solo il workflow, qui si legge soltanto */
      const res = await c.getFile("automatico.json");
      const doc = res ? parseAuto(res.text) : null;
      if (doc || !res) write(K.auto, doc);
    }

    /* impostazioni condivise: allinea localStorage e l'elemento «impostazioni» di config.json */
    function shareSettings() {
      const remote = items("config", { withDeleted: true }).find((x) => x.id === S.SETTINGS_ID);
      const r = S.reconcileSettings(read(K.settings, null), remote, new Date().toISOString());
      if (r.local) write(K.settings, r.local);
      if (r.push) save("config", r.push);
    }

    /* una sola sincronizzazione alla volta; le richieste nel frattempo ne accodano un'altra */
    function sync() {
      if (!connected()) return Promise.resolve(false);
      if (running) { again = true; return running; }
      setStatus("sync");
      running = (async () => {
        try {
          do { again = false; await syncOnce(); } while (again);
        } catch (e) {
          running = null;
          setStatus("errore", e && e.message ? e.message : "errore sconosciuto");
          return false;
        }
        running = null;          // prima degli avvisi: chi salva in risposta avvia una nuova sincronizzazione
        status.last = new Date().toISOString();
        setStatus("idle");
        shareSettings();
        emit("data");
        return true;
      })();
      return running;
    }

    /* ultima modifica delle schede arrivata nel repository (vista da questo dispositivo) */
    function lastSaved() {
      const times = [read(K.saved, null), ...(cache().watchlist || []).map((x) => x.updated_at)]
        .map((t) => Date.parse(t)).filter(isFinite);
      return times.length ? new Date(Math.max(...times)).toISOString() : null;
    }

    /* "salvato / da sincronizzare / errore" */
    function syncState() {
      const n = queue().length;
      const q = n === 1 ? "1 modifica da sincronizzare" : n + " modifiche da sincronizzare";
      if (!connected()) return { cls: "off", testo: "Diario non collegato" + (n ? " · " + q + " (salvate solo su questo dispositivo)" : ""), n };
      if (status.stato === "sync") return { cls: "wait", testo: "Sincronizzazione in corso…", n };
      if (status.stato === "errore") return { cls: "err", testo: "Errore: " + status.errore + (n ? " · " + q : ""), n };
      if (n) return { cls: "wait", testo: q, n };
      return { cls: "ok", testo: status.last ? "Salvato nel repository privato" : "Collegato (copia locale)", n };
    }

    const newsEnabled = () => read(K.news, false) === true;
    const setNewsEnabled = (v) => { write(K.news, v === true); emit("data"); };

    return { connection, connected, items, save, remove, connect, disconnect, clearLocal, sync, syncState, queue, cache,
      newsEnabled, setNewsEnabled, shareSettings, lastSaved, auto: () => read(K.auto, null), synced: () => status.last !== null, on: (f) => listeners.push(f),
      drafts: () => read(K.drafts, {}) || {}, setDrafts: (d) => write(K.drafts, d) };
  }

  return { create, KEYS: K, DEFAULT_CONN };
})();

if (typeof module !== "undefined" && module.exports) module.exports = Diario;
