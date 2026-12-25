"use strict";
/* Notizie esportate da Investing (CSV): parser, mappatura colonne, date e abbinamento ai titoli.
   Modulo puro, testato con node. Il contenuto del file è testo NON fidato: la pagina lo mostra solo
   con textContent e accetta come link soltanto indirizzi http/https. */
const Csv = (() => {
  const FIELDS = [["data", "Data"], ["titolo", "Titolo"], ["ticker", "Ticker"], ["societa", "Nome società"],
    ["fonte", "Fonte"], ["link", "Link"], ["testo", "Testo"]];
  const MAX_TEXT = 1000;

  function detectDelimiter(text) {
    const counts = { ",": 0, ";": 0, "\t": 0 };
    let quoted = false;
    for (let i = 0; i < text.length; i++) {
      const c = text[i];
      if (c === '"') quoted = !quoted;
      else if (!quoted && (c === "\n" || c === "\r")) break;
      else if (!quoted && c in counts) counts[c]++;
    }
    return Object.keys(counts).reduce((best, d) => (counts[d] > counts[best] ? d : best), ",");
  }

  /* -> { delimiter, header: [..], rows: [[..]] } ; virgolette raddoppiate e a capo dentro le virgolette */
  function parse(input, delimiter) {
    const text = String(input).replace(/^\uFEFF/, "");
    const d = delimiter || detectDelimiter(text);
    const all = [];
    let row = [], cell = "", quoted = false;
    for (let i = 0; i < text.length; i++) {
      const c = text[i];
      if (quoted) {
        if (c === '"') { if (text[i + 1] === '"') { cell += '"'; i++; } else quoted = false; }
        else cell += c;
      } else if (c === '"' && cell.trim() === "") { quoted = true; cell = ""; }
      else if (c === d) { row.push(cell); cell = ""; }
      else if (c === "\n" || c === "\r") {
        if (c === "\r" && text[i + 1] === "\n") i++;
        row.push(cell); all.push(row); row = []; cell = "";
      } else cell += c;
    }
    if (cell !== "" || row.length) { row.push(cell); all.push(row); }
    const rows = all.filter((r) => r.some((x) => x.trim() !== ""));
    return { delimiter: d, header: (rows.shift() || []).map((x) => x.trim()), rows };
  }

  const MONTHS = { gen: 1, jan: 1, feb: 2, mar: 3, apr: 4, mag: 5, may: 5, giu: 6, jun: 6, lug: 7, jul: 7,
    ago: 8, aug: 8, set: 9, sep: 9, ott: 10, oct: 10, nov: 11, dic: 12, dec: 12 };

  function iso(y, m, d) {
    if (y < 100) y += 2000;
    const t = new Date(Date.UTC(y, m - 1, d));
    if (y < 1990 || t.getUTCFullYear() !== y || t.getUTCMonth() !== m - 1 || t.getUTCDate() !== d) return null;
    return t.toISOString().slice(0, 10);
  }

  /* date ISO, italiane (gg/mm/aaaa, «24 dic 2026») e inglesi («Dec 24, 2026») -> "aaaa-mm-gg" o null */
  function parseDate(input) {
    const s = String(input || "").trim().toLowerCase();
    let m = s.match(/^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})/);
    if (m) return iso(+m[1], +m[2], +m[3]);
    m = s.match(/^(\d{1,2})[-/.](\d{1,2})[-/.](\d{2}|\d{4})(?!\d)/);
    if (m) {
      let day = +m[1], month = +m[2];
      if (month > 12 && day <= 12) [day, month] = [month, day];      // formato americano mm/gg
      return iso(+m[3], month, day);
    }
    m = s.match(/(\d{1,2})[\s-]+([a-z]{3})[a-z]*\.?[\s,-]+(\d{4})/);
    if (m && MONTHS[m[2]]) return iso(+m[3], MONTHS[m[2]], +m[1]);
    m = s.match(/([a-z]{3})[a-z]*\.?\s+(\d{1,2}),?\s+(\d{4})/);
    if (m && MONTHS[m[1]]) return iso(+m[3], MONTHS[m[1]], +m[2]);
    return null;
  }

  const SYNONYMS = {
    data: ["data", "date", "giorno", "published", "pubblicato", "time", "datetime"],
    titolo: ["titolo", "title", "headline", "notizia"],
    ticker: ["ticker", "symbol", "simbolo", "codice"],
    societa: ["società", "societa", "nome società", "company", "nome", "name", "azienda"],
    fonte: ["fonte", "source", "provider", "publisher", "editore"],
    link: ["link", "url", "indirizzo"],
    testo: ["testo", "text", "summary", "sommario", "descrizione", "content", "body"],
  };

  /* proposta di mappatura: campo -> nome della colonna ("" = non usata). `saved` = scelta precedente */
  function guessMapping(header, saved) {
    const low = header.map((h) => h.trim().toLowerCase());
    const out = {}, used = new Set();
    for (const [f] of FIELDS) {
      let i = saved && saved[f] ? header.indexOf(saved[f]) : -1;
      if (i < 0) i = low.findIndex((h, k) => !used.has(k) && SYNONYMS[f].includes(h));
      out[f] = i >= 0 ? header[i] : "";
      if (i >= 0) used.add(i);
    }
    return out;
  }

  const norm = (s) => String(s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const SUFFIXES = new Set(["inc", "incorporated", "corp", "corporation", "co", "company", "spa", "plc", "ag", "se", "sa", "nv",
    "ltd", "limited", "holdings", "holding", "group", "gruppo", "the", "class", "a", "s", "p", "n", "v"]);
  function normName(s) {
    const words = norm(s).replace(/[^a-z0-9]+/g, " ").trim().split(" ").filter(Boolean);
    while (words.length > 1 && SUFFIXES.has(words[words.length - 1])) words.pop();
    if (words.length > 1 && words[0] === "the") words.shift();
    return words.join(" ");
  }

  function hash(s) {                       // FNV-1a, due semi: id stabile per la deduplica
    let a = 0x811c9dc5, b = 0x01000193;
    for (let i = 0; i < s.length; i++) {
      a = Math.imul(a ^ s.charCodeAt(i), 0x01000193);
      b = Math.imul(b ^ s.charCodeAt(i), 0x85ebca6b);
    }
    return (a >>> 0).toString(36) + (b >>> 0).toString(36);
  }
  const newsId = (date, title) => "n_" + hash(date + "|" + norm(title).replace(/\s+/g, " ").trim());
  const safeLink = (u) => (/^https?:\/\/[^\s]+$/i.test(String(u || "").trim()) ? String(u).trim() : "");

  /* righe + mappatura -> notizie deduplicate per data+titolo */
  function toNews(parsed, mapping, now) {
    const idx = {};
    for (const [f] of FIELDS) idx[f] = mapping[f] ? parsed.header.indexOf(mapping[f]) : -1;
    const map = new Map();
    let skipped = 0, duplicates = 0;
    for (const row of parsed.rows) {
      const get = (f) => (idx[f] >= 0 ? String(row[idx[f]] || "").trim() : "");
      const data = parseDate(get("data")), titolo = get("titolo").slice(0, 300);
      if (!data || !titolo) { skipped++; continue; }
      const id = newsId(data, titolo);
      const old = map.get(id);
      if (old) {
        duplicates++;
        const t = get("ticker");
        if (t && !old.ticker.split(/,\s*/).includes(t)) old.ticker = old.ticker ? old.ticker + ", " + t : t;
        continue;
      }
      map.set(id, { id, updated_at: now, data, titolo, ticker: get("ticker").slice(0, 100), societa: get("societa").slice(0, 100),
        fonte: get("fonte").slice(0, 100), link: safeLink(get("link")), testo: get("testo").slice(0, MAX_TEXT) });
    }
    return { items: [...map.values()], skipped, duplicates };
  }

  const dayDiff = (a, b) => Math.round((Date.parse(a) - Date.parse(b)) / 864e5);

  function tickerMatches(field, ticker) {
    const full = String(ticker || "").toUpperCase();
    const base = full.replace(/\.[A-Z]{1,3}$/, "");
    return String(field || "").toUpperCase().split(/[,;|\s]+/).filter(Boolean).some((t) => {
      const sym = t.includes(":") ? t.split(":").pop() : t;
      return sym === full || sym === base || (sym.padStart(4, "0") === base && /\.HK$/.test(full));
    });
  }

  /* notizie di un titolo entro ±days dalla data del catalizzatore. Per ticker; se la notizia non ha
     ticker, per nome della società normalizzato. */
  function matchNews(news, target, days = 3) {
    if (!target || !target.date) return [];
    const name = normName(target.name);
    return (news || []).filter((n) => {
      if (!n || n.deleted || !n.data || Math.abs(dayDiff(n.data, target.date)) > days) return false;
      if (n.ticker) return tickerMatches(n.ticker, target.ticker);
      return !!name && normName(n.societa) === name;
    }).sort((a, b) => b.data.localeCompare(a.data));
  }

  /* byte del file -> testo (UTF-8, UTF-16 o Windows-1252) */
  function decode(bytes) {
    const b = new Uint8Array(bytes);
    if (b[0] === 0x50 && b[1] === 0x4b) throw new Error("Questo è un file Excel (XLSX): aprilo e salvalo come CSV, poi importa il CSV.");
    if (b[0] === 0xd0 && b[1] === 0xcf) throw new Error("Questo è un file Excel (XLS): salvalo come CSV, poi importa il CSV.");
    if (b[0] === 0xff && b[1] === 0xfe) return new TextDecoder("utf-16le").decode(b);
    if (b[0] === 0xfe && b[1] === 0xff) return new TextDecoder("utf-16be").decode(b);
    try { return new TextDecoder("utf-8", { fatal: true }).decode(b); }
    catch (_) { return new TextDecoder("windows-1252").decode(b); }
  }

  return { FIELDS, detectDelimiter, parse, parseDate, guessMapping, normName, newsId, safeLink, toNews, matchNews, decode };
})();

if (typeof module !== "undefined" && module.exports) module.exports = Csv;
