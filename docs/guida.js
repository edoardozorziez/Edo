"use strict";
/* Guida: riempie gli elementi data-soglia* con le soglie effettive lette da data/settings.json
   (scritto da scan.py a partire da config/settings.yaml). Solo textContent, nessun innerHTML. */
(function () {
  const nf = new Intl.NumberFormat("it-IT", { maximumFractionDigits: 4 });
  const fmt = (v) => {
    if (typeof v === "number") return nf.format(v);
    if (Array.isArray(v)) return v.map(fmt).join(v.every((x) => typeof x === "number") ? "–" : ", ");
    return String(v);
  };
  const get = (obj, path) => path.split(".").reduce((o, k) => (o === undefined || o === null ? undefined : o[k]), obj);

  function fill(cfg) {
    for (const el of document.querySelectorAll("[data-soglia]")) {
      const key = el.getAttribute("data-soglia");
      const v = get(cfg, key);
      if (v !== undefined) el.textContent = fmt(v);
    }
    for (const el of document.querySelectorAll("[data-soglia-inv]")) {
      const v = get(cfg, el.getAttribute("data-soglia-inv"));
      if (typeof v === "number") el.textContent = fmt(Math.round((1 - v) * 1e6) / 1e6);
    }
    for (const el of document.querySelectorAll("[data-soglia-pct]")) {
      const v = get(cfg, el.getAttribute("data-soglia-pct"));
      if (typeof v === "number") el.textContent = fmt(Math.round(v * 1e8) / 1e6);
    }
  }

  fetch("data/settings.json", { cache: "no-cache" })
    .then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); })
    .then(fill)
    .catch(() => { document.getElementById("settings-status").hidden = false; });
})();
