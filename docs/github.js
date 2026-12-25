"use strict";
/* Client minimo della GitHub REST API (Contents API) per il repository privato del diario.
   Separato da store.js e sostituibile nei test (si inietta `fetchImpl`).
   Sicurezza: il token viaggia SOLO nell'intestazione Authorization verso https://api.github.com;
   non entra mai in URL, messaggi di errore o log. Prima di leggere o scrivere si controlla che il
   repository sia privato. */
const GitHubClient = (() => {
  const API = "https://api.github.com";
  const NAME = /^[A-Za-z0-9._-]+$/;
  const S = typeof module !== "undefined" && module.exports ? require("./store.js") : Store;

  class GitHubError extends Error {
    constructor(kind, message, status) { super(message); this.name = "GitHubError"; this.kind = kind; this.status = status || 0; }
  }

  const MESSAGES = {
    auth: "Token non valido o scaduto (401). Creane uno nuovo su GitHub e inseriscilo nelle impostazioni.",
    forbidden: "Accesso negato (403): il token non ha il permesso «Contents: Read and write» su questo repository.",
    notfound: "Repository non trovato (404): controlla proprietario e nome, e che il token sia abilitato per quel repository.",
    ratelimit: "Troppe richieste a GitHub: riprova fra qualche minuto.",
    network: "Rete non disponibile: le modifiche restano salvate su questo dispositivo e verranno inviate più tardi.",
    public: "ATTENZIONE: questo repository è PUBBLICO. Le tue note sarebbero visibili a chiunque: non scrivo nulla. Rendilo privato su GitHub (Settings → Danger Zone → Change visibility).",
  };

  function create({ owner, repo, token, fetchImpl }) {
    if (!NAME.test(owner || "") || !NAME.test(repo || "") || /^\.+$/.test(owner) || /^\.+$/.test(repo))
      throw new GitHubError("config", "Proprietario o nome del repository non validi.");
    if (!token || /[^\x21-\x7e]/.test(token)) throw new GitHubError("auth", "Token mancante o con caratteri non validi.");
    const doFetch = fetchImpl || ((...a) => fetch(...a));
    const base = `${API}/repos/${owner}/${repo}`;

    async function call(url, options = {}) {
      let r;
      try {
        r = await doFetch(url, {
          method: options.method || "GET",
          cache: "no-store",
          referrerPolicy: "no-referrer",
          headers: {
            Authorization: "Bearer " + token,
            Accept: "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            ...(options.body ? { "Content-Type": "application/json" } : {}),
          },
          body: options.body ? JSON.stringify(options.body) : undefined,
        });
      } catch (_) {
        throw new GitHubError("network", MESSAGES.network);
      }
      if (r.ok) return r.json();
      const s = r.status;
      if (s === 401) throw new GitHubError("auth", MESSAGES.auth, s);
      if (s === 429 || (s === 403 && r.headers && r.headers.get("x-ratelimit-remaining") === "0"))
        throw new GitHubError("ratelimit", MESSAGES.ratelimit, s);
      if (s === 403) throw new GitHubError("forbidden", MESSAGES.forbidden, s);
      if (s === 404) throw new GitHubError("notfound", MESSAGES.notfound, s);
      if (s === 409 || s === 422) throw new GitHubError("conflict", "Il file è stato modificato altrove (" + s + ").", s);
      throw new GitHubError("http", "Errore di GitHub (" + s + "). Riprova più tardi.", s);
    }

    async function checkRepo() {
      const d = await call(base);
      if (d.private !== true) throw new GitHubError("public", MESSAGES.public);
      return { private: true, fullName: d.full_name, canPush: d.permissions ? d.permissions.push !== false : true };
    }

    /* file assente -> null (verrà creato alla prima scrittura) */
    async function getFile(path) {
      let d;
      try { d = await call(`${base}/contents/${encodeURIComponent(path)}`); }
      catch (e) { if (e.kind === "notfound") return null; throw e; }
      let content = d.content;
      if (d.encoding !== "base64") {       // oltre 1 MB la Contents API non include il testo
        content = (await call(`${base}/git/blobs/${encodeURIComponent(d.sha)}`)).content;
      }
      return { text: S.b64decode(content || ""), sha: d.sha };
    }

    async function putFile(path, text, sha, message) {
      const body = { message, content: S.b64encode(text) };
      if (sha) body.sha = sha;
      const d = await call(`${base}/contents/${encodeURIComponent(path)}`, { method: "PUT", body });
      return { sha: d.content && d.content.sha };
    }

    return { checkRepo, getFile, putFile };
  }

  return { create, GitHubError, MESSAGES };
})();

if (typeof module !== "undefined" && module.exports) module.exports = GitHubClient;
