import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const Csv = require("../../docs/csv.js");

test("parser: virgolette, separatori dentro il testo, a capo, BOM, CRLF", () => {
  const p = Csv.parse('\uFEFFData,Titolo,Testo\r\n24/12/2026,"Eni, ""record""; bene","riga 1\nriga 2"\r\n\r\n');
  assert.equal(p.delimiter, ",");
  assert.deepEqual(p.header, ["Data", "Titolo", "Testo"]);
  assert.deepEqual(p.rows, [["24/12/2026", 'Eni, "record"; bene', "riga 1\nriga 2"]]);
  const q = Csv.parse('Data;Titolo\n2026-12-24;Uno, due, tre');
  assert.equal(q.delimiter, ";");
  assert.equal(q.rows[0][1], "Uno, due, tre");
});

test("date italiane, ISO e inglesi", () => {
  for (const [s, exp] of [["2026-12-24", "2026-12-24"], ["2026-12-24T10:00:00Z", "2026-12-24"], ["24/12/2026", "2026-12-24"],
    ["24.12.26", "2026-12-24"], ["03/04/2026", "2026-04-03"], ["12/24/2026", "2026-12-24"], ["24 dic 2026", "2026-12-24"],
    ["24 dicembre 2026", "2026-12-24"], ["Dec 24, 2026 10:30AM", "2026-12-24"], ["31/02/2026", null], ["2 ore fa", null], ["", null]])
    assert.equal(Csv.parseDate(s), exp, s);
});

test("mappatura proposta e ricordata", () => {
  const header = ["Date", "Headline", "Symbol", "Source", "URL", "Altro"];
  const m = Csv.guessMapping(header);
  assert.deepEqual([m.data, m.titolo, m.ticker, m.fonte, m.link, m.testo], ["Date", "Headline", "Symbol", "Source", "URL", ""]);
  assert.equal(Csv.guessMapping(header, { testo: "Altro" }).testo, "Altro");
  assert.equal(Csv.guessMapping(header, { testo: "Sparita" }).testo, "");
});

test("toNews: deduplica per data+titolo, righe incomplete, link non sicuri scartati", () => {
  const p = Csv.parse("data;titolo;ticker;link\n24/12/2026;Utili record;ENI.MI;javascript:alert(1)\n24/12/2026;  utili   RECORD ;ENI;\n;senza data;X;\n23/12/2026;Altro;AAA;https://it.investing.com/n/1");
  const r = Csv.toNews(p, Csv.guessMapping(p.header), "2026-12-25T00:00:00Z");
  assert.equal(r.items.length, 2);
  assert.equal(r.skipped, 1);
  assert.equal(r.duplicates, 1);
  assert.equal(r.items[0].link, "");
  assert.equal(r.items[0].ticker, "ENI.MI, ENI");
  assert.equal(r.items[1].link, "https://it.investing.com/n/1");
  assert.equal(r.items[0].id, Csv.newsId("2026-12-24", "Utili record"));
});

test("abbinamento per ticker o nome, entro ±3 giorni", () => {
  const news = [
    { id: "1", data: "2026-12-21", ticker: "ENI", titolo: "a" },
    { id: "2", data: "2026-12-28", ticker: "ENI.MI", titolo: "fuori" },
    { id: "3", data: "2026-12-24", ticker: "", societa: "Eni S.p.A.", titolo: "per nome" },
    { id: "4", data: "2026-12-24", ticker: "ENEL", societa: "Eni", titolo: "ticker diverso" },
    { id: "5", data: "2026-12-24", ticker: "HKEX:700", titolo: "hk" },
  ];
  assert.deepEqual(Csv.matchNews(news, { ticker: "ENI.MI", name: "Eni", date: "2026-12-24" }).map((n) => n.id), ["3", "1"]);
  assert.deepEqual(Csv.matchNews(news, { ticker: "0700.HK", name: "Tencent", date: "2026-12-24" }).map((n) => n.id), ["5"]);
  assert.deepEqual(Csv.matchNews(news, { ticker: "ENI.MI", name: "Eni" }), []);
});

test("decodifica: XLSX rifiutato con istruzioni, Windows-1252 accettato", () => {
  assert.throws(() => Csv.decode(new Uint8Array([0x50, 0x4b, 3, 4])), /CSV/);
  assert.equal(Csv.decode(new Uint8Array([0x70, 0x69, 0xf9])), "più");
  assert.equal(Csv.decode(new TextEncoder().encode("più")), "più");
});
