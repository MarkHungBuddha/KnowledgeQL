import { sourceIndex, sourceName, originalLink, localOriginal, description, stamp, timeNode } from "./sources.js";
import { importPage, reviewPage } from "./import.js";

// KnowledgeQL browser. Plain ES module, no dependencies, builds DOM nodes without innerHTML.

const TYPE = { DECISION: "決策", PROPOSAL: "提案", RULE: "規則", FACT: "事實", GAP: "資料缺口", HYPOTHESIS: "假設" };
const TYPES = Object.keys(TYPE);
const STATUS = { CURRENT: "現行", HISTORY: "歷史版本", ANY: "全部" };
const EDGE = { HARD_CONSTRAINT: "硬性限制", RELATED: "相關" };
const ARROW = { both: "↔", out: "→", in: "←" };
const EXAMPLES = ["資料庫", "DuckDB", "原因", "備份", "登入", "Redis", "30 天"];

const $ = (selector) => document.querySelector(selector);
const main = $("#main");
const mode = $("#mode");
const input = $("#search-input");
let shell = null;      // overview data for the sidebar
let renderSeq = 0;

// ---------- DOM helpers ----------

function h(tag, props, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  append(node, children);
  return node;
}

// Replace the page content. Accepts nested arrays and skips empty values.
function fill(...children) {
  main.replaceChildren();
  append(main, children);
}

function append(node, children) {
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

const SVG_NS = "http://www.w3.org/2000/svg";
const ICONS = {
  info: ["M12 8h.01", "M11 12h1v5h1", "circle:12,12,9"],
  alert: ["M12 8v5", "M12 16.5h.01", "M10.3 4.2 2.6 18a2 2 0 0 0 1.7 3h15.4a2 2 0 0 0 1.7-3L13.7 4.2a2 2 0 0 0-3.4 0z"],
  check: ["circle:12,12,9", "M8.5 12.5l2.5 2.5 4.5-5"],
  history: ["M4 12a8 8 0 1 0 2.4-5.7", "M4 5v4h4", "M12 8v4l3 2"],
  search: ["circle:11,11,6.5", "M16 16l4 4"],
  file: ["M7 3h7l5 5v12a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1z", "M14 3v5h5"],
  lock: ["M7 11V8a5 5 0 0 1 10 0v3", "M5 11h14v10H5z"],
  chevron: ["M9 6l6 6-6 6"],
  question: ["circle:12,12,9", "M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .8-1 1.5v.5", "M12 17h.01"],
};

function icon(name) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  for (const part of ICONS[name]) {
    let el;
    if (part.startsWith("circle:")) {
      const [cx, cy, r] = part.slice(7).split(",");
      el = document.createElementNS(SVG_NS, "circle");
      el.setAttribute("cx", cx); el.setAttribute("cy", cy); el.setAttribute("r", r);
    } else {
      el = document.createElementNS(SVG_NS, "path");
      el.setAttribute("d", part);
    }
    svg.append(el);
  }
  return svg;
}

// ---------- Formatting ----------

// VALID_AT still takes UTC dates. The browser converts timestamps for display only.
function day(ts) {
  return stamp(ts).slice(0, 10);
}

function period(m) {
  const unsure = m.effective_basis === "unknown" ? "（待確認）" : "";
  if (m.valid_to) return `${day(m.valid_from)}${unsure} – ${day(m.valid_to)}`;
  return `${day(m.valid_from)} 起${unsure}`;
}

// Why the start date is what it is. Timestamps are nodes so the zone switch can redraw them.
function basisLine(m) {
  const at = m.approved_at != null ? timeNode(h, m.approved_at) : null;
  const zone = m.effective_timezone ? "UTC" + m.effective_timezone : "";
  let parts;
  if (m.effective_basis === "stated") parts = [`生效日依紀錄補登${zone ? "（" + zone + "）" : ""}`, at && [" · 核准於 ", at]];
  else if (m.effective_basis === "unknown") parts = ["生效日待確認，暫以", at ? ["核准時間 ", at] : "記錄時間", " 計"];
  else if (m.effective_basis === "legacy") parts = ["舊資料：生效時間取自寫入時間，尚未確認"];
  else if (m.effective_basis === "approved") parts = ["核准時生效", at && [" · 核准於 ", at]];
  else return null;
  return h("p", { class: "basis" }, parts);
}

function monthLabel(ts) {
  const [year, month] = day(ts).split("-");
  return `${year} 年 ${Number(month)} 月`;
}

function stateLabel(m) {
  if (m.state === "current") {
    if (m.type === "PROPOSAL") return ["尚未核准", "s-proposal"];
    if (m.type === "GAP") return ["待補資料", "s-proposal"];
    if (m.type === "HYPOTHESIS") return ["尚未證實", "s-proposal"];
    return ["現行", "s-current"];
  }
  return [{ superseded: "已被取代", archived: "已封存", scheduled: "尚未生效", expired: "已失效" }[m.state], "s-" + m.state];
}

function typeChip(type) {
  return h("span", { class: `chip t-${type}`, text: TYPE[type] || type });
}

function stateTag(m) {
  const [label, cls] = stateLabel(m);
  return h("span", { class: `state ${cls}`, text: label });
}

function idTag(id) {
  return h("span", { class: "id", text: `#${id}` });
}

