"use strict";
const $ = (id) => document.getElementById(id);
const icons = {
  plane: "M2 10 22 2l-8 20-4-8-8-4Zm8 4L22 2M10 14v6l2.8-2.8",
  plus: "M12 5v14M5 12h14",
  book: "M12 6C8 3 5 4 2 5v15c3-1 6-2 10 1 4-3 7-2 10-1V5c-3-1-6-2-10 1Zm0 0v15",
  trash: "M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7",
  gear: "M10 2h4l.7 2.6 2.2 1.3 2.6-.6 2 3.4-1.9 2v2.6l1.9 2-2 3.4-2.6-.6-2.2 1.3L14 22h-4l-.7-2.6-2.2-1.3-2.6.6-2-3.4 1.9-2v-2.6l-1.9-2 2-3.4 2.6.6 2.2-1.3L10 2ZM15.3 12a3.3 3.3 0 1 1-6.6 0 3.3 3.3 0 0 1 6.6 0",
  panel: "M4 4h16q2 0 2 2v12q0 2-2 2H4q-2 0-2-2V6q0-2 2-2ZM9 4v16",
  help: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM9 9a3 3 0 1 1 4.5 2.6Q12 12.5 12 14m0 3v.2",
  globe: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM2 12h20M12 2q-8 10 0 20 8-10 0-20Z",
  down: "m6 9 6 6 6-6",
  arrow: "M4 12h16m-7-7 7 7-7 7",
  back: "M20 12H4m7-7-7 7 7 7",
  refresh: "M20 10a8 8 0 0 0-14-4L3 9m0-5v5h5m-4 5a8 8 0 0 0 14 4l3-3m0 5v-5h-5",
  copy: "M9 9h12v12H9ZM5 15H3V3h12v2",
  download: "M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5",
  close: "M5 5l14 14M19 5 5 19",
  diagonal: "M5 19 19 5M6 5h13v13",
  chip: "M5 5h14v14H5ZM9 9h6v6H9ZM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3",
  leaf: "M20 3C17 6 8 3 5 10c-4 9 9 13 13 6 2-4 1-8 2-13ZM3 21l11-11",
  chart: "M3 3v18h18M7 16l5-6 3 2 6-8m-5 0h5v5",
};
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const path = document.createElementNS(svg.namespaceURI, "path");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  path.setAttribute("d", icons[name]);
  svg.append(path);
  return svg;
}
document.querySelectorAll("[data-icon]").forEach((i) => i.replaceWith(icon(i.dataset.icon)));
function el(tag, text) {
  const item = document.createElement(tag);
  item.textContent = text;
  return item;
}

const groups = [
  [
    "chip",
    "Technologie",
    "Comment l’IA transforme-t-elle la recherche scientifique ?",
    "Quelles sont les limites actuelles de l’informatique quantique ?",
    "Comment les villes utilisent-elles les jumeaux numériques ?",
  ],
  [
    "leaf",
    "Environnement",
    "Quel est l’impact des forêts urbaines sur les îlots de chaleur ?",
    "Comment restaurer les récifs coralliens dégradés ?",
    "Quelles cultures résistent le mieux à la sécheresse ?",
  ],
  [
    "chart",
    "Économie",
    "Quels facteurs expliquent l’essor de l’économie circulaire ?",
    "Comment le télétravail influence-t-il les commerces de proximité ?",
    "Quels effets le tourisme a-t-il sur l’emploi saisonnier ?",
  ],
];
let ideaIndex = 0;
function suggestions() {
  $("ideas").replaceChildren();
  for (const [symbol, title, ...questions] of groups) {
    const button = el("button", "");
    const tag = el("span", title);
    tag.prepend(icon(symbol));
    const question = questions[ideaIndex];
    button.append(tag, icon("diagonal"), el("p", question));
    button.onclick = () => {
      $("query").value = question;
      $("query").focus();
      $("error").hidden = true;
    };
    $("ideas").append(button);
  }
}
$("shuffle").onclick = () => {
  ideaIndex = (ideaIndex + 1) % 3;
  suggestions();
};
suggestions();

const mobile = matchMedia("(max-width: 820px)");
function sidebar(open) {
  document.body.classList.toggle("menu-open", open);
  $("menu").setAttribute("aria-expanded", String(open));
  $("shade").hidden = !mobile.matches || !open;
  $("sidebar").inert = !open;
}
mobile.onchange = () => sidebar(!mobile.matches);
sidebar(!mobile.matches);
$("menu").onclick = () => sidebar($("sidebar").inert);
$("shade").onclick = () => sidebar(false);
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && mobile.matches && !$("dialog").open) sidebar(false);
});

