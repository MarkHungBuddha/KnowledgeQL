import { description, sourceForm, stamp, timeNode, todayAt, zoneName, zoneOffset } from "./sources.js";

// Keep original bytes in this page only. The server receives no path or filename.
async function post(action, body, scope = "import") {
  const response = await fetch("/api/" + scope + "/" + action, {
    method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-KnowledgeQL": scope },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    const error = new Error(String(response.status));
    error.body = await response.json().catch(() => ({}));
    throw error;
  }
  return response.json();
}

async function encode(file, text) {
  if (file && file.size > 65536) throw new Error("size");
  const bytes = file ? new Uint8Array(await file.arrayBuffer()) : new TextEncoder().encode(text);
  if (!bytes.length || bytes.length > 65536) throw new Error("size");
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary);
}

const labels = { KEY: "金鑰或密碼", IP: "IP 位址", URL: "內部網址", CODE: "客戶代碼", MASK: "手動遮蔽" };

export function importPage(themes, h, source, types) {
  const { review, providers = [] } = source;
  const names = { openai: "OpenAI", anthropic: "Claude（Anthropic）", gemini: "Gemini（Google）" };
  const mode = h("select", { autocomplete: "off" },
    h("option", { value: "manual", text: "手動建立草稿，不呼叫模型" }),
    providers.map(p => h("option", { value: p.id, disabled: !p.ready,
      text: names[p.id] + " · " + p.model + (p.ready ? "" : "（未設定金鑰）") })));
  const missing = providers.filter(p => !p.ready);
  const group = h("select", {}, themes.map(t => h("option", { value: t.id, text: t.name })));
  const file = h("input", { type: "file", accept: ".txt,.md,.csv,text/plain,text/markdown" });
  const text = h("textarea", { rows: 6, placeholder: "貼上會議紀錄或決策內容", maxlength: 65536 });
  const masks = h("textarea", { rows: 2, placeholder: "例如人名或專案名稱，每行一項", maxlength: 10050 });
  for (const field of [text, masks]) {
    field.spellcheck = false;
    field.autocomplete = "off";
    field.setAttribute("autocorrect", "off");
  }
  const button = (label, onclick, primary = false) =>
    h("button", { type: "button", class: primary ? "button primary" : "button", text: label, onclick });
  const preview = button("預覽遮蔽結果", showPreview, true);
  const cancel = button("取消", () => {
    discard();
    text.value = masks.value = file.value = "";
    location.hash = "#/";
  });
  const status = h("p", { role: "status", class: "import-status" });
  const output = h("section", { class: "import-output" });
  const clearFile = button("移除檔案", () => {
    file.value = "";
    text.disabled = false;
    clearFile.hidden = true;
    text.focus();
  });
  clearFile.hidden = true;
  const metadata = sourceForm(h);
  const inputs = h("fieldset", {},
    h("label", {}, "匯入主題", group),
    h("label", {}, "來源文字", text),
    h("label", {}, "或選取 UTF-8 檔案（最多 64 KiB）", file), clearFile,
    h("label", {}, "另外遮蔽的文字（選填）", masks),
    metadata.form,
    providers.length > 0 && h("p", { class: "notice", text: "選用雲端模型時，確認送出後會將遮蔽後的全文和同主題的既有記憶傳給該供應商，可能產生費用。" }),
    providers.length > 0 && h("label", {}, "建稿方式", mode),
    missing.length > 0 && h("details", {},
      h("summary", { text: "如何設定自備金鑰？" }),
      h("p", { text: "在終端機執行對應指令，依提示輸入金鑰，再重新載入網頁。請先另存本頁尚未送出的文字。" }),
      h("ul", {}, missing.map(p => h("li", {}, names[p.id], " ", h("code", { text: "knowledgeql key set " + p.id }))))),
    h("div", { class: "import-actions" }, preview, cancel));
  const page = h("div", { class: "import-page" },
    h("a", { href: "#/", text: "回總覽" }),
    h("h1", { tabindex: "-1", text: "匯入草稿" }),
    inputs, status, output);
  inputs.prepend(h("p", { class: "lede", text: "預覽時，KnowledgeQL 只在這台電腦的記憶體中遮蔽原文。手動建稿不會呼叫模型。檔案參照統一記為 web-import.txt。" }));
  let token = null;

  function discard() {
    if (token) post("cancel", { confirm: token }).catch(() => {});
    token = null;
    inputs.hidden = false;
    output.replaceChildren();
    status.textContent = "";
  }

  inputs.addEventListener("input", discard);
  inputs.addEventListener("change", discard);
  file.addEventListener("change", () => {
    text.disabled = Boolean(file.files.length);
    clearFile.hidden = !text.disabled;
  });
  text.addEventListener("input", () => { file.disabled = Boolean(text.value); });

  async function showPreview() {
    discard();
    inputs.disabled = true;
    status.textContent = "正在遮蔽原文與既有記憶…";
    try {
      const request = { group: Number(group.value), masks: masks.value,
        metadata: metadata.values(), data: await encode(file.files[0], text.value) };
      const provider = providers.find(p => p.id === mode.value && p.ready);
      if (provider) request.provider = provider.id;
      else if (mode.value === "manual") request.manual = true;
      else throw new Error("destination");
      const shown = await post("preview", request);
      if (!page.isConnected) return;
      token = shown.confirm;
      const destination = shown.destination;
      if (!!destination !== !!provider || destination?.provider !== request.provider ||
          (provider && (shown.meeting || destination.model !== provider.model ||
            new URL(destination.url).origin !== "https://" + provider.host))) {
        discard();
        throw new Error("destination");
      }
      inputs.hidden = true;
      const summary = Object.entries(shown.masked).map(([k, n]) => labels[k] + " " + n + " 組");
      const heading = h("h2", { tabindex: "-1", text: "核對遮蔽結果" });
      const consent = h("input", { type: "checkbox", autocomplete: "off" });
      const name = names[request.provider];
      const confirm = provider && button("送至 " + name + " 建稿", () => {
        if (consent.checked) stage({ ...request, allow_external: true });
      }, true);
      if (provider) {
        confirm.disabled = true;
        consent.addEventListener("change", () => { confirm.disabled = !consent.checked; });
      }
      status.textContent = "尚未呼叫模型或儲存草稿。請在 10 分鐘內確認。";
      const section = h("div"), note = h("p", { role: "status" });
      const controls = h("div", { class: "import-actions" });
      output.replaceChildren(heading,
        h("p", {}, group.selectedOptions[0].textContent, " · ", destination ? destination.model : "手動建立草稿",
          destination && [h("br"), h("code", { text: destination.url })]),
        provider ? h("p", { class: "notice" },
          "確認後，KnowledgeQL 會把遮蔽後的全文和下列 " + shown.candidates.length +
          " 筆既有記憶傳到 " + name + "（" + provider.host + "）。這次請求可能產生費用。失敗時不會自動轉送給其他模型。") : "",
        h("p", { class: "notice" }, "待審草稿會保留遮蔽後的全文。核准後",
          shown.retention === "full" ? "仍保留遮蔽後的全文。" : "只留來源參照、SHA-256 和摘錄。",
          "請檢查有沒有漏遮的文字。"),
        h("h3", { text: "來源資訊（不送給模型）" }),
        h("pre", { text: [shown.metadata.title, description(shown.metadata), shown.metadata.url]
          .filter(Boolean).join("\n") || "未填寫" }),
        h("h3", { text: "遮蔽後的原文" }), h("pre", { text: shown.source }),
        h("details", {}, h("summary", { text: summary.join("、") || "沒有找到需要遮蔽的文字" }),
          h("ul", {}, shown.findings.map(f => h("li", { text:
            (f.where === "source" ? "原文" : f.where.startsWith("source.") ? "來源資訊" : f.where.replace("memory ", "記憶 #")) +
            " 第 " + f.line + " 行 · " + f.placeholder + "（" + f.chars + " 字）" })))),
        h("h3", { text: (provider ? "一起送出的既有記憶（" : "同主題的既有記憶（") + shown.candidates.length + " 筆）" }),
        h("div", {}, shown.candidates.map(m =>
          h("pre", { text: "#" + m.id + " · " + m.type + "\n" + m.content }))),
        section, note, controls,
        provider ? h("label", {}, consent, "我同意這次將遮蔽後的全文和上述既有記憶送至 " + name + "，並了解可能產生費用。") : "",
        h("div", { class: "import-actions" }, destination && confirm, button("返回修改", () => {
          discard();
          masks.focus();
        }), button("取消匯入", () => cancel.click())));
      if (!destination) {
        editChanges({ h, types, button, section, note, controls, draft: shown,
          submit: async changes => {
            output.inert = true;
            try {
              const result = await post("confirm", { ...request, confirm: token, changes });
              token = null;
              complete(result);
            } finally {
              output.inert = false;
            }
          } });
      }
      heading.focus({ preventScroll: true });
      window.scrollTo(0, 0);
    } catch (error) {
      status.textContent = error.message === "destination" ? "模型設定已變更，請確認建稿方式後重新預覽。"
        : error.body?.reason === "credentials" ? "無法讀取金鑰。請在終端機檢查金鑰設定，再重新預覽。"
        : error.message === "size" ? "請提供 1 到 65,536 位元組的文字。"
        : error.message === "422" ? "請檢查來源資訊。請使用有效日期和 HTTPS 永久連結，移除登入資訊、敏感文字和不必要的參數。"
        : "無法預覽。請確認來源是非空白的 UTF-8 文字，手動遮蔽項目合計不超過 50 項，每項最多 200 字。";
    } finally {
      inputs.disabled = false;
    }
  }

  function complete(result) {
    text.value = masks.value = file.value = "";
    inputs.remove();
    status.textContent = "草稿 #" + result.review_id + " 待審，尚未寫入正式記憶。";
    output.replaceChildren(review
      ? h("a", { class: "button primary", href: "#/reviews/" + result.review_id, text: "核對草稿與原文" })
      : h("p", { text: "請在終端機指定同一份資料庫，執行 review " + result.review_id + " 查看草稿。" }),
      button("繼續匯入", () => page.replaceWith(importPage(themes, h, source, types))));
  }

  async function stage(request) {
    if (!token) return;
    const confirm = token;
    token = null;
    inputs.disabled = true;
    output.replaceChildren();
    status.textContent = "正在等候 " + names[request.provider] + " 回覆。";
    status.scrollIntoView({ block: "center" });
    try {
      const result = await post("confirm", { ...request, confirm });
      complete(result);
    } catch (error) {
      inputs.disabled = false;
      inputs.hidden = false;
      if (error.message === "422" && (error.body?.reason === "quote" || error.body?.error === "Quote mismatch")) {
        const item = Number.isInteger(error.body.item) ? "第 " + (error.body.item + 1) + " 筆" : "";
        status.textContent = "模型整理的" + item + "引文與原文不符，整份草稿都沒儲存。輸入仍在本頁，可改用手動建稿或分段匯入。";
        output.replaceChildren(button("用這份資料手動建稿", () => {
          mode.value = "manual";
          showPreview();
        }, true));
        status.scrollIntoView({ block: "center" });
        return;
      }
      status.textContent = error.body?.reason === "provider"
        ? names[request.provider] + " 未建立草稿，也未轉送給其他模型。" + ({
          auth: "請檢查金鑰和模型權限。",
          quota: "已達用量或請求頻率上限，請檢查額度。",
          timeout: "等候回覆逾時，供應商仍可能計費。",
          network: "連線中斷，請確認網路狀態。",
          response: "回覆格式或引文範圍有誤，請分段匯入。",
          incomplete: "回覆不完整，請分段匯入。",
          limit: "資料量超過上限，請分段匯入。"
        }[error.body.code] || "請檢查服務狀態和模型設定。")
        : error.body?.reason === "credentials" ? "無法讀取金鑰。請在終端機檢查金鑰設定，再重新預覽。"
        : error.message === "409" ? "預覽已失效，請重新預覽。"
        : review ? "無法確認匯入結果。請先查看「待審草稿」，避免重複匯入。"
        : "無法確認匯入結果。請先用 CLI 的 review 檢查待審草稿。";
      status.scrollIntoView({ block: "center" });
    }
  }
  return page;
}

