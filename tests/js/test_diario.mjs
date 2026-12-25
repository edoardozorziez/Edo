// store.js, github.js (client simulato), diario.js
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const Store = require("../../docs/store.js");
const GitHubClient = require("../../docs/github.js");
const Diario = require("../../docs/diario.js");

const item = (id, updated_at, extra = {}) => ({ id, updated_at, ...extra });
const T1 = "2026-12-20T10:00:00Z", T2 = "2026-12-21T10:00:00Z", T3 = "2026-12-22T10:00:00Z";
const TOKEN = "github_pat_SEGRETO123";

/* finto GitHub: repository in memoria con sha, errori programmabili */
function fakeGitHub({ isPrivate = true, files = {}, token = TOKEN, beforePut } = {}) {
  const gh = { files: new Map(), calls: [], puts: 0, sha: 0, down: false };
  for (const [k, v] of Object.entries(files)) gh.files.set(k, { text: v, sha: "s" + ++gh.sha });
  gh.write = (path, text) => gh.files.set(path, { text, sha: "s" + ++gh.sha });
  const res = (status, body) => ({ ok: status < 300, status, json: async () => body, headers: { get: () => null } });
  gh.fetch = async (url, opts) => {
    if (gh.down) throw new TypeError("offline");
    gh.calls.push({ url, opts });
    if (opts.headers.Authorization !== "Bearer " + token) return res(401, {});
    const m = url.match(/^https:\/\/api\.github\.com\/repos\/me\/diario(?:\/(.*))?$/);
    if (!m) return res(404, {});
    if (!m[1]) return res(200, { private: isPrivate, full_name: "me/diario", permissions: { push: true } });
    const path = m[1].replace("contents/", "");
    const f = gh.files.get(path);
    if (opts.method === "PUT") {
      gh.puts++;
      if (beforePut) beforePut(gh, path);
      const cur = gh.files.get(path), body = JSON.parse(opts.body);
      if (cur ? body.sha !== cur.sha : body.sha) return res(cur && !body.sha ? 422 : 409, {});
      gh.write(path, Store.b64decode(body.content));
      return res(200, { content: { sha: "s" + gh.sha } });
    }
    return f ? res(200, { sha: f.sha, encoding: "base64", content: Store.b64encode(f.text).replace(/(.{60})/g, "$1\n") }) : res(404, {});
  };
  gh.json = (p) => JSON.parse(gh.files.get(p).text);
  return gh;
}
const clientFor = (gh, token = TOKEN) => GitHubClient.create({ owner: "me", repo: "diario", token, fetchImpl: gh.fetch });
const memory = () => { const m = new Map(); return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k), map: m }; };

test("base64 UTF-8: lettere accentate, euro, emoji e testi lunghi", () => {
  const s = "Perché? È già così: 5 € — ✓ 🚀 ".repeat(3000);
  assert.equal(Store.b64decode(Store.b64encode(s)), s);
  assert.equal(Store.b64encode("è"), Buffer.from("è", "utf8").toString("base64"));
});

test("parseDoc / serializeDoc: vuoto ok, contenuto estraneo mai accettato", () => {
  assert.deepEqual(Store.parseDoc(null), { version: 1, items: [] });
  assert.deepEqual(Store.parseDoc('{"version":1}').items, []);
  assert.throws(() => Store.parseDoc("{rotto"), /JSON non valido/);
  assert.throws(() => Store.parseDoc("[1]"), /formato inatteso/);
  assert.throws(() => Store.parseDoc('{"items":{}}'), /items/);
  assert.throws(() => Store.parseDoc('{"version":2,"items":[]}'), /più nuova/);
  assert.match(Store.serializeDoc(Store.emptyDoc()), /\n  "items": \[\]\n\}\n$/);
});

test("mergeItems: vince updated_at più recente, il diario della scheda si somma", () => {
  const a = [item("1", T2, { v: "a", log: [{ ts: T1, testo: "x" }] }), item("2", T1, { v: "vecchio" })];
  const b = [item("1", T1, { v: "b", log: [{ ts: T2, testo: "y" }] }), item("2", T3, { v: "nuovo" }), item("3", T1)];
  const m = Object.fromEntries(Store.mergeItems(a, b).map((x) => [x.id, x]));
  assert.equal(m["1"].v, "a");
  assert.deepEqual(m["1"].log.map((e) => e.testo), ["x", "y"]);
  assert.equal(m["2"].v, "nuovo");
  assert.ok(m["3"]);
});

