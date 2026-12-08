"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function debounce(fn, ms) {
  let t;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}

async function getJSON(url, opts) {
  const r = await fetch(url, opts);
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
}

// Phím "/" để nhảy vào ô tìm kiếm
document.addEventListener("keydown", (e) => {
  if (e.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) {
    const i = $("input[type=search]");
    if (i) { e.preventDefault(); i.focus(); i.select(); }
  }
});

/** Ô gợi ý tên thuốc dùng chung. onPick(item) khi chọn; onEnter(text) khi Enter không chọn. */
function attachSuggest(input, list, onPick, onEnter) {
  let items = [], idx = -1;
  const render = () => {
    if (!items.length) { list.hidden = true; return; }
    list.innerHTML = items.map((it, i) =>
      `<li class="${i === idx ? "on" : ""}" data-i="${i}"><b>${esc(it.title)}</b>` +
      `<span>${esc((it.ingredients || []).join(", "))} · ${esc(it.category)}</span></li>`).join("");
    list.hidden = false;
  };
  const load = debounce(async () => {
    const q = input.value.trim();
    if (q.length < 2) { items = []; render(); return; }
    try { items = await getJSON(`/api/suggest?q=${encodeURIComponent(q)}`); } catch { items = []; }
    idx = -1; render();
  }, 120);
  input.addEventListener("input", load);
  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" && items.length) { idx = (idx + 1) % items.length; render(); e.preventDefault(); }
    else if (e.key === "ArrowUp" && items.length) { idx = (idx - 1 + items.length) % items.length; render(); e.preventDefault(); }
    else if (e.key === "Enter") {
      e.preventDefault();
      if (idx >= 0 && items[idx]) onPick(items[idx]); else if (onEnter) onEnter(input.value.trim());
      items = []; render();
    } else if (e.key === "Escape") { items = []; render(); }
  });
  list.addEventListener("mousedown", (e) => {
    const li = e.target.closest("li"); if (!li) return;
    e.preventDefault(); onPick(items[+li.dataset.i]); items = []; render();
  });
  input.addEventListener("blur", () => setTimeout(() => { list.hidden = true; }, 150));
}