function highlight(text, terms) {
  const usable = (terms || []).filter(Boolean);
  if (!usable.length) return [text];
  const lower = text.toLowerCase();
  const marks = [];
  for (const term of usable) {
    const t = term.toLowerCase();
    let at = lower.indexOf(t);
    while (at !== -1) { marks.push([at, at + t.length]); at = lower.indexOf(t, at + t.length); }
  }
  marks.sort((a, b) => a[0] - b[0]);
  const out = [];
  let pos = 0;
  for (const [start, end] of marks) {
    if (start < pos) continue;
    if (start > pos) out.push(text.slice(pos, start));
    out.push(h("mark", { text: text.slice(start, end) }));
    pos = end;
  }
  if (pos < text.length) out.push(text.slice(pos));
  return out;
}

// ---------- Data ----------

class ApiError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

async function api(path) {
  let response;
  try {
    response = await fetch(path, { credentials: "same-origin", headers: { Accept: "application/json" } });
  } catch {
    throw new ApiError(0, "連不上本機瀏覽服務。請確認終端機裡的 knowledgeql browse 仍在執行。");
  }
  let body = null;
  try { body = await response.json(); } catch { /* handled below */ }
  if (!response.ok) throw new ApiError(response.status, body && body.error ? body.error : `HTTP ${response.status}`);
  return body;
}

// ---------- Routing ----------