let missing = null;
async function status() {
  try {
    const response = await fetch("/api/status");
    if (!response.ok) throw new Error();
    missing = (await response.json()).missing;
  } catch {
    missing = null;
  }
  const ready = missing?.length === 0;
  $("instructions").hidden = ready;
  $("status").classList.toggle("ready", ready);
  $("status").querySelector("b").textContent = !missing
    ? "Hors ligne"
    : ready
      ? "API configurées"
      : "API à configurer";
  $("keys").replaceChildren();
  for (const key of ["GEMINI_API_KEY", "TAVILY_API_KEY"]) {
    const row = el("div", key);
    row.append(el("b", !missing ? "Hors ligne" : missing.includes(key) ? "Manquante" : "Configurée"));
    $("keys").append(row);
  }
}
status();
function dialog(id) {
  for (const page of ["config", "help", "confirm"]) $(page).hidden = page !== id;
  if (id === "config") status();
  $("dialog").showModal();
}
$("settings").onclick = $("status").onclick = () => dialog("config");
$("guide").onclick = () => dialog("help");
$("clear").onclick = () => dialog("confirm");

let recent = [];
try {
  const saved = JSON.parse(sessionStorage.getItem("reports") || "[]");
  if (Array.isArray(saved)) {
    recent = saved
      .filter(
        (entry) =>
          typeof entry?.query === "string" &&
          typeof entry.report === "string" &&
          Array.isArray(entry.sources) &&
          entry.sources.every((source) => typeof source?.url === "string") &&
          Array.isArray(entry.unsupported),
      )
      .slice(0, 10);
  }
} catch {
  /* Private browsing. */
}
function historyList() {
  $("clear").hidden = !recent.length;
  $("history").replaceChildren();
  if (!recent.length) $("history").append(el("p", "Vos recherches apparaîtront ici."));
  for (const entry of recent) {
    const button = el("button", entry.query);
    button.title = entry.query;
    button.onclick = () => showResult(entry);
    $("history").append(button);
  }
  try {
    if (!recent.length) sessionStorage.removeItem("reports");
    else sessionStorage.setItem("reports", JSON.stringify(recent));
  } catch {
    /* Memory only. */
  }
}
historyList();
$("erase").onclick = () => {
  recent = [];
  historyList();
  $("dialog").close();
};

function view(id) {
  $("preview").disabled = id === "progress";
  for (const page of ["home", "progress", "result"]) $(page).hidden = page !== id;
  for (const button of $("sidebar").querySelectorAll("button:not(#settings)"))
    button.disabled = id === "progress";
  if (mobile.matches) sidebar(false);
  window.scrollTo(0, 0);
}
$("new").onclick = () => {
  $("query").value = "";
  $("error").hidden = true;
  view("home");
  $("query").focus();
};
$("back").onclick = () => view("home");

function tab(id) {
  for (const button of document.querySelectorAll("[data-pane]")) {
    const active = button.dataset.pane === id;
    button.setAttribute("aria-pressed", String(active));
    $(button.dataset.pane).hidden = !active;
  }
}
document.querySelectorAll("[data-pane]").forEach((b) => (b.onclick = () => tab(b.dataset.pane)));

