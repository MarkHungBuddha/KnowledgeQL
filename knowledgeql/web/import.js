import { description, sourceForm } from "./sources.js";

// Keep original bytes in this page only. The server receives no path or filename.
async function post(action, body, scope = "import") {
  const response = await fetch("/api/" + scope + "/" + action, {
    method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-KnowledgeQL": scope },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw new Error(String(response.status));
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

export function importPage(themes, h, review) {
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
    h("div", { class: "import-actions" }, preview, cancel));
  const page = h("div", { class: "import-page" },
    h("a", { href: "#/", text: "回總覽" }),
    h("h1", { tabindex: "-1", text: "匯入草稿" }),
    inputs, status, output);
  inputs.prepend(h("p", { class: "lede", text: "預覽時，原文只送到這台電腦上的 KnowledgeQL，在記憶體中遮蔽。確認後才送給本機模型。檔案參照統一記為 web-import.txt。" }));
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
      const shown = await post("preview", request);
      if (!page.isConnected) return;
      token = shown.confirm;
      inputs.hidden = true;
      const summary = Object.entries(shown.masked).map(([k, n]) => labels[k] + " " + n + " 組");
      const heading = h("h2", { tabindex: "-1", text: "核對要送出的內容" });
      const destination = shown.destination;
      const confirm = button("確認送出並建立草稿", () => stage(request), true);
      status.textContent = "尚未呼叫模型或儲存草稿。請在 10 分鐘內確認。";
      output.replaceChildren(heading,
        h("p", {}, group.selectedOptions[0].textContent, " · ", destination.model,
          h("br"), h("code", { text: destination.url })),
        h("p", { class: "notice" }, "待審草稿會保留遮蔽後的全文。核准後",
          shown.retention === "full" ? "仍保留遮蔽後的全文。" : "只留來源參照、SHA-256 和摘錄。",
          "請檢查有沒有漏遮的文字，並確認本機模型不會轉送資料。"),
        h("h3", { text: "來源資訊（不送給模型）" }),
        h("pre", { text: [shown.metadata.title, description(shown.metadata), shown.metadata.url]
          .filter(Boolean).join("\n") || "未填寫" }),
        h("h3", { text: "遮蔽後的原文" }), h("pre", { text: shown.source }),
        h("details", {}, h("summary", { text: summary.join("、") || "沒有找到需要遮蔽的文字" }),
          h("ul", {}, shown.findings.map(f => h("li", { text:
            (f.where === "source" ? "原文" : f.where.startsWith("source.") ? "來源資訊" : f.where.replace("memory ", "記憶 #")) +
            " 第 " + f.line + " 行 · " + f.placeholder + "（" + f.chars + " 字）" })))),
        h("h3", { text: "一起送出的既有記憶（" + shown.candidates.length + " 筆）" }),
        h("div", {}, shown.candidates.map(m =>
          h("pre", { text: "#" + m.id + " · " + m.type + "\n" + m.content }))),
        h("div", { class: "import-actions" }, confirm, button("返回修改", () => {
          discard();
          masks.focus();
        }), button("取消匯入", () => cancel.click())));
      heading.focus({ preventScroll: true });
      window.scrollTo(0, 0);
    } catch (error) {
      status.textContent = error.message === "size" ? "請提供 1 到 65,536 位元組的文字。"
        : error.message === "422" ? "請檢查來源資訊。請使用有效日期和 HTTPS 永久連結，移除登入資訊、敏感文字和不必要的參數。"
        : "無法預覽。請確認來源是非空白的 UTF-8 文字，手動遮蔽項目合計不超過 50 項，每項最多 200 字。";
    } finally {
      inputs.disabled = false;
    }
  }

  async function stage(request) {
    if (!token) return;
    const confirm = token;
    token = null;
    inputs.disabled = true;
    output.replaceChildren();
    status.textContent = "已確認，正在等候本機模型回覆。";
    status.scrollIntoView({ block: "center" });
    try {
      const result = await post("confirm", { ...request, confirm });
      text.value = masks.value = file.value = "";
      inputs.remove();
      status.textContent = "草稿 #" + result.review_id + " 待審，尚未寫入正式記憶。";
      output.replaceChildren(review
        ? h("a", { class: "button primary", href: "#/reviews/" + result.review_id, text: "核對草稿與原文" })
        : h("p", { text: "請在終端機指定同一份資料庫，執行 review " + result.review_id + " 查看草稿。" }),
        button("繼續匯入", () => page.replaceWith(importPage(themes, h, review))));
    } catch (error) {
      inputs.disabled = false;
      inputs.hidden = false;
      status.textContent = error.message === "409" ? "預覽已失效，請重新預覽。"
        : error.message === "422" ? "模型的引文和原文不符，未建立草稿。請核對文字或分段匯入。"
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
      ...pending.map(row => link("#/reviews/" + row.id, ["草稿 #" + row.id, row.title,
        shell.themes.find(t => t.id === row.group_id)?.name,
        new Date(row.recorded_at * 1000).toLocaleString("zh-TW")].filter(Boolean).join(" · ") + " ›")));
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
  const changes = draft.changes;
  const disabled = !shell.source.semantic && changes.some(c => c.action !== "DUPLICATE");
  const labels = { ADD: "新增", DUPLICATE: "補上來源", SUPERSEDE: "取代" };
  const controls = h("div", { class: "import-actions" });
  const note = h("p", { role: "status" });
  page.append(back, heading("草稿 #" + id),
    h("p", { class: "lede", text: [theme?.name, new Date(draft.recorded_at * 1000).toLocaleString("zh-TW")].join(" · ") }),
    h("h2", { text: meta.title || "來源" }),
    h("p", { text: [description(meta), meta.url].filter(Boolean).join(" · ") }),
    h("h3", { text: "遮蔽後的原文" }), h("pre", { text: draft.source }),
    h("h2", { text: "核准後的變更（" + changes.length + " 筆）" }),
    ...changes.map(c => h("article", { class: "review-card" },
      h("h3", { text: labels[c.action] + (c.target_id ? " #" + c.target_id : "") + " · " + types[c.type] }),
      c.before && h("p", { text: "現有內容　" + c.before.content }),
      c.action !== "DUPLICATE" && h("p", { text: c.content }),
      h("strong", { text: "原文摘錄" }), h("pre", { text: c.quote }))),
    h("p", { class: "notice", text: disabled
      ? "新增或取代記憶需要本機 E5。請用 --model 指定相容的模型目錄，再啟動網頁。"
      : "請核對每筆的類型、內容和引文。整批核准後，提案仍是提案。" }),
    note, controls);
  const button = (text, onclick, primary = false) => h("button", {
    type: "button", class: primary ? "button primary" : "button", text, onclick });
  function reset() {
    note.textContent = "";
    const approve = button("核准整批", () => ask(true), true);
    approve.disabled = disabled;
    controls.replaceChildren(approve, button("退回整批", () => ask(false)));
  }
  function ask(approve) {
    note.textContent = approve
      ? "核准後會寫入知識庫，" + (shell.source.retention === "full" ? "並保留遮蔽後的全文。" : "只保留來源參照和摘錄。")
      : "退回後會清除草稿內容。若要重做，請重新匯入。";
    controls.replaceChildren(button(approve ? "確認核准" : "確認退回", () => decide(approve), true),
      button("取消", reset));
    controls.lastChild.focus();
  }
  async function decide(approve) {
    controls.replaceChildren();
    note.textContent = "正在處理…";
    try {
      const result = await requestReview(approve ? "approve" : "reject", { id, digest: draft.digest });
      page.replaceChildren(back, heading("草稿 #" + id + (approve ? " 已核准" : " 已退回")),
        ...(result.memory_ids || []).map(key => link("#/memories/" + key, "查看記憶 #" + key)));
      page.querySelector("h1").focus();
      window.scrollTo(0, 0);
      await refresh();
    } catch (error) {
      note.textContent = error.message === "409"
        ? "主題內容已變更，無法核准。請回清單重新開啟這份草稿，退回後再匯入。"
        : "無法確認結果。請回待審清單查看，再決定是否重試。";
      controls.replaceChildren(link("#/reviews", "查看待審草稿"));
    }
  }
  reset();
  return page;
}