test("cancellazione: la lapide più recente vince e non ricompare", () => {
  const m = Store.mergeItems([item("1", T1, { v: 1, log: [{ ts: T1, testo: "x" }] })], [item("1", T2, { deleted: true })]);
  assert.deepEqual(Store.live(m), []);
});

test("coda: compatta per elemento e toglie solo ciò che è stato salvato", () => {
  let q = Store.enqueue([], "watchlist", item("1", T1, { v: 1 }));
  q = Store.enqueue(q, "watchlist", item("1", T2, { v: 2 }));
  q = Store.enqueue(q, "miglioramenti", item("1", T1));
  assert.equal(q.length, 2);
  const sent = Store.pendingItems(q, "watchlist");
  const later = Store.enqueue(q, "watchlist", item("1", T3, { v: 3 }));
  assert.equal(Store.ack(later, "watchlist", sent).length, 2);      // modificato nel frattempo: resta
  assert.equal(Store.ack(q, "watchlist", sent).length, 1);
  assert.throws(() => Store.enqueue([], "altro", item("1", T1)));
  assert.throws(() => Store.enqueue([], "watchlist", {}));
});

test("client: intestazioni, token mai nell'URL, 404 -> null", async () => {
  const gh = fakeGitHub();
  const c = clientFor(gh);
  await c.checkRepo();
  assert.equal(await c.getFile("watchlist.json"), null);
  for (const { url, opts } of gh.calls) {
    assert.ok(url.startsWith("https://api.github.com/repos/me/diario"));
    assert.ok(!url.includes(TOKEN));
    assert.equal(opts.headers.Authorization, "Bearer " + TOKEN);
    assert.equal(opts.headers.Accept, "application/vnd.github+json");
    assert.equal(opts.headers["X-GitHub-Api-Version"], "2022-11-28");
    assert.equal(opts.cache, "no-store");
  }
});

test("client: 401, 403, repo pubblico, rete, nomi non validi", async () => {
  await assert.rejects(clientFor(fakeGitHub(), "sbagliato").checkRepo(), (e) => e.kind === "auth" && /401/.test(e.message) && !e.message.includes("sbagliato"));
  const forbidden = GitHubClient.create({ owner: "me", repo: "diario", token: "t", fetchImpl: async () => ({ ok: false, status: 403, headers: { get: () => null } }) });
  await assert.rejects(forbidden.checkRepo(), (e) => e.kind === "forbidden");
  await assert.rejects(clientFor(fakeGitHub({ isPrivate: false })).checkRepo(), (e) => e.kind === "public" && /PUBBLICO/.test(e.message));
  const gh = fakeGitHub(); gh.down = true;
  await assert.rejects(clientFor(gh).checkRepo(), (e) => e.kind === "network");
  assert.throws(() => GitHubClient.create({ owner: "a/b", repo: "x", token: "t" }));
  assert.throws(() => GitHubClient.create({ owner: "a", repo: "..", token: "t" }));
  assert.throws(() => GitHubClient.create({ owner: "a", repo: "x", token: "con spazio" }));
});

test("syncFile: file mancante -> creato, con accenti", async () => {
  const gh = fakeGitHub();
  const r = await Store.syncFile(clientFor(gh), "watchlist", [item("w1", T1, { perche: "Perché sì: è forte" })]);
  assert.equal(r.written, true);
  assert.equal(gh.json("watchlist.json").version, 1);
  assert.equal(gh.json("watchlist.json").items[0].perche, "Perché sì: è forte");
});