/* ------------------------------------------------------------------ Tìm kiếm */
function initSearch() {
  const q = $("#q"), cat = $("#category"), smart = $("#smart");
  const state = { section: "", offset: 0, limit: 20 };
  const params = new URLSearchParams(location.search);
  q.value = params.get("q") || "";
  cat.value = params.get("category") || "";
  state.section = params.get("section") || "";
  state.offset = +(params.get("offset") || 0);
  if (params.get("smart") === "0") smart.checked = false;

  const setChip = () => $$("#section-chips .chip").forEach((c) => c.classList.toggle("active", c.dataset.section === state.section));
  setChip();

  let seq = 0;
  async function run(pushUrl = true) {
    const my = ++seq;
    const p = new URLSearchParams();
    if (q.value) p.set("q", q.value);
    if (cat.value) p.set("category", cat.value);
    if (state.section) p.set("section", state.section);
    if (state.offset) p.set("offset", state.offset);
    if (!smart.checked) p.set("smart", "0");
    if (pushUrl) history.replaceState(null, "", p.toString() ? `/?${p}` : "/");
    p.set("limit", state.limit);
    const t0 = performance.now();
    let data;
    try { data = await getJSON(`/api/search?${p}`); }
    catch (e) { $("#status").innerHTML = `<p class="warn">Lỗi: ${esc(e.message)}</p>`; return; }
    if (my !== seq) return;
    renderResults(data, Math.round(performance.now() - t0));
  }
  const runSoon = debounce(() => { state.offset = 0; run(); }, 180);

  function renderResults(d, ms) {
    const st = [];
    if (d.mode === "browse") st.push(`Danh mục: <b>${d.total}</b> thuốc`);
    else st.push(`<b>${d.total}</b> thuốc phù hợp <span class="muted">(${ms} ms)</span>`);
    if (d.section_label) st.push(`trong mục <b>${esc(d.section_label)}</b>${d.section_auto ? " <span class='muted'>(tự nhận diện)</span>" : ""}`);
    const corr = Object.entries(d.corrections || {});
    if (corr.length) st.push(`· đã tự sửa: ${corr.map(([a, b]) => `<s>${esc(a)}</s> → <b>${esc(b)}</b>`).join(", ")}`);
    if (d.mode === "any") st.push(`· <span class="muted">không có thuốc chứa đủ mọi từ, hiển thị kết quả gần đúng</span>`);
    $("#status").innerHTML = st.join(" ");

    const qq = encodeURIComponent(q.value);
    $("#results").innerHTML = d.results.map((r) => `
      <article class="card">
        <div class="card-head">
          <a class="title" href="/thuoc/${r.id}?q=${qq}">${r.title_html}</a>
          <span class="cat">${esc(r.category)}</span>
        </div>
        <div class="meta">${r.ingredients.length ? `<span>Hoạt chất: ${esc(r.ingredients.join(", "))}</span>` : ""}
          ${r.atc ? `<span>ATC: ${esc(r.atc)}</span>` : ""}</div>
        ${r.hits.map((h) => `<div class="hit"><a class="sec-label" href="/thuoc/${r.id}?q=${qq}#sec-${h.section}">${esc(h.label)}</a>
          <p>${h.snippet}</p></div>`).join("")}
      </article>`).join("") || (d.mode !== "browse" ? `<p class="empty">Không tìm thấy. Thử bỏ bớt từ, gõ tên hoạt chất, hoặc chọn "Mọi mục".</p>` : "");

    const pages = Math.ceil(d.total / d.limit), cur = Math.floor(d.offset / d.limit);
    $("#pager").innerHTML = pages > 1 ? `
      <button ${cur === 0 ? "disabled" : ""} data-off="${(cur - 1) * d.limit}">‹ Trước</button>
      <span>Trang ${cur + 1}/${pages}</span>
      <button ${cur >= pages - 1 ? "disabled" : ""} data-off="${(cur + 1) * d.limit}">Sau ›</button>` : "";
  }

  $("#pager").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-off]"); if (!b) return;
    state.offset = +b.dataset.off; run(); window.scrollTo({ top: 0, behavior: "smooth" });
  });
  $("#section-chips").addEventListener("click", (e) => {
    const c = e.target.closest(".chip"); if (!c) return;
    state.section = c.dataset.section; state.offset = 0; setChip(); run();
  });
  q.addEventListener("input", runSoon);
  cat.addEventListener("change", () => { state.offset = 0; run(); });
  smart.addEventListener("change", () => { state.offset = 0; run(); });
  attachSuggest(q, $("#suggest"), (it) => { location.href = `/thuoc/${it.id}`; }, () => { state.offset = 0; run(); });
  run(false);
}

/* -------------------------------------------------------------- Trang thuốc */
function initDrugPage() {
  // Liên kết #sec-<key> từ trang kết quả -> mục tương ứng đầu tiên
  if (location.hash.startsWith("#sec-")) {
    const el = $(`.sec[data-key="${CSS.escape(location.hash.slice(5))}"]`);
    if (el) { el.scrollIntoView(); el.classList.add("flash"); }
  } else {
    const m = $(".sec mark"); if (m) m.scrollIntoView({ block: "center" });
  }
  const box = $("#find-in-page");
  const original = new Map($$(".sec-body").map((b) => [b, b.innerHTML]));
  const fold = (s) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/đ/g, "d").replace(/Đ/g, "D").toLowerCase();
  box.addEventListener("input", debounce(() => {
    const term = fold(box.value.trim());
    let first = null;
    for (const [b, htmlOrig] of original) {
      if (!term) { b.innerHTML = htmlOrig; continue; }
      const text = b.textContent, f = fold(text);
      if (f.length !== text.length) { b.innerHTML = htmlOrig; continue; }
      let out = "", last = 0, i;
      while ((i = f.indexOf(term, last)) >= 0) {
        out += esc(text.slice(last, i)) + `<mark>${esc(text.slice(i, i + term.length))}</mark>`;
        last = i + term.length;
      }
      b.innerHTML = out + esc(text.slice(last));
      first = first || b.querySelector("mark");
    }
    if (first) first.scrollIntoView({ block: "center", behavior: "smooth" });
  }, 200));
}