const requestReview = (action, body) => post(action, body, "review");

export async function reviewPage(id, shell, h, types, refresh) {
  const page = h("section", { class: "import-page import-output" });
  const back = h("a", { href: "#/reviews", text: "回待審草稿" });
  const heading = text => h("h1", { tabindex: "-1", text });
  const link = (href, text) => h("a", { class: "review-link", href, text });
  if (!id) {
    const { pending } = await requestReview("list", {});
    page.append(heading("待審草稿"), h("p", { class: "lede", text: pending.length
      ? "選一份草稿，核對原文和預計變更的內容。" : "目前沒有待審草稿。" }),
      ...pending.map(row => h("a", { class: "review-link", href: "#/reviews/" + row.id },
        ["草稿 #" + row.id, row.title, shell.themes.find(t => t.id === row.group_id)?.name]
          .filter(Boolean).join(" · "), " · 匯入於 ", timeNode(h, row.recorded_at), " ›")));
    if (shell.source.imports) page.append(link("#/import", "匯入新資料"));
    return page;
  }
  let draft;
  try {
    draft = await requestReview("detail", { id });
  } catch {
    page.append(back, heading("無法開啟草稿 #" + id),
      h("p", { text: "草稿可能已審核。請回清單查看，或確認本機服務仍在執行。" }));
    return page;
  }
  const meta = draft.metadata || {};
  const theme = shell.themes.find(t => t.id === draft.group_id);
  const section = h("div");
  const controls = h("div", { class: "import-actions" });
  const note = h("p", { role: "status" });
  page.append(back, heading("草稿 #" + id),
    h("p", { class: "lede" }, theme?.name, " · 匯入於 ", timeNode(h, draft.recorded_at)),
    h("h2", { text: meta.title || "來源" }),
    h("p", { text: [description(meta), meta.url].filter(Boolean).join(" · ") }),
    h("h3", { text: "遮蔽後的原文" }), h("pre", { text: draft.source }),
    section, note, controls);
  const button = (text, onclick, primary = false) => h("button", {
    type: "button", class: primary ? "button primary" : "button", text, onclick });

  function show(message = "") {
    const deferred = !shell.source.semantic && draft.changes.some(c => c.action !== "DUPLICATE");
    section.replaceChildren(h("div", {},
      h("h2", { text: "核准後的變更（" + draft.changes.length + " 筆）" }),
      draft.revisions > 0 && h("p", { class: "notice", text: "這份草稿已人工修改 " + draft.revisions + " 次，以下是目前的版本。" }),
      ...draft.changes.map(c => h("article", { class: "review-card" },
        h("h3", { text: actions[c.action] + (c.target_id ? " #" + c.target_id : "") + " · " + types[c.type] }),
        c.action === "ACCEPT" && h("p", { text: "封存原提案，另建一筆決策，兩筆互相連結。" }),
        c.action === "SUPERSEDE" && h("p", { text: "結束舊版的生效期間，另建新版。" }),
        c.action === "CORRECT" && h("p", { text: "保留原編號；沒有指定新生效日時，生效期間不變。更正原因：" + c.reason }),
        effectiveLine(c) && h("p", { class: "effective-line", text: effectiveLine(c) }),
        c.before && h("p", { text: "現有內容　" + c.before.content }),
        c.action !== "DUPLICATE" && h("p", { text: c.content }),
        h("strong", { text: "原文摘錄" }), h("pre", { text: c.quote }))),
      overlapNotice(),
      h("p", { class: "notice" }, "請核對每筆的類型、內容和引文。有錯可以先編輯草稿。只有選擇「提案通過」才會根據提案建立決策。",
        deferred && [h("br"), "目前未載入 E5。核准後可立即用關鍵字搜尋。",
          shell.source.can_rebuild && "向量索引可稍後補建。"])));
    reset(message);
  }
  function overlapNotice() {
    const lines = affectLines(draft.changes);
    return lines.length ? h("p", { class: "notice warn", role: "note", text:
      "這份草稿會改動過去的生效期間：" + lines.join("；") + "。" }) : null;
  }
  let overlapAsked = false;
  function reset(message = "") {
    note.textContent = message;
    const approve = button("核准整批", () => ask(true), true);
    controls.replaceChildren(approve, button("編輯草稿", edit), button("退回整批", () => ask(false)));
  }
  function ask(approve, message = "") {
    const confirmOverlap = approve && (affectLines(draft.changes).length > 0 || overlapAsked);
    const box = confirmOverlap && h("input", { type: "checkbox" });
    note.textContent = message || (approve
      ? "核准後會寫入知識庫，" + (shell.source.retention === "full" ? "並保留遮蔽後的全文。" : "只保留來源參照和摘錄。")
      : "退回後會清除草稿內容。若要重做，請重新匯入。");
    const go = button(approve ? "確認核准" : "確認退回", () => decide(approve, Boolean(box && box.checked)), true);
    if (box) {
      go.disabled = true;
      box.addEventListener("change", () => { go.disabled = !box.checked; });
    }
    controls.replaceChildren(box && h("label", { class: "overlap-confirm" }, box, "我已確認上述版本的生效期間要改動"),
      go, button("取消", () => reset()));
    (box || controls.lastChild).focus();
  }
  async function decide(approve, overlap = false) {
    controls.replaceChildren();
    note.textContent = "正在處理…";
    try {
      const body = { id, digest: draft.digest };
      if (approve && overlap) body.overlap = true;
      const result = await requestReview(approve ? "approve" : "reject", body);
      page.replaceChildren(back, heading("草稿 #" + id + (approve ? " 已核准" : " 已退回")),
        ...(result.pending > 0 ? [
          h("p", { class: "notice", text: `這批有 ${result.pending} 筆記憶待補向量索引，現在就能用關鍵字搜尋。` }),
          link("#/", "查看全庫索引進度"),
        ] : []),
        ...(result.memory_ids || []).map(key => link("#/memories/" + key, "查看記憶 #" + key)));
      page.querySelector("h1").focus();
      window.scrollTo(0, 0);
      await refresh();
    } catch (error) {
      if (error.message === "409" && error.body?.error === "Overlap unconfirmed") {
        overlapAsked = true;
        const ids = (error.body.affected || []).map(n => "#" + n).join("、");
        ask(true, "請先勾選確認受影響的版本：" + ids);
        return;
      }
      note.textContent = error.message === "409"
        ? staleMessage(error)
        : "無法確認結果。請回待審清單查看，再決定是否重試。";
      controls.replaceChildren(link("#/reviews", "查看待審草稿"));
    }
  }

  function edit() {
    editChanges({ h, types, button, section, note, controls, draft, cancel: () => show(),
      submit: async changes => {
        const result = await requestReview("revise", { id, digest: draft.digest, changes });
        draft = { ...draft, digest: result.digest, changes: result.changes, revisions: result.revisions };
        show("已儲存。審核摘要已更新，請再核對一次再核准。");
        section.querySelector("h2").scrollIntoView({ block: "start" });
      } });
  }
  show();
  return page;
}