function sourceLink(source) {
  const title = "[" + source.reference + "] " + source.title;
  try {
    const url = new URL(source.url);
    if (["https:", "http:"].includes(url.protocol)) {
      const link = el("a", title);
      link.href = url.href;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.append(el("small", url.hostname));
      return link;
    }
  } catch {
    /* Non-link references remain readable. */
  }
  return el("p", title);
}
function renderChecks(item) {
  const panel = $("validation");
  panel.replaceChildren(el("h2", $("verdict").textContent));
  if (item.example) {
    panel.append(el("p", "Ce rapport montre la mise en page. Aucun agent n’a vérifié son contenu."));
    return;
  }

  if (item.coverage) {
    const { topics, followup, target } = item.coverage;
    const mode = { brief: "Synthétique", standard: "Standard", deep: "Approfondi" }[item.depth];
    panel.append(el("h3", "Couverture du sujet · " + mode));
    const messages = {
      completed: "La recherche complémentaire a permis d’analyser de nouvelles pages.",
      unavailable: "La recherche complémentaire a échoué. Le rapport utilise les premiers résultats.",
      no_new_sources: "La recherche complémentaire n’a trouvé aucune nouvelle source exploitable.",
    };
    if (messages[followup]) panel.append(el("p", messages[followup]));
    panel.append(el("p", `L’analyse vise ${target} faits distincts par thème. La couverture indique si un paragraphe étayé répond à la question.`));
    const list = el("ul");
    for (const topic of topics) {
      const status = topic.covered === true ? "Réponse étayée"
        : topic.covered === false ? "Sans réponse étayée" : "Couverture non évaluée";
      const row = el("li");
      const question = el("bdi", topic.question);
      row.append(question, ` — ${topic.facts} fait${topic.facts > 1 ? "s" : ""} · ${status}`);
      list.append(row);
    }
    panel.append(list);
  }
  if (item.memory) {
    const { status, matched_reports, added_sources } = item.memory;
    const labels = {
      saved: "Rapport enregistré dans la mémoire locale.",
      skipped: "Ce rapport n’a pas été ajouté à la mémoire locale.",
      disabled: "Mémoire locale désactivée pour cette recherche.",
      unavailable: "Mémoire locale indisponible. Le rapport reste accessible ici.",
    };
    panel.append(el("p", labels[status] || ""));
    if (matched_reports) {
      const reports = matched_reports === 1
        ? "Un rapport similaire retrouvé."
        : matched_reports + " rapports similaires retrouvés.";
      const extra = added_sources === 1
        ? "Une source supplémentaire transmise à l’analyse."
        : added_sources + " sources supplémentaires transmises à l’analyse.";
      panel.append(el("p", reports + " " + extra));
    }
  }

  if (item.grounding) {
    const { kept_facts, discarded_facts, removed_attributions } = item.grounding;
    const matched = kept_facts === 1
      ? "Un fait repose sur un extrait retrouvé dans la source citée."
      : `${kept_facts} faits reposent sur des extraits retrouvés dans les sources citées.`;
    panel.append(el("p", matched));
    if (discarded_facts) {
      panel.append(el("p", discarded_facts === 1
        ? "Un fait a été écarté faute d’extrait correspondant."
        : `${discarded_facts} faits ont été écartés faute d’extrait correspondant.`));
    }
    if (removed_attributions) {
      panel.append(el("p", removed_attributions === 1
        ? "Une référence sans extrait correspondant a été retirée."
        : `${removed_attributions} références sans extrait correspondant ont été retirées.`));
    }
  }

  const count = item.checked;
  panel.append(
    el(
      "p",
      count === 1
        ? "1 paragraphe a été évalué à partir des preuves extraites."
        : count + " paragraphes ont été évalués à partir des preuves extraites.",
    ),
  );

  // Older session entries only stored a free-form, sometimes English, comment.
  // Only a successful overall verdict implies alignment for those entries.
  const aligned = item.aligned ?? (item.validated ? true : null);
  if (aligned === true) {
    panel.append(
      el("p", "Le titre et l’introduction correspondent aux sujets traités dans le rapport."),
    );
  } else if (aligned === false) {
    panel.append(
      el("blockquote", "Le titre ou l’introduction ne reflète pas fidèlement le contenu du rapport."),
    );
  } else {
    panel.append(el("p", "La cohérence du titre et de l’introduction n’a pas pu être confirmée."));
  }
  if (item.citations_ok === false)
    panel.append(
      el("blockquote", "Certaines références du texte sont introuvables dans la bibliographie."),
    );
  if (item.structure_ok === false)
    panel.append(el("blockquote", "Le rapport ne contient pas toutes les sections attendues."));

  if (item.unsupported.length) panel.append(el("h2", "Affirmations à vérifier"));
  item.unsupported.forEach((claim, index) => {
    const quote = el("blockquote", claim);
    quote.dir = "auto";
    panel.append(quote);
    if (item.reasons?.[index]) {
      const reason = el("p", item.reasons[index]);
      reason.dir = "auto";
      panel.append(reason);
    }
  });
  if (!item.validated && !item.unsupported.length)
    panel.append(el("p", "Les contrôles n’ont pas tous abouti. Consultez les sources originales."));

  if (item.scope && item.language) {
    const details = el("details", "");
    const comment = el("p", item.scope);
    comment.lang = item.language;
    comment.dir = "auto";
    details.open = item.language === "fr";
    details.append(el("summary", "Commentaire du validateur"), comment);
    panel.append(details);
  }
}