/* ------------------------------------------------------- Kiểm tra tương tác */
function initInteractions() {
  const input = $("#inter-input"), list = $("#inter-suggest"), tags = $("#inter-items"), runBtn = $("#inter-run");
  const items = []; // {key, label}
  const draw = () => {
    tags.innerHTML = items.map((it, i) => `<span class="tag">${esc(it.label)} <a href="#" data-i="${i}" title="Bỏ">×</a></span>`).join("");
    runBtn.disabled = items.length < 2;
  };
  const add = (key, label) => {
    if (!key || items.some((x) => x.key === key) || items.length >= 10) return;
    items.push({ key, label }); input.value = ""; draw();
  };
  tags.addEventListener("click", (e) => {
    const a = e.target.closest("a[data-i]"); if (!a) return;
    e.preventDefault(); items.splice(+a.dataset.i, 1); draw();
  });
  attachSuggest(input, list, (it) => add(`id:${it.id}`, it.title), (txt) => txt && add(txt, txt));

  const addId = new URLSearchParams(location.search).get("add");
  if (addId) getJSON(`/api/drugs/${encodeURIComponent(addId)}`).then((d) => add(`id:${d.id}`, d.title)).catch(() => {});

  const LV = { cao: ["Cao", "lv-high"], trung_binh: ["Trung bình", "lv-mid"], thong_tin: ["Thông tin", "lv-info"], none: ["Không tìm thấy đề cập", "lv-none"] };
  runBtn.addEventListener("click", async () => {
    runBtn.disabled = true;
    let d;
    try {
      d = await getJSON("/api/interactions", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ items: items.map((x) => x.key) }) });
    } catch (e) { $("#inter-results").innerHTML = `<p class="warn">Lỗi: ${esc(e.message)}</p>`; runBtn.disabled = false; return; }
    runBtn.disabled = false;
    $("#inter-results").innerHTML = d.pairs.map((p) => {
      const [txt, cls] = LV[p.level];
      const link = (x) => x.drug_id ? `<a href="/thuoc/${x.drug_id}">${esc(x.label)}</a>` : `<span>${esc(x.label)}</span> <small class="muted">(ngoài kho)</small>`;
      return `<article class="card pair ${cls}">
        <div class="card-head"><div class="title">${link(p.a)} <span class="muted">+</span> ${link(p.b)}</div><span class="level ${cls}">${txt}</span></div>
        ${p.duplicate.length ? `<p class="warn">⚠ Trùng hoạt chất: <b>${esc(p.duplicate.join(", "))}</b> — nguy cơ trùng lặp điều trị / quá liều.</p>` : ""}
        ${!p.checked ? `<p class="muted">Cả hai đều không có tờ HDSD trong kho nên không thể kiểm tra.</p>` : ""}
        ${p.findings.map((f) => `<div class="hit"><span class="sec-label lv-${f.severity}">${esc(f.source)} · ${esc(f.label)}</span><p>${f.excerpt}</p></div>`).join("")}
      </article>`;
    }).join("");
  });
  draw();
}

/* ----------------------------------------------------------------- So sánh */
function initCompare(ids) {
  const go = (list) => { location.href = `/so-sanh?ids=${list.join(",")}`; };
  attachSuggest($("#cmp-input"), $("#cmp-suggest"), (it) => {
    if (!ids.includes(it.id) && ids.length < 4) go([...ids, it.id]);
  });
  $$("[data-remove]").forEach((a) => a.addEventListener("click", (e) => {
    e.preventDefault(); go(ids.filter((x) => x !== +a.dataset.remove));
  }));
}