const dayOf = ts => stamp(ts).slice(0, 10);

function effectiveLine(c) {
  if (c.action === "DUPLICATE") return null;
  const date = /^\d{4}-\d{2}-\d{2}$/.test(c.effective || "");
  const zone = c.timezone ? "（UTC" + c.timezone + "）" : "";
  if (c.action === "CORRECT") return date ? "生效日改為 " + c.effective + zone : null;
  if (c.effective === "unknown") return "生效日待確認，先以核准時間記錄。";
  return date ? "補登：自 " + c.effective + " 起生效" + zone : "核准時生效";
}

// Versions whose past period changes. Timestamps follow the display zone.
function affectLines(changes) {
  const when = ts => ts == null ? "（無）" : dayOf(ts);
  return changes.flatMap(c => c.affects || []).map(a => a.field === "valid_to"
    ? "#" + a.id + " 的結束日改為 " + when(a.after)
    : "#" + a.id + " 的開始日" + (a.before == null ? "" : "由 " + when(a.before) + " ") + "改為 " + when(a.after));
}

const actions = { ADD: "新增", DUPLICATE: "補上來源", CORRECT: "更正", SUPERSEDE: "取代", ACCEPT: "提案通過" };

function staleMessage(error) {
  const delta = error.body?.delta || {};
  const details = [["added", "新增"], ["ended", "已失效"], ["corrected", "更正"]]
    .filter(([key]) => delta[key]?.length)
    .map(([key, label]) => label + " #" + delta[key].join("、#")).join("，");
  return "主題內容已變更。" + (details ? details + "。" : "") + "請退回這份草稿後重新匯入。";
}