test("syncFile: conflitto 409 -> rilegge, fonde per id e riprova", async () => {
  let once = true;
  const gh = fakeGitHub({ files: { "watchlist.json": Store.serializeDoc({ version: 1, items: [item("a", T1, { v: "remoto" })] }) },
    beforePut: (g, path) => {
      if (!once) return;
      once = false;                                  // un altro dispositivo scrive fra la lettura e la scrittura
      g.write(path, Store.serializeDoc({ version: 1, items: [item("a", T3, { v: "altro" }), item("b", T2)] }));
    } });
  const r = await Store.syncFile(clientFor(gh), "watchlist", [item("a", T2, { v: "mio" }), item("c", T2)]);
  assert.equal(r.attempts, 2);
  const items = gh.json("watchlist.json").items;
  assert.deepEqual(items.map((x) => x.id), ["a", "b", "c"]);
  assert.equal(items[0].v, "altro");                 // più recente
});

test("syncFile: dopo 3 nuovi tentativi il conflitto viene segnalato", async () => {
  const gh = fakeGitHub({ files: { "watchlist.json": '{"version":1,"items":[]}' }, beforePut: (g, p) => g.write(p, '{"version":1,"items":[]}') });
  await assert.rejects(Store.syncFile(clientFor(gh), "watchlist", [item("a", T1)]), (e) => e.kind === "conflict");
  assert.equal(gh.puts, 4);
});

test("syncFile: senza modifiche non scrive; file corrotto non viene sovrascritto", async () => {
  const gh = fakeGitHub({ files: { "watchlist.json": "non è json" } });
  await assert.rejects(Store.syncFile(clientFor(gh), "watchlist", [item("a", T1)]), /JSON/);
  assert.equal(gh.puts, 0);
  const ok = fakeGitHub();
  assert.equal((await Store.syncFile(clientFor(ok), "notizie", [])).written, false);
  assert.equal(ok.puts, 0);
});

test("Diario: coda offline, poi sincronizzazione; il token sta solo nella sua chiave", async () => {
  const gh = fakeGitHub(), storage = memory();
  const d = Diario.create({ storage, fetchImpl: gh.fetch });
  d.save("watchlist", item("w1", T1, { ticker: "ENI.MI" }));
  assert.equal(d.connected(), false);
  assert.match(d.syncState().testo, /non collegato · 1 modifica/);
  await d.connect({ owner: "me", repo: "diario", tok: TOKEN });
  gh.down = true;
  assert.equal(await d.sync(), false);
  assert.equal(d.syncState().cls, "err");
  assert.equal(d.queue().length, 1);                 // resta in coda
  gh.down = false;
  assert.equal(await d.sync(), true);
  assert.equal(d.queue().length, 0);
  assert.equal(d.items("watchlist")[0].ticker, "ENI.MI");
  assert.equal(d.syncState().cls, "ok");
  for (const [k, v] of storage.map) assert.equal(v.includes(TOKEN), k === Diario.KEYS.token, k);
  d.disconnect();
  assert.equal(storage.getItem(Diario.KEYS.token), null);
  assert.equal(d.items("watchlist").length, 1);
});

test("Diario: repository pubblico -> non salva il token e non scrive nulla", async () => {
  const gh = fakeGitHub({ isPrivate: false }), storage = memory();
  const d = Diario.create({ storage, fetchImpl: gh.fetch });
  d.save("watchlist", item("w1", T1));
  await assert.rejects(d.connect({ owner: "me", repo: "diario", tok: TOKEN }), (e) => e.kind === "public");
  assert.equal(d.connected(), false);
  storage.setItem(Diario.KEYS.token, TOKEN);                   // reso pubblico dopo il collegamento
  storage.setItem(Diario.KEYS.conn, JSON.stringify({ owner: "me", repo: "diario" }));
  assert.equal(await d.sync(), false);
  assert.equal(gh.puts, 0);
  assert.equal(d.queue().length, 1);
});

test("Diario: modifica fatta durante la sincronizzazione non si perde", async () => {
  const storage = memory();
  let d, once = true;
  const gh = fakeGitHub({ beforePut: () => { if (once) { once = false; d.save("watchlist", item("w1", T3, { v: 2 })); } } });
  d = Diario.create({ storage, fetchImpl: gh.fetch });
  await d.connect({ owner: "me", repo: "diario", tok: TOKEN });
  d.save("watchlist", item("w1", T1, { v: 1 }));
  await d.sync();
  assert.equal(gh.json("watchlist.json").items[0].v, 2);
  assert.equal(d.queue().length, 0);
});