function parseRoute() {
  const raw = location.hash.replace(/^#/, "") || "/";
  const [path, query = ""] = raw.split("?");
  return { path: path || "/", params: new URLSearchParams(query) };
}

function browseHref(params) {
  const p = new URLSearchParams();
  for (const key of ["q", "type", "status", "theme"]) {
    if (params[key] !== undefined && params[key] !== null && params[key] !== "") p.set(key, params[key]);
  }
  return `#/browse?${p.toString()}`;
}

function go(href, { replace = false } = {}) {
  if (replace) {
    history.replaceState(null, "", href);
    render();
  } else if (location.hash === href) {
    render();
  } else {
    location.hash = href;
  }
}

function currentBrowse() {
  const { path, params } = parseRoute();
  if (path !== "/browse") return null;
  return {
    q: params.get("q") || "",
    type: params.get("type") || "DECISION",
    status: params.get("status") || "CURRENT",
    theme: params.get("theme") || "",
  };
}

// ---------- Shell ----------

function markNav() {
  const { path, params } = parseRoute();
  let key = null;
  if (path === "/") key = "home";
  else if (path === "/sources" || path.startsWith("/sources/")) key = "sources";
  else if (path.startsWith("/reviews")) key = "reviews";
  else if (path === "/changes") key = "changes";
  else if (path === "/browse" && !params.get("q") && !params.get("theme")) {
    const type = params.get("type") || "DECISION";
    const status = params.get("status") || "CURRENT";
    if (status === "CURRENT" && type === "DECISION") key = "decisions";
    else if (status === "CURRENT" && type === "PROPOSAL") key = "proposals";
    else if (status === "CURRENT" && type === "ANY") key = "all";
    else if (status === "HISTORY" && type === "ANY") key = "history";
  }
  for (const link of document.querySelectorAll("[data-nav]")) {
    if (link.dataset.nav === key) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  const themeMatch = path.match(/^\/themes\/(\d+)$/);
  for (const link of document.querySelectorAll("[data-theme]")) {
    if (themeMatch && link.dataset.theme === themeMatch[1]) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
}

async function loadShell() {
  try {
    shell = await api("/api/overview");
  } catch {
    shell = null;
    return;
  }
  const s = shell.source;
  $(".brand-name").textContent = s.demo ? "範例知識庫" : s.name;
  mode.hidden = !s.semantic;
  const origin = s.demo ? "內建合成資料" : `本機檔案 ${s.name}（${s.format}）`;
  const search = s.semantic ? "可切換關鍵字搜尋與本機 E5 語意排序"
    : s.fallback ? "E5 或相容向量無法使用，已改用關鍵字搜尋" : "關鍵字搜尋";
  $("#import-link").hidden = !s.imports;
  $(".sidebar-foot").textContent = s.providers?.length ? "可選雲端建稿" : "只在這台電腦";
  $('[data-nav="reviews"]').hidden = !s.review;
  const access = [s.imports && "可匯入草稿", s.review && "可審核草稿"].filter(Boolean).join("、");
  $("#source").textContent = `${origin} · ${access || "唯讀"} · ${search}`;
  const t = shell.totals;
  for (const [key, value] of Object.entries({ decisions: t.decisions, proposals: t.proposals, history: t.history })) {
    const el = document.querySelector(`[data-count="${key}"]`);
    if (el) el.textContent = value;
  }
  const nav = $("#theme-nav");
  nav.replaceChildren(...shell.themes.map((theme) =>
    h("a", { href: `#/themes/${theme.id}`, "data-theme": String(theme.id) },
      h("span", { class: "theme-dot", "aria-hidden": "true" }), theme.name,
      h("span", { class: "count", text: theme.decisions + theme.proposals + theme.others }))));
  markNav();
}

function setMenu(open) {
  $("#sidebar").classList.toggle("is-open", open);
  $("#backdrop").hidden = !open;
  $("#menu-button").setAttribute("aria-expanded", String(open));
  $("#menu-button").setAttribute("aria-label", open ? "關閉導覽" : "開啟導覽");
}

// ---------- Shared pieces ----------

function memoryRow(m, terms, showTheme = true) {
  const old = m.state !== "current";
  const sub = [showTheme ? h("span", { text: m.theme.name }) : null, idTag(m.id)];
  if (m.supersedes_id && m.state === "current") sub.push(h("span", { text: `取代 #${m.supersedes_id}` }));
  if (m.superseded_by_id) sub.push(h("span", { text: `已由 #${m.superseded_by_id} 取代` }));
  if (!m.source_count) sub.push(h("span", { text: "沒有來源" }));
  return h("li", {},
    h("a", { class: `row${old ? " is-old" : ""}`, href: `#/memories/${m.id}` },
      typeChip(m.type),
      h("span", { class: "row-title" }, highlight(m.content, terms)),
      h("span", { class: "row-side" }, stateTag(m), h("span", { text: period(m) })),
      h("span", { class: "row-sub" }, sub)));
}

function memoryList(items, terms, showTheme = true) {
  return h("ul", { class: "list" }, items.map((m) => memoryRow(m, terms, showTheme)));
}

function changeText(change) {
  const type = TYPE[change.memory.type];
  return {
    added: `新增${type}`,
    replaced: `取代舊${type}`,
    corrected: `更正${type}`,
    accepted: `提案 #${change.proposal_id} 通過`,
    archived: `${type}封存`,
    expired: `${type}失效`,
    superseded: `${type}被取代`,
  }[change.kind];
}

function feedItem(change) {
  const m = change.memory;
  const was = change.previous
    ? h("div", { class: "was" }, "取代 ", idTag(change.previous.id), " ", h("s", { text: change.previous.content }))
    : null;
  // A backdated entry was approved on a different day than it takes effect.
  const backdated = change.effective_at != null && change.at != null && day(change.effective_at) !== day(change.at);
  const when = backdated
    ? `${day(change.at).slice(5)} 核准 · 自 ${day(change.effective_at)} 起生效`
    : day(change.at);
  return h("li", { class: `k-${change.kind}` },
    h("a", { href: `#/memories/${m.id}` },
      h("div", { class: "when" }, `${when} · ${changeText(change)} · ${m.theme.name}`),
      h("div", { class: "what" }, m.content, " ", idTag(m.id)),
      change.kind === "corrected" && h("div", { class: "was", text: (change.old_content !== m.content
        ? "更正前「" + change.old_content + "」。"
        : change.old_from != null && change.new_from != null ? "生效日由 " + day(change.old_from) + " 改為 " + day(change.new_from) + "。" : "")
        + "更正原因：" + change.reason }),
      was));
}

function stateBox(iconName, title, text, ...actions) {
  return h("div", { class: "state-box", role: "status" },
    icon(iconName), h("h1", { tabindex: "-1", text: title }), text ? h("p", { text }) : null,
    actions.length ? h("div", { class: "suggest" }, actions) : null);
}

function suggestions(label) {
  return [h("p", { text: label }),
    h("div", { class: "suggest" }, EXAMPLES.map((q) =>
      h("a", { href: browseHref({ q, type: "ANY", status: "CURRENT" }), text: q })))];
}

function showError(error) {
  document.title = "無法載入 · KnowledgeQL";
  if (error.status === 401) {
    fill(stateBox("lock", "工作階段已失效",
      "瀏覽服務可能已重新啟動。請回到終端機，重新開啟它顯示的完整網址。"));
    return;
  }
  if (error.status === 404) {
    fill(stateBox("question", "找不到這個項目",
      "這個編號在這個知識庫裡不存在，可能是網址打錯了。",
      h("a", { href: "#/", text: "回到總覽" })));
    return;
  }
  fill(stateBox("alert", "暫時無法載入", error.message,
    h("button", { class: "button", type: "button", onclick: () => { loadShell(); render(); }, text: "重試" })));
}

function title(text) {
  document.title = `${text} · KnowledgeQL`;
}

// ---------- Pages ----------

function indexCoverage(index, source) {
  if (!index?.total || source?.demo) return null;
  const { total, indexed, pending } = index;
  const summary = `全庫 ${total} 筆記憶中，${indexed} 筆已有向量索引`;
  if (!pending) return h("p", { class: "index-coverage", text: summary + "。" });
  return h("div", { class: "index-coverage" },
    h("span", { text: summary + `，${pending} 筆待補。` }),
    source?.can_rebuild && h("details", {},
      h("summary", { text: "如何補建向量索引？" }),
      h("p", { text: "在終端機執行下列指令，將 team.db 和 .venv/e5 換成資料庫與本機 E5 的實際路徑。" }),
      h("code", { text: "knowledgeql --db team.db --model .venv/e5 rebuild-index" }),
      h("p", { text: "舊版轉入的記憶須先確認才能補建。補建後請重新整理頁面。若要啟用語意排序，請用 --model 指定同一個 E5 目錄再啟動網頁。" })));
}

async function homePage() {
  const data = await api("/api/overview");
  const t = data.totals;
  title("總覽");
  const blocks = data.themes.map((theme) => {
    const extra = [];
    if (theme.proposals) extra.push(`${theme.proposals} 項提案`);
    if (theme.others) extra.push(`${theme.others} 項規則、事實等`);
    if (theme.history) extra.push(`${theme.history} 個舊版本`);
    return h("section", { class: "theme-block", "aria-labelledby": `theme-${theme.id}` },
      h("div", { class: "theme-title" },
        h("a", { id: `theme-${theme.id}`, href: `#/themes/${theme.id}`, text: theme.name }),
        h("span", { class: "meta", text: `${theme.decisions} 項現行決策` })),
      theme.current_decisions.length
        ? h("ul", { class: "digest" }, theme.current_decisions.map((m) =>
          h("li", {}, h("a", { href: `#/memories/${m.id}` },
            h("span", { class: "bullet", "aria-hidden": "true" }), h("span", { class: "text" }, m.content, " ", idTag(m.id)),
            h("span", { class: "since", text: `${day(m.valid_from)} 起${m.effective_basis === "unknown" ? "（待確認）" : ""}` })))))
        : h("p", { class: "empty-line", text: "這個主題還沒有現行決策。" }),
      extra.length ? h("a", { class: "digest-more", href: `#/themes/${theme.id}`, text: `另有 ${extra.join("、")}` }) : null);
  });
  fill(
    h("header", { class: "page-head" },
      h("h1", { tabindex: "-1", text: data.source.demo ? "範例知識庫" : data.source.name }),
      h("ul", { class: "stats" },
        h("li", {}, h("b", { text: t.decisions }), "項現行決策"),
        h("li", {}, h("b", { text: t.proposals }), "項提案"),
        h("li", {}, h("b", { text: t.others }), "項規則、事實等其他記憶"),
        h("li", {}, h("b", { text: t.history }), "個舊版本"),
        h("li", {}, h("b", { text: t.themes }), "個主題"),
        h("li", {}, "最後變更 ", h("b", { text: day(t.updated_at) }))),
      indexCoverage(data.index, data.source),
      h("p", { class: "notice" }, data.source.demo
        ? "點開記憶就能查看版本沿革和原文摘錄。"
        : (data.source.retention === "full" ? "這份資料庫保留全文，網頁只顯示摘錄。" : "這份資料庫只保留來源參照和核對過的摘錄。")
          + "舊檔和備份仍有明文，請妥善保管。")),
    h("div", { class: "home" },
      h("div", {},
        h("div", { class: "section-head" }, h("h2", { text: "各主題的現行決策" }),
          h("a", { class: "more", href: browseHref({ type: "DECISION", status: "CURRENT" }), text: "列出全部" })),
        blocks),
      h("aside", { class: "aside-panel", "aria-label": "最近變更" },
        h("div", { class: "section-head" }, h("h2", { text: "最近變更" }),
          h("a", { class: "more", href: "#/changes", text: "全部變更" })),
        h("ul", { class: "feed" }, data.recent.map(feedItem)))));
}

function browseTitle(f) {
  if (f.q) return `搜尋結果「${f.q}」`;
  if (f.status === "CURRENT" && f.type === "DECISION") return "現行決策";
  if (f.status === "CURRENT" && f.type === "PROPOSAL") return "提案";
  if (f.status === "CURRENT" && f.type === "ANY") return "所有現行記憶";
  if (f.status === "HISTORY" && f.type === "ANY") return "歷史版本";
  const type = f.type === "ANY" ? "所有記憶" : TYPE[f.type];
  return f.status === "CURRENT" ? `現行${type}` : `${type}・${STATUS[f.status]}`;
}

function browseLede(f, data) {
  if (data.mode === "semantic") return "本機 E5 依語意相近程度排列篩選後的所有項目。這些搜尋結果可能與問題無關，請核對狀態和來源。";
  if (data.fallback === "short") return "一、兩個字的查詢採用關鍵字搜尋，逐字比對。";
  if (data.fallback === "pending") return "這次搜尋範圍內有記憶尚未建立向量索引，已改用關鍵字搜尋，以免漏掉這些記憶。";
  if (data.fallback === "encoder") return "這次無法用 E5 排序，已改用關鍵字搜尋。";
  if (f.q) return "比對記憶內容中的關鍵字。多個關鍵字以空格分開時，每個都要出現。";
  if (f.type === "DECISION" && f.status === "CURRENT") return "目前有效、已經拍板的決策。提案和舊版本不在這裡。";
  if (f.type === "PROPOSAL") return "提過但還沒核准的想法。提案不是決策，通過前不應照著做。";
  if (f.status === "HISTORY") return "已被新版取代或已封存的記憶，保留下來供追溯。";
  return "目前有效的各類記憶，依類型和時間排序。";
}

async function browsePage() {
  const seq = renderSeq;
  const f = currentBrowse();
  const query = new URLSearchParams({ mode: mode.value, q: f.q, type: f.type, status: f.status });
  if (f.theme) query.set("theme", f.theme);
  const data = await api(`/api/search?${query}`);
  if (seq !== renderSeq) return;
  if (input !== document.activeElement) input.value = f.q;
  title(browseTitle(f));

  // A previous filter may still be waiting for E5. Merge into the live route.
  function filterLink(change) {
    return {
      href: browseHref({ ...f, ...change }),
      onclick: (event) => {
        event.currentTarget.href = browseHref({ ...currentBrowse(), ...change });
      },
    };
  }
  const typeCounts = data.facets.type;
  const total = TYPES.reduce((sum, t) => sum + typeCounts[t], 0);
  const typeSeg = h("nav", { class: "seg", "aria-label": "依類型篩選" },
    [["ANY", "全部", total], ...TYPES.map((t) => [t, TYPE[t], typeCounts[t]])].map(([value, label, n]) =>
      h("a", {
        ...filterLink({ type: value }),
        "aria-current": f.type === value ? "true" : null,
        class: n === 0 ? "is-zero" : null,
      }, label, h("span", { class: "n", text: n }))));
  const statusSeg = h("nav", { class: "seg", "aria-label": "依狀態篩選" },
    Object.entries(STATUS).map(([value, label]) =>
      h("a", { ...filterLink({ status: value }), "aria-current": f.status === value ? "true" : null },
        label, h("span", { class: "n", text: data.facets.status[value] }))));
  const themes = shell ? shell.themes : [];
  const themeSelect = h("label", { class: "select" }, "主題",
    h("select", {
      onchange: (e) => go(browseHref({ ...currentBrowse(), theme: e.target.value })),
    }, h("option", { value: "", text: "所有主題" }),
    themes.map((t) => h("option", { value: String(t.id), selected: String(t.id) === f.theme, text: t.name }))));

  let body;
  if (!data.items.length) {
    const elsewhere = [];
    if (f.type !== "ANY" && total > 0) elsewhere.push(h("a", { href: browseHref({ ...f, type: "ANY" }), text: `看全部類型（${total}）` }));
    if (f.status !== "ANY" && data.facets.status.ANY > 0) elsewhere.push(h("a", { href: browseHref({ ...f, status: "ANY" }), text: `含歷史版本（${data.facets.status.ANY}）` }));
    if (f.theme) elsewhere.push(h("a", { href: browseHref({ ...f, theme: "" }), text: "不限主題" }));
    body = h("div", { class: "empty-inline", role: "status" },
      f.q && elsewhere.length
        ? h("p", {}, h("strong", { text: `目前的篩選條件下，沒有符合「${f.q}」的記憶。` }), "放寬條件後可以看到其他結果。")
        : f.q
          ? h("p", {}, h("strong", { text: `找不到符合「${f.q}」的記憶。` }),
            data.mode === "semantic" ? "請放寬篩選條件。" : "知識庫可能沒有記錄這件事。請試試較短的關鍵字。")
          : h("p", { text: "這個篩選條件下沒有記憶。" }),
      elsewhere.length ? h("div", { class: "suggest" }, elsewhere) : shell?.source.demo ? suggestions("可以試試這些關鍵字：") : null);
  } else if (!f.q && !f.theme) {
    const groups = new Map();
    for (const m of data.items) {
      if (!groups.has(m.theme.id)) groups.set(m.theme.id, { theme: m.theme, items: [] });
      groups.get(m.theme.id).items.push(m);
    }
    body = [...groups.values()].sort((a, b) => a.theme.id - b.theme.id).map((g) => [
      h("h2", { class: "group-title" }, h("a", { href: `#/themes/${g.theme.id}`, text: g.theme.name }),
        h("span", { class: "id", text: String(g.items.length) })),
      memoryList(g.items, data.terms, false)]);
  } else {
    body = memoryList(data.items, data.terms);
  }

  fill(
    h("header", { class: "page-head" },
      h("h1", { tabindex: "-1", text: browseTitle(f) }),
      h("p", { class: "lede", text: browseLede(f, data) }),
      indexCoverage(data.index ?? shell?.index, shell?.source)),
    h("div", { class: "filters" }, typeSeg, statusSeg, themeSelect),
    data.items.length
      ? h("p", { class: "result-meta", "aria-live": "polite",
        text: `${data.items.length} 筆${data.truncated ? "（只列出前 100 筆，請縮小範圍）" : ""}` })
      : null,
    body);
}

async function themePage(id) {
  const data = await api(`/api/themes/${id}`);
  title(data.theme.name);
  const byType = new Map(TYPES.map((t) => [t, []]));
  for (const m of data.current) byType.get(m.type).push(m);
  const notes = {
    DECISION: "已核准、目前有效。",
    PROPOSAL: "尚未核准，不能當成決策。",
    GAP: "知識庫知道自己缺了這些資訊。",
    HYPOTHESIS: "推測，還沒有證實。",
  };
  const sections = TYPES.filter((t) => byType.get(t).length).map((t) =>
    h("section", { class: "section" },
      h("div", { class: "section-head" }, h("h2", { text: t === "DECISION" ? "現行決策" : TYPE[t] }),
        h("span", { class: "meta", text: byType.get(t).length })),
      notes[t] ? h("p", { class: "section-note", text: notes[t] }) : null,
      memoryList(byType.get(t), [], false)));
  if (!byType.get("DECISION").length) {
    sections.unshift(h("section", { class: "section" },
      h("div", { class: "section-head" }, h("h2", { text: "現行決策" })),
      h("p", { class: "empty-line", text: "這個主題目前沒有已核准的決策。" })));
  }
  const counts = TYPES.filter((t) => byType.get(t).length).map((t) => `${byType.get(t).length} 項${TYPE[t]}`);
  fill(
    h("nav", { class: "crumbs", "aria-label": "位置" }, h("a", { href: "#/", text: "總覽" }), h("span", { class: "sep", text: "/" }), h("span", { text: "主題" })),
    h("header", { class: "page-head" },
      h("h1", { tabindex: "-1", text: data.theme.name }),
      h("p", { class: "lede", text: counts.length ? `現有 ${counts.join("、")}` : "這個主題目前沒有有效的記憶。" }),
      data.related.length
        ? h("div", { class: "related" }, "相關主題",
          data.related.map((r) => h("a", { href: `#/themes/${r.id}`, title: `${EDGE[r.edge_type] || r.edge_type}（${ARROW[r.direction]}）` },
            r.name, h("small", { text: `${ARROW[r.direction]} ${EDGE[r.edge_type] || r.edge_type}` }))))
        : null),
    sections,
    data.history.length
      ? h("details", { class: "history" },
        h("summary", {}, icon("chevron"), "舊版本與已封存項目", h("span", { class: "meta", text: `${data.history.length} 筆` })),
        memoryList(data.history, [], false))
      : null);
}

function callout(m, history) {
  const current = history.versions.find((v) => v.id === history.current_id);
  if (m.state === "superseded") {
    const next = m.superseded_by_id;
    return h("div", { class: "callout c-old" }, icon("history"),
      h("div", {}, h("strong", { text: "這是舊版本。" }), `已在 ${day(m.valid_to)} 由 `,
        h("a", { href: `#/memories/${next}`, text: `#${next}` }), " 取代。",
        current && current.id !== next ? ["目前有效的是 ", h("a", { href: `#/memories/${current.id}`, text: `#${current.id} ${current.content}` }), "。"] :
          current ? ["現行內容：", h("a", { href: `#/memories/${current.id}`, text: current.content }), "。"] : null));
  }
  const accepted = m.events?.find(e => e.proposal_id === m.id);
  if (accepted) {
    return h("div", { class: "callout c-current" }, icon("check"),
      h("div", {}, "提案已通過，原提案已封存。請查看",
        h("a", { href: "#/memories/" + accepted.memory_id, text: "決策 #" + accepted.memory_id }), "。"));
  }
  if (m.state === "archived") {
    return h("div", { class: "callout c-old" }, icon("history"),
      h("div", {}, h("strong", { text: "已封存。" }), `${day(m.valid_to)} 起不再有效，紀錄保留供追溯。`));
  }
  if (m.state === "expired" || m.state === "scheduled") {
    return h("div", { class: "callout c-old" }, icon("history"),
      h("div", {}, h("strong", { text: m.state === "expired" ? "已失效。" : "尚未生效。" }), `生效期間為 ${period(m)}。`));
  }
  if (m.type === "PROPOSAL") {
    return h("div", { class: "callout c-proposal" }, icon("alert"),
      h("div", {}, h("strong", { text: "這是提案，尚未核准。" }), "它還不是團隊的決策，不能當成現行做法。"));
  }
  if (m.type === "GAP") {
    return h("div", { class: "callout c-gap" }, icon("question"),
      h("div", {}, h("strong", { text: "資料缺口。" }), "紀錄裡沒有這項資訊。被問到時，應回答資料不足，不要推測。"));
  }
  if (m.type === "HYPOTHESIS") {
    return h("div", { class: "callout c-proposal" }, icon("alert"),
      h("div", {}, h("strong", { text: "這是假設，尚未證實。" }), "引用前請先確認。"));
  }
  const previous = history.versions.find((v) => v.id === m.supersedes_id);
  return h("div", { class: "callout c-current" }, icon("check"),
    h("div", {}, h("strong", { text: "目前有效。" }), `自 ${day(m.valid_from)} 起生效`,
      m.supersedes_id
        ? ["，取代 ", h("a", { href: `#/memories/${m.supersedes_id}`, text: `#${m.supersedes_id}` }),
          previous ? `「${previous.content}」。` : "。"]
        : "。"));
}

async function sourcesPage(id) {
  const seq = renderSeq;
  const data = await api(id ? "/api/sources/" + id : "/api/sources");
  if (seq !== renderSeq) return;
  if (!id) {
    title("來源");
    fill(sourceIndex(h, data.sources));
    return;
  }
  const s = data.source;
  title(sourceName(s));
  const groups = [
    ["現行決策", m => m.state === "current" && m.type === "DECISION"],
    ["尚未核准的提案", m => m.state === "current" && m.type === "PROPOSAL"],
    ["其他現行記憶", m => m.state === "current" && !["DECISION", "PROPOSAL"].includes(m.type)],
    ["歷史版本與尚未生效的記憶", m => m.state !== "current"],
  ];
  fill(h("nav", { class: "crumbs" }, h("a", { href: "#/sources", text: "所有來源" }), " / #" + s.id),
    h("header", { class: "source-head" },
      h("h1", { tabindex: "-1", text: sourceName(s) }),
      h("p", { class: "lede", text: description(s.metadata) || "未填來源資訊，無法確認討論或發布日期。" }),
      h("p", { class: "fine" }, "收錄時間 ", timeNode(h, s.recorded_at), s.reference ? " · " + s.reference : ""),
      originalLink(h, s.metadata) || h("p", { class: "fine", text: "沒有原文連結。" }),
      localOriginal(h, s.sha256)),
    groups.map(([label, matches]) => {
      const rows = data.items.filter(matches);
      return rows.length ? h("section", { class: "source-group" },
        h("h2", { text: label + "（" + rows.length + "）" }), memoryList(rows, [])) : null;
    }));
}

function excerptSection(ex) {
  const items = [];
  if (ex.status === "no_source") {
    items.push(h("div", { class: "source-state" }, h("strong", { text: "沒有連結任何來源" }),
      "這筆記憶沒有對應的原始紀錄，無法查證。"));
  } else {
    for (const e of ex.excerpts) {
      if (e.raw_log_id != null && e.kind !== "unavailable") {
        const name = sourceName({ id: e.raw_log_id, ...e });
        items.push(h("div", { class: "citation" },
          h("a", { href: "#/sources/" + e.raw_log_id, text: name + " ›" }),
          h("small", { text: description(e.metadata) || "未填來源資訊" }),
          originalLink(h, e.metadata),
          h("a", { class: "related-source", href: "#/sources/" + e.raw_log_id, text: "查看同一來源的記憶與核對原文" })));
      }
      if (e.kind === "verbatim") {
        items.push(h("figure", { class: "quote" },
          h("blockquote", { text: `「${e.text}」` }),
          h("figcaption", { text: `來源紀錄 #${e.raw_log_id} · 片段 #${e.episode_id} · 收錄於 ${day(e.recorded_at)}` })));
      } else if (e.kind === "whole_record") {
        items.push(h("div", { class: "source-state" }, h("strong", { text: "尚無可引用的摘錄" }),
          `片段 #${e.episode_id} 包含來源紀錄 #${e.raw_log_id} 的全文，因此不顯示。`));
      } else if (e.kind === "not_verbatim") {
        items.push(h("div", { class: "source-state" }, h("strong", { text: "尚無可引用的摘錄" }),
          `來源紀錄 #${e.raw_log_id} 的片段標記為「${e.label || "（空白）"}」，不是原文逐字內容，不能當作引文。`));
      } else {
        items.push(h("div", { class: "source-state" }, h("strong", { text: "來源紀錄無法取得" }),
          `片段 #${e.episode_id} 對應的原始紀錄已不存在或無法讀取。`));
      }
    }
  }
  return h("section", { class: "section", "aria-labelledby": "src-title" },
    h("div", { class: "section-head" }, h("h2", { id: "src-title", text: "來源摘錄" }),
      ex.excerpts.length ? h("span", { class: "meta", text: `${ex.excerpts.length} 段` }) : null),
    items,
    ex.excerpts.length ? h("p", { class: "fine", text: "只顯示與這筆記憶連結的句子。同一份紀錄的其他內容不會載入這個頁面。" }) : null);
}

function historySection(history, selectedId) {
  const versions = history.versions;
  return h("section", { class: "section", "aria-labelledby": "ver-title" },
    h("div", { class: "section-head" }, h("h2", { id: "ver-title", text: "版本沿革" }),
      h("span", { class: "meta", text: versions.length > 1 ? `${versions.length} 個版本` : "只有一個版本" })),
    (history.events || []).map(e => h("article", { class: "citation" },
      h("strong", { text: day(e.at) + (e.kind === "corrected" ? " 更正 #" + e.memory_id : " 提案通過") }),
      e.kind === "corrected"
        ? [h("p", { text: "原因：" + e.reason }),
           (e.old_from ?? null) !== (e.new_from ?? null) && h("p", { text: "生效日由 "
             + (e.old_from == null ? "未記錄" : day(e.old_from)) + " 改為 " + (e.new_from == null ? "未記錄" : day(e.new_from)) }),
           e.old_content !== e.new_content && [h("p", { text: "更正前：" + e.old_content }),
             h("p", { text: "更正後：" + e.new_content })]]
        : h("p", {}, h("a", { href: "#/memories/" + e.proposal_id, text: "原提案 #" + e.proposal_id }),
          " → ", h("a", { href: "#/memories/" + e.memory_id, text: "決策 #" + e.memory_id })))),
    versions.length > 1
      ? h("ol", { class: "versions" }, versions.map((v, i) => {
        const selected = v.id === selectedId;
        const inner = [
          h("div", { class: "v-top" }, h("span", { text: `第 ${i + 1} 版` }), idTag(v.id), h("span", { text: period(v) }),
            v.state === "current" ? h("span", { class: "v-current-tag", text: "現行" }) : stateTag(v),
            selected ? h("span", { class: "v-here", text: "正在檢視" }) : null),
          h("div", { class: "v-text", text: v.content })];
        return h("li", { class: `${v.state === "current" ? "v-current" : ""}${selected ? " v-selected" : ""}` },
          selected ? h("div", { class: "v-card", "aria-current": "true" }, inner)
            : h("a", { class: "v-card", href: `#/memories/${v.id}` }, inner));
      }))
      : h("p", { class: "empty-line", text: "沒有被取代過，也沒有取代其他記憶。" }));
}

async function memoryPage(id) {
  const [detail, history, excerpt] = await Promise.all([
    api(`/api/memories/${id}`), api(`/api/memories/${id}/history`), api(`/api/memories/${id}/excerpt`)]);
  const m = detail.memory;
  title(`#${m.id} ${m.content}`);
  const props = h("dl", { class: "props" },
    h("dt", { text: "類型" }), h("dd", { text: TYPE[m.type] }),
    h("dt", { text: "狀態" }), h("dd", {}, stateTag(m)),
    h("dt", { text: "主題" }), h("dd", {}, h("a", { href: `#/themes/${m.theme.id}`, text: m.theme.name })),
    h("dt", { text: "生效期間" }), h("dd", { text: period(m) }),
    h("dt", { text: "編號" }), h("dd", {}, idTag(m.id)),
    h("dt", { text: "來源" }), h("dd", { text: m.source_count ? `${m.source_count} 段` : "無" }));
  const neighbours = detail.same_theme.length
    ? h("section", {}, h("h2", { text: `${m.theme.name}的其他現行記憶` }),
      h("ul", { class: "mini" }, detail.same_theme.map((n) =>
        h("li", {}, h("a", { href: `#/memories/${n.id}` }, typeChip(n.type), h("span", { text: n.content }))))))
    : null;
  fill(
    h("nav", { class: "crumbs", "aria-label": "位置" },
      h("a", { href: "#/", text: "總覽" }), h("span", { class: "sep", text: "/" }),
      h("a", { href: `#/themes/${m.theme.id}`, text: m.theme.name }), h("span", { class: "sep", text: "/" }),
      h("span", { text: `#${m.id}` })),
    h("div", { class: `detail${m.state === "current" ? "" : " is-old"}` },
      h("article", {},
        h("div", { class: "chips" }, typeChip(m.type), stateTag(m)),
        h("h1", { tabindex: "-1", text: m.content }),
        callout(m, history),
        basisLine(m),
        excerptSection(excerpt),
        historySection(history, m.id)),
      h("aside", { class: "side", "aria-label": "屬性" },
        h("section", {}, h("h2", { text: "屬性" }), props),
        neighbours)));
}

async function changesPage() {
  const data = await api("/api/changes?limit=100");
  title("最近變更");
  const months = [];
  for (const change of data.changes) {
    const label = monthLabel(change.at);
    if (!months.length || months[months.length - 1].label !== label) months.push({ label, items: [] });
    months[months.length - 1].items.push(change);
  }
  fill(
    h("header", { class: "page-head" },
      h("h1", { tabindex: "-1", text: "最近變更" }),
      h("p", { class: "lede", text: "依核准時間排列的新增、更新與封存。「更新」代表新版本取代了舊版本。" })),
    data.changes.length
      ? h("div", { class: "changes" }, months.map((g) => [
        h("h2", { class: "month", text: g.label }), h("ul", { class: "feed" }, g.items.map(feedItem))]))
      : h("p", { class: "empty-line", text: "還沒有任何變更。" }));
}

// ---------- Render loop ----------

async function render() {
  const seq = ++renderSeq;
  const { path } = parseRoute();
  markNav();
  setMenu(false);
  const loading = setTimeout(() => {
    if (seq === renderSeq) {
      main.setAttribute("aria-busy", "true");
      fill(h("div", { class: "skeleton", "aria-label": "載入中" }, Array.from({ length: 7 }, () => h("i"))));
    }
  }, 150);
  const keepFocus = document.activeElement === input;
  if (path !== "/browse" && !keepFocus) input.value = "";
  try {
    let page;
    let match;
    if (path === "/import" && shell?.source.imports) {
      title("匯入草稿");
      page = () => fill(importPage(shell.themes, h, shell.source, TYPE));
    } else if (shell?.source.review && (match = path.match(/^\/reviews(?:\/([1-9]\d{0,14}))?$/))) {
      title("待審草稿");
      page = async () => {
        const view = await reviewPage(Number(match[1]), shell, h, TYPE, loadShell);
        if (seq === renderSeq) fill(view);
      };
    } else if (path === "/") page = homePage;
    else if (path === "/browse") page = browsePage;
    else if (path === "/sources") page = () => sourcesPage();
    else if ((match = path.match(/^\/sources\/(\d{1,18})$/))) page = () => sourcesPage(match[1]);
    else if (path === "/changes") page = changesPage;
    else if ((match = path.match(/^\/themes\/(\d{1,18})$/))) page = () => themePage(match[1]);
    else if ((match = path.match(/^\/memories\/(\d{1,18})$/))) page = () => memoryPage(match[1]);
    else throw new ApiError(404, "Not found");
    await page();
    if (seq !== renderSeq) return;
    if (!keepFocus && renderSeq > 1) {
      const heading = main.querySelector("h1");
      if (heading) heading.focus({ preventScroll: true });
      window.scrollTo(0, 0);
    }
  } catch (error) {
    if (seq !== renderSeq) return;
    showError(error);
  } finally {
    clearTimeout(loading);
    if (seq === renderSeq) main.removeAttribute("aria-busy");
  }
}

// ---------- Events ----------

let typing = null;

function searchFor(q, { replace }) {
  const f = currentBrowse();
  const base = f || { type: "ANY", status: "CURRENT", theme: "" };
  if (!q) {
    if (f && f.q) go(browseHref({ ...f, q: "" }), { replace: true });
    return;
  }
  go(browseHref({ ...base, q }), { replace: replace && Boolean(f && f.q) });
}

const ZONE_KEY = "knowledgeql.timezone";
try {
  const saved = localStorage.getItem(ZONE_KEY);
  if (saved && [...$("#timezone").options].some((o) => o.value === saved)) $("#timezone").value = saved;
} catch { /* storage may be blocked */ }

$("#timezone").addEventListener("change", () => {
  try { localStorage.setItem(ZONE_KEY, $("#timezone").value); } catch { /* ignore */ }
  const { path } = parseRoute();
  // Avoid replacing an open editor, a source filter or a locally selected file.
  if (/^\/(import|reviews|sources)(\/|$)/.test(path)) {
    for (const node of main.querySelectorAll("time[data-ts]")) node.textContent = stamp(Number(node.dataset.ts));
  } else {
    render();
  }
});

mode.addEventListener("change", () => {
  if (currentBrowse()?.q) render();
});

input.addEventListener("input", () => {
  clearTimeout(typing);
  typing = setTimeout(() => searchFor(input.value.trim(), { replace: true }), 250);
});

$("#search-form").addEventListener("submit", (event) => {
  event.preventDefault();
  clearTimeout(typing);
  searchFor(input.value.trim(), { replace: false });
});

input.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    clearTimeout(typing);
    if (input.value) {
      input.value = "";
      searchFor("", { replace: true });
    } else {
      input.blur();
    }
  }
});

document.addEventListener("keydown", (event) => {
  const target = event.target;
  const editing = target instanceof HTMLInputElement || target instanceof HTMLSelectElement || target instanceof HTMLTextAreaElement;
  if ((event.key === "/" && !editing) || (event.key.toLowerCase() === "k" && (event.ctrlKey || event.metaKey))) {
    event.preventDefault();
    input.focus();
    input.select();
  } else if (event.key === "Escape" && $("#sidebar").classList.contains("is-open")) {
    setMenu(false);
    $("#menu-button").focus();
  }
});

$("#menu-button").addEventListener("click", () => setMenu(!$("#sidebar").classList.contains("is-open")));
$("#backdrop").addEventListener("click", () => setMenu(false));
window.addEventListener("hashchange", render);

loadShell().then(render);