function editChanges({ h, types, button, section, note, controls, draft, cancel, submit }) {
  const creating = !draft.changes;
  // Editing sends the whole list back. The server checks every change again and issues a new digest.
  const problems = {
    shape: "請填寫類型、內容和原文摘錄。",
    quote: "原文摘錄必須逐字出自上方遮蔽後的原文，而且是連續的一段。",
    date: "生效日格式不對、晚於今天，或缺少時區。",
    overlap: "生效日必須晚於被取代版本（或前一版）的開始日。",
    repeated: "這筆和另一筆內容相同，或同樣的內容標了不同類型。",
    reason: "請填寫更正原因，最多 500 字。",
    target: "提案通過時請選原提案，其他動作請選同類型的記憶。每筆現有記憶只能對應一筆變更，新增則不能指定對象。",
    duplicate: "內容和現有記憶相同。請改成「補上來源」並選那筆記憶，或修改內容。",
    sensitive: "內容或更正原因看起來含有金鑰、IP、內部網址、客戶代碼或要遮蔽的文字。請改用原文裡的遮蔽代碼。",
    empty: "草稿至少要有一筆變更。全部都不要的話，請退回整批。",
  };
  const items = (draft.changes || []).map(({ quote, type, content, action, target_id, reason, effective, timezone }) =>
    ({ quote, type, content, action, target_id, reason, effective: effective || "", timezone }));
  // A dated item whose date is not filled in yet still counts as "specified date".
  const dating = new WeakSet(items.filter(i => i.effective && i.effective !== "unknown"));
  const modeOf = item => item.effective === "unknown" ? "unknown" : item.effective || dating.has(item) ? "date" : "";
  const clean = item => {
    const { effective, timezone, ...rest } = item;
    if (rest.action !== "CORRECT") delete rest.reason;
    if (rest.action !== "DUPLICATE" && effective) {
      rest.effective = effective;
      if (effective !== "unknown") rest.timezone = timezone || zoneOffset();
    }
    return rest;
  };
  const errors = new Map();
  const list = h("div");
  const draw = () => list.replaceChildren(...items.map(editor));
  const change = fn => () => { fn(); errors.clear(); draw(); };
  function editor(item, i) {
    const accepting = item.action === "ACCEPT";
    const kind = h("select", { disabled: accepting, onchange: change(() => {
      item.type = kind.value;
      if (item.action !== "ADD") item.target_id = 0;
    }) }, Object.entries(types).map(([key, name]) => h("option", { value: key, text: name })));
    kind.value = item.type;
    const action = h("select", { onchange: change(() => {
      item.action = action.value;
      item.target_id = 0;
      if (item.action === "ACCEPT") item.type = "DECISION";
      if (item.action !== "CORRECT") delete item.reason;
      if (item.action === "DUPLICATE") { item.effective = ""; dating.delete(item); }
      if (item.action === "CORRECT" && item.effective === "unknown") item.effective = "";
    }) },
      Object.entries(actions).map(([key, name]) => h("option", { value: key, text: name })));
    action.value = item.action;
    const options = draft.candidates.filter(m => m.type === (accepting ? "PROPOSAL" : item.type));
    const target = item.action !== "ADD" && h("select", { onchange: () => { item.target_id = Number(target.value); } },
      h("option", { value: "0", text: options.length ? "請選擇" : accepting ? "沒有待決提案" : "沒有同類型的現有記憶" }),
      options.map(m => h("option", { value: m.id, text: "#" + m.id + " " + m.content })));
    if (target) target.value = String(item.target_id);
    const content = h("textarea", { rows: 2, maxlength: 1000, oninput: () => { item.content = content.value; } });
    content.value = item.content;
    const reason = h("textarea", { rows: 2, maxlength: 500, oninput: () => { item.reason = reason.value; } });
    reason.value = item.reason || "";
    const candidate = item.target_id ? draft.candidates.find(m => m.id === item.target_id) : null;
    const startNote = candidate && candidate.valid_from != null && h("p", { class: "field-note",
      text: "#" + candidate.id + " 目前自 " + dayOf(candidate.valid_from) + " 起生效" });
    const hint = h("p", { class: "field-hint" });
    const check = () => {
      hint.textContent = !item.quote || (item.quote.trim() && draft.source.includes(item.quote)) ? "" : problems.quote;
    };
    const quote = h("textarea", { rows: 2, maxlength: 2000, oninput: () => { item.quote = quote.value; check(); } });
    quote.value = item.quote;
    check();
    return h("fieldset", { class: "review-card review-edit" },
      h("legend", { text: "第 " + (i + 1) + " 筆" }),
      errors.has(i) && h("p", { class: "field-error", role: "alert", text: errors.get(i) }),
      h("div", { class: "review-edit-row" }, h("label", {}, "類型", kind), h("label", {}, "動作", action),
        target && h("label", {}, accepting ? "原提案" : "現有記憶", target)),
      accepting && h("p", { text: "核准後會封存原提案，並新增一筆決策。請摘錄團隊通過提案的原文。" }),
      item.action === "SUPERSEDE" && h("p", { text: "做法改變時才取代舊版。只要修正誤植，請選「更正」。" }),
      startNote,
      item.action === "CORRECT" && h("label", {}, "更正原因（保留原編號；沒有指定新生效日時，生效期間不變）", reason),
      timing(item),
      h("label", {}, item.action === "DUPLICATE" ? "內容（補上來源時，現有內容不會改變）" : "內容", content),
      h("label", {}, "原文摘錄", quote), hint,
      h("div", { class: "import-actions" },
        button("拆成兩筆", change(() => {
          const copy = { ...item, action: "ADD", target_id: 0, reason: undefined };
          if (dating.has(item)) dating.add(copy);
          items.splice(i + 1, 0, copy);
        })),
        i + 1 < items.length && button("與下一筆合併", change(() => merge(i))),
        button("刪除這筆", change(() => items.splice(i, 1)))));
  }
  function timing(item) {
    if (item.action === "DUPLICATE") return null;
    const correcting = item.action === "CORRECT";
    const pick = h("select", { onchange: change(() => {
      dating.delete(item);
      item.effective = "";
      if (pick.value === "unknown") item.effective = "unknown";
      if (pick.value === "date") dating.add(item);
    }) },
      h("option", { value: "", text: correcting ? "不變更" : "核准時生效" }),
      h("option", { value: "date", text: "指定日期" }),
      !correcting && h("option", { value: "unknown", text: "待確認" }));
    pick.value = modeOf(item);
    const mode = pick.value;
    const note = h("p", { class: "field-note" });
    const zone = () => item.timezone || zoneOffset();
    const date = mode === "date" && h("input", { type: "date", "aria-label": "生效日", value: /^\d{4}-/.test(item.effective) ? item.effective : null,
      max: todayAt(zone()), oninput: () => { item.effective = date.value; item.timezone = zone(); } });
    if (date) item.timezone = zone();
    const refresh = () => {
      if (!note.isConnected) return document.querySelector("#timezone").removeEventListener("change", refresh);
      if (date) {
        item.timezone = zoneOffset();
        date.max = todayAt(item.timezone);
        note.textContent = "以" + zoneName(item.timezone) + " 計算，不能晚於今天。";
      }
    };
    note.textContent = mode === "unknown" ? "生效日待確認，先以核准時間記錄。"
      : date ? "以" + zoneName(zone()) + " 計算，不能晚於今天。"
      : correcting ? "生效期間不變。" : "核准時生效。";
    if (date) document.querySelector("#timezone").addEventListener("change", refresh);
    return h("div", { class: "review-edit-row" },
      h("label", {}, "生效時間", pick), date && h("label", {}, "生效日", date), note);
  }
  function merge(i) {
    const [a, b] = items.slice(i, i + 2);
    const source = draft.source, x = source.indexOf(a.quote), y = source.indexOf(b.quote);
    let quote = a.quote;
    if (a.quote && b.quote && x >= 0 && y >= 0) {
      const span = source.slice(Math.min(x, y), Math.max(x + a.quote.length, y + b.quote.length));
      if (span.length <= 2000) quote = span;
    }
    const end = a.content.trim();
    const gap = /[。！？；.!?;]$/.test(end) ? "" : /[\u2e80-\u9fff\uff00-\uffef]$/.test(end) ? "；" : " ";
    items.splice(i, 2, { ...a, content: end + gap + b.content.trim(), quote });
  }
  function blankItem() {
    return { quote: "", type: "DECISION", content: "", action: "ADD", target_id: 0 };
  }
  function add() {
    items.push(blankItem());
    errors.clear();
    draw();
    list.lastChild.querySelector("textarea").focus();
  }
  function flag(message) {
    draw();
    note.textContent = message;
    (list.querySelector(".field-error") || note).scrollIntoView({ block: "center" });
  }
  function buttons() {
    controls.replaceChildren(button(creating ? "確認建立草稿" : "儲存修改", save, true));
    if (!creating) controls.append(button("放棄修改", cancel));
  }
  async function save() {
    errors.clear();
    if (!items.length) return flag("請至少填寫一筆變更。");
    if (items.length > 32) return flag("每份草稿最多 32 筆變更。");
    items.forEach((item, i) => {
      const date = modeOf(item) === "date";
      if (!item.content.trim() || !item.quote.trim()) errors.set(i, problems.shape);
      else if (date && (!/^\d{4}-\d{2}-\d{2}$/.test(item.effective) || item.effective > todayAt(item.timezone || zoneOffset())))
        errors.set(i, problems.date);
      else if (item.action === "CORRECT" && !item.reason?.trim()) errors.set(i, problems.reason);
      else if (!draft.source.includes(item.quote)) errors.set(i, problems.quote);
      else if (item.action !== "ADD" && !item.target_id) errors.set(i, problems.target);
    });
    if (errors.size) return flag("有 " + errors.size + " 筆需要修正，尚未儲存。");
    controls.replaceChildren();
    note.textContent = "正在重新檢查…";
    try {
      await submit(items.map(clean));
    } catch (error) {
      const { item, reason } = error.body || {};
      if (error.message === "422" && Number.isInteger(item)) errors.set(item, problems[reason] || problems.shape);
      buttons();
      flag(error.message === "422" ? (Number.isInteger(item) ? "第 " + (item + 1) + " 筆需要修正，尚未儲存。"
        : problems[reason] || problems.shape)
        : creating ? (error.message === "409" ? "預覽已失效，請複製填好的內容再重新預覽。" : "無法確認建稿結果，請先查看待審清單。")
        : error.message === "409" ? staleMessage(error)
        : "無法儲存。草稿可能已在別處修改或審核，請回待審清單重新開啟。");
    }
  }
  section.replaceChildren(h("h2", { text: creating ? "填寫草稿" : "編輯草稿" }),
    h("p", { text: creating ? "請填寫內容，並從遮蔽後的原文複製一段作為摘錄。每份草稿最多 32 筆。" : "可以改類型、動作、內容和原文摘錄，也能拆分、合併、刪除或新增。摘錄要逐字出自上方的遮蔽後原文。儲存後會重新檢查每一筆，原本的審核摘要隨即失效。" }),
    list, h("div", { class: "import-actions" }, button("新增一筆", add)));
  buttons();
  note.textContent = "";
  if (creating) items.push(blankItem());
  draw();
  if (!creating) section.querySelector("h2").scrollIntoView({ block: "start" });
}
