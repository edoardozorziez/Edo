"use strict";
/* Diario privato: modulo puro (nessun DOM, nessuna rete diretta) per documenti, fusione, coda e sincronizzazione.
   Ogni file del repository privato ha la forma { "version": 1, "items": [ {id, updated_at, …} ] }.
   Testato con `node --test tests/js/`. */
const Store = (() => {
  const FILES = { watchlist: "watchlist.json", miglioramenti: "miglioramenti.json", notizie: "notizie.json", config: "config.json" };
  const KEYS = Object.keys(FILES);
  const VERSION = 1;
  const MAX_RETRIES = 3;

  const emptyDoc = () => ({ version: VERSION, items: [] });
  const isItem = (x) => !!x && typeof x === "object" && !Array.isArray(x) && typeof x.id === "string" && x.id !== "";

  function newId(prefix, now = Date.now(), rnd = Math.random) {
    return `${prefix}_${now.toString(36)}_${Math.floor(rnd() * 36 ** 6).toString(36).padStart(6, "0")}`;
  }

  /* Testo del file -> documento. Un contenuto non riconosciuto solleva un errore: non va MAI sovrascritto. */
  function parseDoc(text) {
    if (text === null || text === undefined || String(text).trim() === "") return emptyDoc();
    let d;
    try { d = JSON.parse(text); } catch (_) { throw new Error("file non leggibile: JSON non valido"); }
    if (!d || typeof d !== "object" || Array.isArray(d)) throw new Error("file non leggibile: formato inatteso");
    if (d.items !== undefined && !Array.isArray(d.items)) throw new Error("file non leggibile: «items» non è un elenco");
    if (d.version > VERSION) throw new Error("file scritto da una versione più nuova dello strumento: ricarica la pagina");
    return { ...d, version: VERSION, items: (d.items || []).filter(isItem) };
  }

  const serializeDoc = (doc) => JSON.stringify({ ...doc, version: VERSION }, null, 2) + "\n";

  const time = (x) => { const t = Date.parse(x && x.updated_at); return isFinite(t) ? t : 0; };

  /* diario cronologico: le voci scritte su dispositivi diversi si sommano */
  function mergeLog(a, b) {
    const seen = new Map();
    for (const e of [...(a || []), ...(b || [])]) if (e) seen.set(`${e.ts}|${e.testo}`, e);
    return [...seen.values()].sort((x, y) => String(x.ts).localeCompare(String(y.ts)));
  }

  /* Per ogni id vince l'elemento con updated_at più recente (a parità, quello del secondo elenco). */
  function mergeItems(base, incoming) {
    const map = new Map();
    for (const it of base || []) if (isItem(it)) map.set(it.id, it);
    for (const it of incoming || []) {
      if (!isItem(it)) continue;
      const old = map.get(it.id);
      if (!old) { map.set(it.id, it); continue; }
      const [win, lose] = time(it) >= time(old) ? [it, old] : [old, it];
      map.set(it.id, !win.deleted && (win.log || lose.log) ? { ...win, log: mergeLog(lose.log, win.log) } : win);
    }
    return [...map.values()];
  }

  const live = (items) => (items || []).filter((x) => !x.deleted);

  /* ---------- coda delle modifiche non ancora salvate ---------- */
  /* Un'operazione = { file, item }. Si tiene solo l'ultima versione di ogni elemento. */
  function enqueue(queue, file, item) {
    if (!FILES[file]) throw new Error("file sconosciuto: " + file);
    if (!isItem(item)) throw new Error("elemento senza id");
    const rest = (queue || []).filter((op) => !(op.file === file && op.item.id === item.id));
    const old = (queue || []).find((op) => op.file === file && op.item.id === item.id);
    const merged = old ? mergeItems([old.item], [item])[0] : item;
    return [...rest, { file, item: merged }];
  }

  const pendingItems = (queue, file) => (queue || []).filter((op) => op.file === file).map((op) => op.item);

  /* Toglie dalla coda le operazioni salvate; quelle modificate nel frattempo restano. */
  function ack(queue, file, sent) {
    const done = new Set(sent.map((it) => `${it.id}|${it.updated_at}|${JSON.stringify(it)}`));
    return (queue || []).filter((op) => !(op.file === file && done.has(`${op.item.id}|${op.item.updated_at}|${JSON.stringify(op.item)}`)));
  }

  /* ---------- base64 compatibile con UTF-8 (lettere accentate) ---------- */
  function b64encode(text) {
    const bytes = new TextEncoder().encode(text);
    let bin = "";
    for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    return btoa(bin);
  }
  function b64decode(b64) {
    const bin = atob(String(b64).replace(/\s+/g, ""));
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return new TextDecoder("utf-8").decode(bytes);
  }

  /* ---------- sincronizzazione di un file ---------- */
  /* client = { getFile(path) -> {text, sha} | null, putFile(path, text, sha, message) -> {sha} }.
     Legge, fonde per id, scrive; se il file è cambiato nel frattempo (err.kind === "conflict") rilegge e riprova. */
  async function syncFile(client, file, pending) {
    const path = FILES[file];
    for (let attempt = 0; ; attempt++) {
      const remote = await client.getFile(path);
      const doc = remote ? parseDoc(remote.text) : emptyDoc();
      const items = mergeItems(doc.items, pending);
      items.sort((a, b) => a.id.localeCompare(b.id));
      const next = { ...doc, items };
      const sorted = { ...doc, items: [...doc.items].sort((a, b) => a.id.localeCompare(b.id)) };
      if (!pending.length || (remote && serializeDoc(next) === serializeDoc(sorted)))
        return { items: remote || pending.length ? items : [], written: false, attempts: attempt + 1 };
      try {
        await client.putFile(path, serializeDoc(next), remote ? remote.sha : null, "diario: aggiorna " + path);
        return { items, written: true, attempts: attempt + 1 };
      } catch (e) {
        if (!e || e.kind !== "conflict" || attempt >= MAX_RETRIES) throw e;
      }
    }
  }

  /* ---------- impostazioni condivise fra dispositivi e workflow (config.json) ---------- */
  const SETTINGS_ID = "impostazioni";
  const nonNeg = (x, d) => (typeof x === "number" && isFinite(x) && x >= 0 ? x : d);
  const cleanFees = (fees) => Object.fromEntries(["asia", "europe", "us"].map((r) => {
    const f = (fees && fees[r]) || {};
    return [r, { fixed: nonNeg(f.fixed, 0), pct: nonNeg(f.pct, 0), min: nonNeg(f.min, 0) }];
  }));

  /* local = impostazioni del browser (localStorage, forma {importoTipico, sogliaCosti, showShort, fees, updated_at?});
     remote = elemento «impostazioni» di config.json. Ritorna { local, push }: local da riscrivere (o null),
     push = elemento da salvare nel repository (o null). Vince la modifica più recente. */
  function reconcileSettings(local, remote, now) {
    const l = local || {};
    const has = !!remote && !remote.deleted;
    if (has && (!l.updated_at || time(remote) > time(l))) {
      return { push: null, local: { ...l, importoTipico: nonNeg(remote.importo_tipico, 1000), sogliaCosti: nonNeg(remote.soglia_costi, 10),
        fees: cleanFees(remote.commissioni), updated_at: remote.updated_at } };
    }
    const fees = cleanFees(l.fees);
    const custom = !!l.updated_at || Object.values(fees).some((f) => f.fixed || f.pct || f.min)
      || nonNeg(l.importoTipico, 1000) !== 1000 || nonNeg(l.sogliaCosti, 10) !== 10;
    if (!custom || (has && time(l) <= time(remote))) return { push: null, local: null };
    const updated_at = l.updated_at || now;
    return { local: { ...l, updated_at }, push: { id: SETTINGS_ID, updated_at, importo_tipico: nonNeg(l.importoTipico, 1000),
      soglia_costi: nonNeg(l.sogliaCosti, 10), commissioni: fees } };
  }

  return { SETTINGS_ID, reconcileSettings, FILES, KEYS, VERSION, MAX_RETRIES, emptyDoc, isItem, newId, parseDoc, serializeDoc, mergeItems, mergeLog, live,
    enqueue, pendingItems, ack, b64encode, b64decode, syncFile };
})();

if (typeof module !== "undefined" && module.exports) module.exports = Store;
