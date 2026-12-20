// Only instants use the display zone. A date printed on a source is a calendar date.
const clocks = new Map(["Asia/Taipei", "UTC"].map(timeZone => [timeZone,
  new Intl.DateTimeFormat("sv-SE", { timeZone, year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" })]));

export function stamp(ts) {
  if (ts == null) return "";
  return clocks.get(document.querySelector("#timezone").value).format(ts * 1000);
}

// Offsets match the #timezone options. The API takes an offset string for backdated dates.
export const OFFSETS = { "Asia/Taipei": "+08:00", UTC: "+00:00" };

export function zoneOffset() {
  return OFFSETS[document.querySelector("#timezone").value] || "+00:00";
}

export function zoneName(offset) {
  return offset === "+08:00" ? "臺灣時間 UTC+08:00" : "UTC" + offset;
}

// Today's calendar date at a fixed offset such as "+08:00".
export function todayAt(offset) {
  const sign = offset.startsWith("-") ? -1 : 1;
  const [hours, minutes] = offset.slice(1).split(":").map(Number);
  return new Date(Date.now() + sign * (hours * 60 + minutes) * 60000).toISOString().slice(0, 10);
}

export function timeNode(h, ts) {
  return h("time", { "data-ts": ts, text: stamp(ts) });
}

export const kinds = { meeting: "會議紀錄", chat: "群組討論", announcement: "主管公告",
  document: "文件", slack: "Slack 訊息", jira: "Jira 議題", confluence: "Confluence 頁面", other: "其他" };

export function sourceForm(h) {
  const fields = {
    title: h("input", { type: "text", maxlength: 200, placeholder: "例如產品開發週會" }),
    kind: h("select", {}, h("option", { value: "", text: "依連結辨識或自行選擇" }),
      Object.entries(kinds).map(([value, text]) => h("option", { value, text }))),
    date: h("input", { type: "date" }),
    author: h("input", { type: "text", maxlength: 160, placeholder: "例如產品部或頻道名稱" }),
    url: h("input", { type: "url", maxlength: 2048, placeholder: "https://…" }),
    location: h("input", { type: "text", maxlength: 200, placeholder: "例如第 3 頁或 14:30 的訊息" }),
  };
  for (const field of Object.values(fields)) {
    field.autocomplete = "off";
    field.spellcheck = false;
  }
  const form = h("section", { class: "source-fields" },
    h("h2", { text: "來源資訊（選填）" }),
    h("p", { class: "fine", text: "核准後會顯示在來源頁，不會附在模型請求中。請勿填入密碼或私人分享權杖。" }),
    h("div", { class: "source-grid" },
      h("label", {}, "來源名稱", fields.title), h("label", {}, "來源類型", fields.kind),
      h("label", {}, "討論或發布日期", fields.date), h("label", {}, "團隊或發布者", fields.author)),
    h("label", {}, "原文連結", fields.url),
    h("p", { class: "fine", text: "可貼上 Slack、Jira、Confluence 等服務的 HTTPS 永久連結。請移除追蹤參數，不接受內部網址或檔案路徑。" }),
    h("label", {}, "原文位置", fields.location));
  return { form, values: () => Object.fromEntries(Object.entries(fields).map(([k, el]) => [k, el.value])) };
}

export function sourceName(s) {
  return s.metadata.title || s.metadata.key || s.reference || "來源 #" + s.id;
}

export function description(meta) {
  return [kinds[meta.kind], meta.date, meta.author, meta.key, meta.location].filter(Boolean).join(" · ");
}

export function originalLink(h, meta) {
  if (!meta.url || !meta.url.startsWith("https://")) return null;
  const url = new URL(meta.url);
  if (url.protocol !== "https:" || url.username || url.password) return null;
  return h("a", { class: "original", href: url.href, target: "_blank", rel: "noopener noreferrer",
    referrerpolicy: "no-referrer", text: "開啟原文 ↗ " + url.hostname });
}

export function sourceIndex(h, sources) {
  const list = h("ul", { class: "list source-index" });
  const count = h("p", { role: "status", class: "result-meta" });
  const input = h("input", { type: "search", autocomplete: "off", "aria-label": "搜尋來源",
    placeholder: "搜尋名稱、日期、團隊或議題編號", class: "source-filter" });
  function update() {
    const q = input.value.trim().toLowerCase();
    const matches = sources.filter(s => [sourceName(s), description(s.metadata), s.reference, "#" + s.id,
      s.metadata.url].join(" ").toLowerCase().includes(q));
    count.textContent = matches.length ? matches.length + " 份來源" : "找不到符合的來源。";
    list.replaceChildren(...matches.map(s => h("li", {},
      h("a", { href: "#/sources/" + s.id },
        h("span", {}, h("strong", { text: sourceName(s) }),
          h("small", { text: description(s.metadata) || "未填來源資訊" })),
        h("span", { class: "meta", text: s.memory_count + " 筆記憶 ›" })))));
  }
  input.addEventListener("input", update);
  update();
  return h("section", {}, h("h1", { tabindex: "-1", text: "來源" }),
    h("p", { class: "lede", text: "依收錄時間列出記憶引用的來源。點開可查看相關決策、提案與舊版本。" }),
    input, count, list);
}

// The file is supplied by the reader. No path, file bytes or computed digest leave the browser.
export function localOriginal(h, expected) {
  if (!expected) return null;
  const file = h("input", { type: "file", "aria-label": "選取原始文字檔" });
  const result = h("div", { role: "status" });
  const clear = h("button", { type: "button", class: "button", text: "關閉原文", onclick: () => {
    file.value = "";
    result.replaceChildren();
  } });
  file.addEventListener("change", async () => {
    result.replaceChildren();
    const chosen = file.files[0];
    if (!chosen) return;
    try {
      if (chosen.size > 65536) throw new Error();
      const bytes = await chosen.arrayBuffer();
      const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
      const hex = Array.from(digest, n => n.toString(16).padStart(2, "0")).join("");
      if (file.files[0] !== chosen) return;
      if (hex !== expected) {
        result.textContent = "SHA-256 不符，請選取匯入當時的版本。";
        return;
      }
      const text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
      result.replaceChildren(h("p", { text: "SHA-256 相符。以下是你選取的未遮蔽原文。" }),
        h("pre", { text }), clear);
    } catch {
      result.textContent = "無法核對，請選取不超過 64 KiB 的 UTF-8 原始文字檔。";
    }
  });
  return h("details", { class: "local-original" }, h("summary", { text: "核對本機原始檔" }),
    h("p", { text: "選取匯入時的文字檔。瀏覽器會在這台電腦比對 SHA-256，相符才顯示未遮蔽的原文。檔案不會上傳。" }),
    file, result);
}