function showResult(item) {
  view("result");
  tab("report");
  $("verdict").textContent = item.example
    ? "Exemple illustratif · Sans appel aux API"
    : item.validated
      ? "Vérification réussie"
      : "Rapport à vérifier";
  const incomplete = item.coverage?.topics.some((topic) => topic.covered === false);
  if (incomplete) $("verdict").textContent += " · Couverture partielle";
  $("verdict").classList.toggle("warning", incomplete || (!item.validated && !item.example));
  $("report").replaceChildren();
  $("report").lang = item.language || "fr";
  $("report").dir = item.language === "ar" ? "rtl" : "auto";
  for (const line of item.report.split(/\r?\n/)) {
    if (!line.trim()) continue;
    const match = line.match(/^\[(\d+)\]\s/);
    const source = match && item.sources.find((s) => s.reference === Number(match[1]));
    if (source && line.endsWith(source.url)) {
      $("report").append(sourceLink(source));
      continue;
    }
    const tag = line.startsWith("# ")
      ? "h1"
      : line.startsWith("## ")
        ? "h2"
        : line.startsWith("> ")
          ? "blockquote"
          : "p";
    $("report").append(el(tag, line.replace(/^(#{1,2}|>) /, "").replaceAll("**", "")));
  }
  $("sources").replaceChildren(...item.sources.map(sourceLink));
  if (!item.sources.length) $("sources").append(el("p", "Aucune source citée."));
  renderChecks(item);
  $("download").onclick = () => {
    const link = el("a", "");
    link.href = URL.createObjectURL(new Blob([item.report], { type: "text/markdown;charset=utf-8" }));
    link.download = item.example ? "exemple.md" : "researchpilot.md";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 3000);
  };
  $("copy").onclick = async () => {
    try {
      await navigator.clipboard.writeText(item.report);
      $("copy").textContent = "Copié !";
    } catch {
      $("copy").textContent = "Copie impossible";
    }
    setTimeout(() => $("copy").replaceChildren(icon("copy"), "Copier"), 1800);
  };
}
$("example").onclick = $("preview").onclick = () => {
  $("dialog").close();
  showResult({
    example: true,
    sources: [
      {
        reference: 1,
        title: "Bibliothèque nationale de France · Gallica",
        url: "https://gallica.bnf.fr/",
      },
    ],
    report:
      "# Comment explorer la presse ancienne avec Gallica ?\n\n> Exemple de rapport sans vérification automatique.\n\n## Définir le corpus\n\nPour suivre la vie d’un quartier, commencez par choisir un titre de presse locale et une période courte. Dans Gallica, recherchez le nom du quartier et ses variantes orthographiques. [1]\n\n## Comparer les résultats\n\nRelevez la date, le titre et la page de chaque article. Consultez le fac-similé avant de citer un passage, car la reconnaissance de caractères peut introduire des erreurs.\n\n## Conclusion\n\nLa comparaison de plusieurs journaux permet de repérer les différences de traitement d’un même événement.\n\n## Références\n\n[1] Bibliothèque nationale de France · Gallica. https://gallica.bnf.fr/\n",
  });
};

function stage(name) {
  const index = ["memory_recall", "researcher", "analyst", "supplement", "writer", "memory_save"].indexOf(name);
  if (name === "supplement") $("supplement").hidden = false;
  document.querySelectorAll("#progress li").forEach((li, i) => {
    li.className = i < index ? "done" : i === index ? "active" : "";
  });
}
$("query").onkeydown = (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === "Enter") $("search").requestSubmit();
};
$("search").onsubmit = async (e) => {
  e.preventDefault();
  if (!$("progress").hidden) return;
  const query = $("query").value.trim();
  $("error").hidden = true;
  if (!query) {
    $("query").value = "";
    $("query").reportValidity();
    return;
  }
  if (missing?.length) {
    await status();
    if ($("home").hidden) return;
  }
  if (missing?.length) {
    dialog("config");
    return;
  }
  view("progress");
  $("progress").querySelector("p").textContent = query;
  const useMemory = $("memory").checked;
  $("supplement").hidden = true;
  document.querySelectorAll("#progress [data-memory]").forEach((li) => (li.hidden = !useMemory));
  stage(useMemory ? "memory_recall" : "researcher");
  let message = "Connexion interrompue. Vérifiez que le serveur local fonctionne puis réessayez.";
  try {
    const response = await fetch("/api/research", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, language: $("language").value || null, use_memory: useMemory, depth: $("depth").value }),
    });
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let buffer = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) throw new Error();
      buffer += value;
      const lines = buffer.split("\n");
      buffer = lines.pop();
      for (const line of lines) {
        const event = JSON.parse(line);
        if (event.error) {
          message = event.error;
          throw new Error();
        }
        if (event.stage) stage(event.stage);
        if (event.result) {
          recent = [event.result, ...recent].slice(0, 10);
          historyList();
          showResult(event.result);
          return;
        }
      }
    }
  } catch {
    view("home");
    $("error").hidden = false;
    $("error").textContent = message;
    status();
  }
};
