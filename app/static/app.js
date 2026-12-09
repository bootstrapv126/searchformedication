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
    showAIBox(d.mode === "browse" ? "" : q.value);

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

/* ------------------------------------------------------ Hồ sơ bệnh nhân */
const PT_KEY = "patient_profile_v1";
const NUM_FIELDS = ["age", "weight", "height", "scr", "gfr", "bilirubin", "albumin", "inr"];

function loadPatient() {
  try { return JSON.parse(localStorage.getItem(PT_KEY) || "null"); } catch { return null; }
}
function savePatient(p) {
  if (p) localStorage.setItem(PT_KEY, JSON.stringify(p)); else localStorage.removeItem(PT_KEY);
  updatePatientBadge();
}
function patientIsEmpty(p) {
  return !p || (["age", "weight", "scr", "gfr"].every((k) => p[k] == null) && (!p.hepatic || p.hepatic === "unknown") && !p.sex);
}
function readForm(form) {
  const p = {};
  for (const el of form.elements) {
    if (!el.name) continue;
    if (el.type === "checkbox") p[el.name] = el.checked;
    else if (NUM_FIELDS.includes(el.name)) p[el.name] = el.value === "" ? null : +String(el.value).replace(",", ".");
    else p[el.name] = el.value || null;
  }
  p.age_unit = p.age_unit || "nam"; p.scr_unit = p.scr_unit || "umol"; p.bili_unit = p.bili_unit || "umol";
  p.hepatic = p.hepatic || "unknown";
  if (p.sex === "M") { p.pregnant = false; p.breastfeeding = false; }
  return p;
}
function fillForm(form, p) {
  if (!p) { form.reset(); return; }
  for (const el of form.elements) {
    if (!el.name || !(el.name in p)) continue;
    if (el.type === "checkbox") el.checked = !!p[el.name];
    else el.value = p[el.name] ?? "";
  }
  toggleFemale(form);
}
function toggleFemale(form) {
  const box = $(".female-only", form);
  if (box) box.hidden = form.elements.sex.value !== "F";
}
const n = (x, d = 1) => x == null ? "?" : (+x).toLocaleString("vi-VN", { maximumFractionDigits: d });

function patientSummary(p) {
  if (patientIsEmpty(p)) return "";
  const s = [];
  if (p.age != null) s.push(`${n(p.age)} ${p.age_unit === "thang" ? "tháng" : "tuổi"}`);
  if (p.sex) s.push(p.sex === "M" ? "Nam" : "Nữ");
  if (p.weight != null) s.push(`${n(p.weight)} kg`);
  if (p.gfr != null) s.push(`ClCr ${n(p.gfr)}`);
  else if (p.scr != null) s.push(`Cre ${n(p.scr)}`);
  if (p.hepatic && !["unknown", "none"].includes(p.hepatic)) s.push(`Child-Pugh ${p.hepatic}`);
  if (p.pregnant) s.push("có thai");
  return s.join(" · ");
}
function updatePatientBadge() {
  const b = $("#pt-badge"); if (!b) return;
  const txt = patientSummary(loadPatient());
  b.hidden = !txt; b.textContent = txt ? `BN: ${txt}` : "";
}
document.addEventListener("DOMContentLoaded", updatePatientBadge);
updatePatientBadge();

function renderDerived(el, d) {
  if (!el) return;
  const chips = [];
  if (d.age_group) chips.push(`<span class="chip-i">${esc(d.age_group)} · ${n(d.age_years)} tuổi</span>`);
  if (d.bmi != null) chips.push(`<span class="chip-i">BMI ${n(d.bmi)}</span>`);
  if (d.bsa != null) chips.push(`<span class="chip-i">BSA ${n(d.bsa, 2)} m²</span>`);
  if (d.ibw != null) chips.push(`<span class="chip-i">IBW ${n(d.ibw)} kg${d.adjbw ? ` · AdjBW ${n(d.adjbw)} kg` : ""}</span>`);
  if (d.renal != null) {
    const cls = d.renal < 30 ? "lv-high" : d.renal < 60 ? "lv-mid" : "";
    chips.push(`<span class="chip-i ${cls}"><b>ClCr ${n(d.renal)} mL/phút</b> · ${esc(d.renal_label)} <small>(${esc(d.renal_source)})</small></span>`);
  }
  if (d.crcl_cg != null && d.renal_source !== "Cockcroft-Gault") chips.push(`<span class="chip-i">Cockcroft-Gault ${n(d.crcl_cg)} mL/phút</span>`);
  if (d.egfr_ckdepi != null) chips.push(`<span class="chip-i">eGFR CKD-EPI 2021: ${n(d.egfr_ckdepi)} mL/phút/1,73m²</span>`);
  if (d.egfr_schwartz != null) chips.push(`<span class="chip-i">eGFR Schwartz: ${n(d.egfr_schwartz)} mL/phút/1,73m²</span>`);
  if (d.hepatic_label) chips.push(`<span class="chip-i ${d.child_pugh === "C" ? "lv-high" : d.child_pugh === "B" ? "lv-mid" : ""}">${esc(d.hepatic_label)}</span>`);
  if (d.pregnant) chips.push(`<span class="chip-i lv-mid">Có thai</span>`);
  if (d.breastfeeding) chips.push(`<span class="chip-i lv-mid">Cho con bú</span>`);
  el.innerHTML = (chips.length ? `<div class="chips-i">${chips.join("")}</div>` : "") +
    (d.notes || []).map((x) => `<p class="muted small">ⓘ ${esc(x)}</p>`).join("");
}

const STATUS_VI = { applies: ["Áp dụng", "st-ok"], general: ["Hướng dẫn chung", "st-gen"], maybe: ["Cần thêm dữ liệu", "st-unk"], no: ["Không áp dụng", "st-no"] };
const ALERT_VI = { cao: "lv-high", trung_binh: "lv-mid", kiem_tra: "lv-info" };

function badgeHtml(b) {
  const icon = b.ok === true ? "✓" : b.ok === false ? "✗" : "?";
  const cls = b.ok === true ? "b-ok" : b.ok === false ? "b-no" : "b-unk";
  return `<span class="cbadge ${cls}" title="${b.inherited ? "Điều kiện từ tiêu đề đoạn" : ""}">${icon} ${esc(b.label)}</span>`;
}
function calcHtml(c) {
  const rows = [];
  if (c.formula) rows.push(`<div class="f">${esc(c.formula)}</div>`);
  if (c.per_dose) rows.push(`<div><span>Mỗi lần</span><b>${esc(c.per_dose)}</b></div>`);
  if (c.daily) rows.push(`<div><span>Mỗi ngày</span><b>${esc(c.daily)}</b></div>`);
  if (c.amount) rows.push(`<div><span>Lượng</span><b>${esc(c.amount)}</b></div>`);
  (c.lines || []).forEach((l) => rows.push(`<div class="muted">${esc(l)}</div>`));
  (c.warnings || []).forEach((w) => rows.push(`<div class="w">⚠ ${esc(w)}</div>`));
  return `<div class="calc"><div class="calc-h">Tính cho bệnh nhân: ${esc(c.expr)}</div>${rows.join("")}</div>`;
}
function segHtml(x) {
  const [txt, cls] = STATUS_VI[x.status];
  return `<div class="seg ${cls}">
    <div class="seg-h"><span class="st ${cls}">${txt}</span>${x.badges.map(badgeHtml).join("")}</div>
    <p>${x.label_html ? `<b>${x.label_html}:</b> ` : ""}${x.html}</p>
    ${(x.calcs || []).map(calcHtml).join("")}
  </div>`;
}
function renderDoseResult(r, withTitle) {
  const shown = r.dosing.filter((x) => x.status !== "no");
  const hidden = r.dosing.filter((x) => x.status === "no");
  return `
    ${withTitle ? `<div class="card-head"><a class="title" href="/thuoc/${r.drug_id}#dose-card">${esc(r.title)}</a></div>` : ""}
    ${r.summary.map((s) => `<p class="sum ${ALERT_VI[s.level]}">${esc(s.text)}</p>`).join("")}
    ${r.alerts.length ? `<h4>Cảnh báo theo tình trạng bệnh nhân</h4>` + r.alerts.map((a) => `
      <div class="alert ${ALERT_VI[a.level]}"><span class="sec-label">${esc(a.section_label)}${a.status === "maybe" ? " · cần kiểm tra" : ""}</span>
        ${a.badges.map(badgeHtml).join("")}<p>${a.label_html ? `<b>${a.label_html}:</b> ` : ""}${a.html}</p></div>`).join("") : ""}
    <h4>Liều dùng theo tờ HDSD</h4>
    ${shown.map(segHtml).join("") || `<p class="muted">Không có hướng dẫn liều phù hợp.</p>`}
    ${hidden.length ? `<details class="nope"><summary>${hidden.length} hướng dẫn không áp dụng cho bệnh nhân này</summary>${hidden.map(segHtml).join("")}</details>` : ""}`;
}

async function fetchDose(patient, ids) {
  return getJSON("/api/dose", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ patient, drug_ids: ids }) });
}

function bindPatientForm(form, onChange) {
  fillForm(form, loadPatient());
  const changed = debounce(() => { toggleFemale(form); onChange(readForm(form), false); }, 250);
  form.addEventListener("input", changed);
  form.addEventListener("change", changed);
  $(".pt-save", form).addEventListener("click", () => { const p = readForm(form); savePatient(p); onChange(p, true); });
  $(".pt-clear", form).addEventListener("click", () => { savePatient(null); fillForm(form, null); onChange(readForm(form), true); });
  toggleFemale(form);
}

/* ----------------------------------------------------------- Trang tính liều */
function initDosePage() {
  const form = $(".pt-form");
  const ids = JSON.parse(localStorage.getItem("dose_drugs_v1") || "[]"); // [{id,title}]
  const addParam = new URLSearchParams(location.search).get("add");
  const tags = $("#dose-items");
  let current = null;

  const drawTags = () => {
    tags.innerHTML = ids.map((it, i) => `<span class="tag">${esc(it.title)} <a href="#" data-i="${i}" title="Bỏ">×</a></span>`).join("");
    localStorage.setItem("dose_drugs_v1", JSON.stringify(ids));
  };
  let seq = 0;
  async function run() {
    const my = ++seq;
    let d;
    try { d = await fetchDose(current, ids.map((x) => x.id)); }
    catch (e) { $("#dose-results").innerHTML = `<p class="warn">Lỗi: ${esc(e.message)}</p>`; return; }
    if (my !== seq) return;
    renderDerived($("#pt-derived"), d.derived);
    $("#dose-results").innerHTML = d.results.map((r) => `<article class="card dose-res">${renderDoseResult(r, true)}</article>`).join("") ||
      `<p class="empty">Thêm thuốc để xem liều phù hợp với bệnh nhân.</p>`;
  }
  bindPatientForm(form, (p, persist) => { current = p; if (!persist) savePatient(p); run(); });
  current = readForm(form);  // sau khi đã điền hồ sơ đã lưu
  attachSuggest($("#dose-input"), $("#dose-suggest"), (it) => {
    if (!ids.some((x) => x.id === it.id)) { ids.push({ id: it.id, title: it.title }); drawTags(); run(); }
    $("#dose-input").value = "";
  });
  tags.addEventListener("click", (e) => {
    const a = e.target.closest("a[data-i]"); if (!a) return;
    e.preventDefault(); ids.splice(+a.dataset.i, 1); drawTags(); run();
  });
  if (addParam) getJSON(`/api/drugs/${encodeURIComponent(addParam)}`).then((d) => {
    if (!ids.some((x) => x.id === d.id)) ids.push({ id: d.id, title: d.title });
    drawTags(); run();
  }).catch(() => {});
  drawTags(); run();
}

/* ------------------------------------------------ Thẻ liều trên trang thuốc */
function initDoseCard() {
  const card = $("#dose-card"); if (!card) return;
  const id = +card.dataset.drug, body = $(".dose-body", card), form = $(".pt-form", card), det = $(".pt-inline", card);
  async function run(p) {
    if (patientIsEmpty(p)) {
      body.innerHTML = `<p class="muted">Nhập tuổi, giới, cân nặng, chức năng thận/gan của bệnh nhân để xem liều phù hợp,
        chỉnh liều suy thận/suy gan và chống chỉ định liên quan.</p>`;
      det.open = true; $(".derived", card).innerHTML = ""; return;
    }
    const d = await fetchDose(p, [id]);
    renderDerived($(".derived", card), d.derived);
    body.innerHTML = `<p class="pt-line">Bệnh nhân: <b>${esc(patientSummary(p))}</b></p>` + renderDoseResult(d.results[0], false);
  }
  bindPatientForm(form, (p, persist) => { if (!persist) savePatient(p); run(p); });
  run(loadPatient());
}

/* ================================================================ Tra cứu AI */
function mdInline(s, srcIds) {
  // s đã được esc(); chỉ thêm thẻ an toàn
  s = s.replace(/`([^`]+)`/g, "<code>$1</code>");
  s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, (m, t, u) => `<a href="${u}" target="_blank" rel="noopener">${t}</a>`);
  s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  s = s.replace(/(^|[^*\w])\*([^*\s][^*]*)\*(?!\w)/g, "$1<em>$2</em>");
  s = s.replace(/(^|\W)_([^_\s][^_]*)_(?!\w)/g, "$1<em>$2</em>");
  s = s.replace(/((?:\[\d+\])+)/g, (m) => {
    const nums = [...m.matchAll(/\d+/g)].map((x) => x[0]);
    return `<sup class="cite">${nums.map((k) => srcIds && srcIds.has(+k) ? `<a href="#src-${k}" data-src="${k}">${k}</a>` : k).join(",")}</sup>`;
  });
  return s;
}

function renderMarkdown(md, sources) {
  const srcIds = new Set((sources || []).filter((x) => x.n).map((x) => x.n));
  const lines = esc(md || "").split("\n");
  const out = [];
  let i = 0;
  const isTableSep = (l) => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(l);
  const cells = (l) => l.trim().replace(/^\||\|$/g, "").split("|").map((c) => mdInline(c.trim(), srcIds));
  while (i < lines.length) {
    const l = lines[i];
    if (/^\s*```/.test(l)) {
      const buf = []; i++;
      while (i < lines.length && !/^\s*```/.test(lines[i])) buf.push(lines[i++]);
      i++; out.push(`<pre><code>${buf.join("\n")}</code></pre>`); continue;
    }
    let m;
    if ((m = l.match(/^(#{1,6})\s+(.*)$/))) {
      const lv = Math.min(6, m[1].length + 1);
      out.push(`<h${lv}>${mdInline(m[2], srcIds)}</h${lv}>`); i++; continue;
    }
    if (/^\s*(-{3,}|\*{3,})\s*$/.test(l)) { out.push("<hr>"); i++; continue; }
    if (l.includes("|") && i + 1 < lines.length && isTableSep(lines[i + 1])) {
      const head = cells(l); i += 2;
      const rows = [];
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) rows.push(cells(lines[i++]));
      out.push(`<div class="tbl"><table><thead><tr>${head.map((c) => `<th>${c}</th>`).join("")}</tr></thead><tbody>` +
        rows.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("") + "</tbody></table></div>");
      continue;
    }
    if (/^\s*&gt;\s?/.test(l)) {
      const buf = [];
      while (i < lines.length && /^\s*&gt;\s?/.test(lines[i])) buf.push(lines[i++].replace(/^\s*&gt;\s?/, ""));
      out.push(`<blockquote>${mdInline(buf.join(" "), srcIds)}</blockquote>`); continue;
    }
    if (/^\s*([-*•+]|\d+[.)])\s+/.test(l)) {
      // danh sách (hỗ trợ 1 cấp lồng theo thụt lề)
      const stack = [];
      const open = (ordered, indent) => { stack.push({ ordered, indent }); out.push(ordered ? "<ol>" : "<ul>"); };
      const close = () => { const t = stack.pop(); out.push(t.ordered ? "</ol>" : "</ul>"); };
      while (i < lines.length && (m = lines[i].match(/^(\s*)([-*•+]|\d+[.)])\s+(.*)$/))) {
        const indent = m[1].length, ordered = /\d/.test(m[2]);
        while (stack.length && indent < stack[stack.length - 1].indent) close();
        if (!stack.length || indent > stack[stack.length - 1].indent) open(ordered, indent);
        let text = m[3]; i++;
        while (i < lines.length && lines[i].trim() && !/^\s*([-*•+]|\d+[.)])\s+/.test(lines[i]) && !/^#{1,6}\s/.test(lines[i]) && /^\s+/.test(lines[i])) text += " " + lines[i++].trim();
        out.push(`<li>${mdInline(text, srcIds)}</li>`);
      }
      while (stack.length) close();
      continue;
    }
    if (!l.trim()) { i++; continue; }
    const buf = [l];
    i++;
    while (i < lines.length && lines[i].trim() && !/^(#{1,6}\s|\s*([-*•+]|\d+[.)])\s+|\s*```|\s*&gt;)/.test(lines[i]) &&
      !(lines[i].includes("|") && i + 1 < lines.length && isTableSep(lines[i + 1]))) buf.push(lines[i++]);
    out.push(`<p>${mdInline(buf.join("<br>"), srcIds)}</p>`);
  }
  return out.join("\n");
}

function fmtTime(iso) {
  if (!iso) return "";
  const d = new Date(iso.endsWith("Z") ? iso : iso + "Z");
  return isNaN(d) ? iso : d.toLocaleString("vi-VN", { dateStyle: "short", timeStyle: "short" });
}

function sourcesHtml(sources) {
  const cited = (sources || []).filter((s) => s.cited);
  const other = (sources || []).filter((s) => !s.cited);
  if (!cited.length && !other.length) return "";
  const item = (s) => `<li id="${s.n ? `src-${s.n}` : ""}">
      ${s.n ? `<span class="src-n">${s.n}</span>` : ""}
      <div><a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.title || s.url)}</a>
      <span class="muted small">${esc(s.domain)}${s.page_age ? ` · ${esc(s.page_age)}` : ""}</span>
      ${(s.quotes || []).map((q) => `<blockquote class="quote">“${esc(q)}”</blockquote>`).join("")}</div></li>`;
  return `<section class="sources"><h3>Nguồn trích dẫn (${cited.length})</h3>
    ${cited.length ? `<ol class="src-list">${cited.map(item).join("")}</ol>` : `<p class="muted small">Không có trích dẫn trực tiếp.</p>`}
    ${other.length ? `<details><summary class="muted small">Kết quả khác đã xem (${other.length})</summary><ul class="src-list">${other.map(item).join("")}</ul></details>` : ""}
  </section>`;
}

function usageText(rec) {
  const u = rec.usage || {}, parts = [];
  if (rec.model) parts.push(rec.model);
  if (u.web_search_requests) parts.push(`${u.web_search_requests} lần tìm web`);
  if (u.web_fetch_requests) parts.push(`${u.web_fetch_requests} trang đã đọc`);
  if (u.input_tokens != null) parts.push(`${(u.input_tokens + (u.cache_read_input_tokens || 0) + (u.cache_creation_input_tokens || 0)).toLocaleString("vi-VN")} token vào · ${(u.output_tokens || 0).toLocaleString("vi-VN")} token ra`);
  if (rec.duration_ms) parts.push(`${(rec.duration_ms / 1000).toFixed(1)} giây`);
  return parts.join(" · ");
}

function savedCards(items) {
  return items.map((it) => `<a class="ai-mini" href="/lich-su-ai/${it.id}">
      <b>${it.starred ? "★ " : ""}${esc(it.question)}</b>
      <span class="muted small">${fmtTime(it.created_at)} · ${it.source_count} nguồn${it.drug_titles ? ` · ${esc(it.drug_titles)}` : ""}</span>
      <span class="ex">${esc(it.excerpt)}</span></a>`).join("");
}

async function readSSE(resp, onEvent) {
  const reader = resp.body.getReader(), dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let k;
    while ((k = buf.indexOf("\n\n")) >= 0) {
      const chunk = buf.slice(0, k); buf = buf.slice(k + 2);
      const data = chunk.split("\n").filter((l) => l.startsWith("data:")).map((l) => l.slice(5).trim()).join("");
      if (data) { try { onEvent(JSON.parse(data)); } catch (e) { console.warn(e); } }
    }
  }
}

function initAI() {
  const form = $("#ai-form"), qEl = $("#ai-q"), tags = $("#ai-tags");
  const picked = new Map($$("#ai-tags .tag").map((t) => [+t.dataset.id, t.textContent.replace("×", "").trim()]));
  const renderTags = () => {
    tags.innerHTML = [...picked].map(([id, title]) => `<span class="tag" data-id="${id}">${esc(title)} <a href="#" data-del="${id}">×</a></span>`).join("");
  };
  tags.addEventListener("click", (e) => {
    const a = e.target.closest("[data-del]"); if (!a) return;
    e.preventDefault(); picked.delete(+a.dataset.del); renderTags();
  });
  const drugIn = $("#ai-drug");
  attachSuggest(drugIn, $("#ai-suggest"), (it) => {
    if (picked.size < 5) picked.set(it.id, it.title);
    drugIn.value = ""; renderTags();
  });

  const pt = loadPatient();
  if (!patientIsEmpty(pt)) {
    $("#ai-pt-wrap").hidden = false;
    $("#ai-pt-sum").textContent = patientSummary(pt);
  }

  // Câu hỏi tương tự đã lưu
  const sim = $("#ai-similar");
  const findSimilar = debounce(async () => {
    const q = qEl.value.trim();
    if (q.length < 6) { sim.hidden = true; return; }
    try {
      const d = await getJSON(`/api/ai/history?limit=3&q=${encodeURIComponent(q)}`);
      if (d.mode === "all" && d.items.length) {
        sim.innerHTML = `<h3>Đã có câu trả lời tương tự trong lịch sử</h3>${savedCards(d.items)}`;
        sim.hidden = false;
      } else sim.hidden = true;
    } catch { sim.hidden = true; }
  }, 400);
  qEl.addEventListener("input", findSimilar);
  if (qEl.value) findSimilar();

  let ctrl = null;
  qEl.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); form.requestSubmit(); } });
  $("#ai-stop").addEventListener("click", () => ctrl && ctrl.abort());

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const question = qEl.value.trim();
    if (question.length < 3 || ctrl) return;
    const body = { question, drug_ids: [...picked.keys()], use_local: $("#ai-local").checked };
    if (!$("#ai-pt-wrap").hidden && $("#ai-pt").checked) body.patient = loadPatient();

    const out = $("#ai-out"), steps = $("#ai-steps"), ans = $("#ai-answer");
    out.hidden = false; sim.hidden = true;
    steps.innerHTML = ""; ans.innerHTML = `<p class="muted">Đang chờ AI…</p>`; $("#ai-sources").innerHTML = ""; $("#ai-meta").innerHTML = "";
    const step = (html, cls = "") => { steps.insertAdjacentHTML("beforeend", `<li class="${cls}">${html}</li>`); };
    let text = "", raf = 0, lastStatus = null;
    const paint = () => { raf = 0; ans.innerHTML = renderMarkdown(text) + `<span class="caret"></span>`; };

    ctrl = new AbortController();
    $("#ai-go").disabled = true; $("#ai-stop").hidden = false;
    try {
      const resp = await fetch("/api/ai/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal: ctrl.signal });
      if (!resp.ok) {
        let msg = resp.statusText;
        try { const j = await resp.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch {}
        throw new Error(msg);
      }
      await readSSE(resp, (ev) => {
        if (ev.type === "status") {
          if (lastStatus && lastStatus.textContent === ev.text) return;
          step(esc(ev.text), "stp"); lastStatus = steps.lastElementChild;
        } else if (ev.type === "local") step(`📘 Tờ HDSD nội bộ: ${ev.refs.map((r) => `<a href="/thuoc/${r.id}">${esc(r.title)}</a>`).join(", ")}`);
        else if (ev.type === "search") step(`🔎 Tìm: <b>${esc(ev.query)}</b>`);
        else if (ev.type === "results") step(`↳ ${ev.count} kết quả: ${ev.items.map((x) => esc(x.domain)).filter((v, i, a) => a.indexOf(v) === i).join(", ")}`, "sub");
        else if (ev.type === "fetch") step(`📄 Đọc: <a href="${esc(ev.url)}" target="_blank" rel="noopener">${esc(ev.domain)}</a>`);
        else if (ev.type === "text") { text += ev.text; if (!raf) raf = requestAnimationFrame(paint); }
        else if (ev.type === "error") { ans.innerHTML = `<p class="warn">${esc(ev.message)}</p>`; }
        else if (ev.type === "done") {
          if (raf) cancelAnimationFrame(raf);
          const r = ev.record;
          ans.innerHTML = renderMarkdown(r.answer, r.sources) + (r.error ? `<p class="warn">${esc(r.error)}</p>` : "");
          $("#ai-sources").innerHTML = sourcesHtml(r.sources);
          $("#ai-meta").innerHTML = `${esc(usageText(r))} · <a href="/lich-su-ai/${r.id}">Đã lưu vào lịch sử #${r.id}</a>`;
          step("✓ Hoàn tất và đã lưu", "ok");
        }
      });
    } catch (err) {
      if (err.name === "AbortError") step("Đã dừng (câu trả lời dở dang không được lưu)", "st");
      else ans.innerHTML = `<p class="warn">Lỗi: ${esc(err.message)}</p>`;
      if (raf) { cancelAnimationFrame(raf); raf = 0; }
      if (text && err.name === "AbortError") ans.innerHTML = renderMarkdown(text);
    } finally {
      ctrl = null; $("#ai-go").disabled = false; $("#ai-stop").hidden = true;
    }
  });
}

function initAIHistory() {
  const q = $("#h-q"), star = $("#h-star");
  const state = { offset: 0, limit: 20 };
  let seq = 0;
  async function run() {
    const my = ++seq;
    const p = new URLSearchParams({ limit: state.limit, offset: state.offset });
    if (q.value.trim()) p.set("q", q.value.trim());
    if (star.checked) p.set("starred", "true");
    history.replaceState(null, "", q.value.trim() ? `/lich-su-ai?q=${encodeURIComponent(q.value.trim())}` : "/lich-su-ai");
    const d = await getJSON(`/api/ai/history?${p}`);
    if (my !== seq) return;
    $("#h-status").innerHTML = q.value.trim()
      ? `<b>${d.total}</b> câu trả lời phù hợp${d.mode === "any" ? ` <span class="muted">(gần đúng)</span>` : ""}`
      : `<b>${d.total}</b> câu trả lời đã lưu`;
    $("#h-list").innerHTML = d.items.length ? savedCards(d.items)
      : `<p class="empty">${q.value.trim() ? "Không tìm thấy trong lịch sử." : "Chưa có câu hỏi nào."} <a href="/hoi-ai${q.value.trim() ? `?q=${encodeURIComponent(q.value.trim())}` : ""}">Hỏi AI ngay</a></p>`;
    const pages = Math.ceil(d.total / d.limit), cur = Math.floor(d.offset / d.limit);
    $("#h-pager").innerHTML = pages > 1 ? `<button ${cur === 0 ? "disabled" : ""} data-off="${(cur - 1) * d.limit}">‹ Trước</button>
      <span>Trang ${cur + 1}/${pages}</span><button ${cur >= pages - 1 ? "disabled" : ""} data-off="${(cur + 1) * d.limit}">Sau ›</button>` : "";
  }
  q.addEventListener("input", debounce(() => { state.offset = 0; run(); }, 200));
  star.addEventListener("change", () => { state.offset = 0; run(); });
  $("#h-pager").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-off]"); if (!b) return;
    state.offset = +b.dataset.off; run();
  });
  run();
}

function initAIRecord() {
  const rec = JSON.parse($("#rec-data").textContent);
  $("#r-answer").innerHTML = renderMarkdown(rec.answer, rec.sources);
  $("#r-sources").innerHTML = sourcesHtml(rec.sources) + `<p class="muted small">${esc(usageText(rec))}</p>`;
  $$("[data-utc]").forEach((el) => { el.textContent = fmtTime(el.dataset.utc); });
  const patch = (body) => getJSON(`/api/ai/history/${rec.id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  $("#r-star").addEventListener("click", async () => {
    const r = await patch({ starred: !rec.starred }); rec.starred = r.starred;
    $("#r-star").textContent = rec.starred ? "★ Bỏ đánh dấu" : "☆ Đánh dấu";
  });
  $("#r-save-note").addEventListener("click", async () => {
    await patch({ note: $("#r-note").value }); $("#r-note-st").textContent = "Đã lưu";
  });
  $("#r-copy").addEventListener("click", async () => {
    const srcs = (rec.sources || []).filter((s) => s.cited).map((s) => `[${s.n}] ${s.title} — ${s.url}`).join("\n");
    await navigator.clipboard.writeText(`${rec.question}\n\n${rec.answer}\n\nNguồn:\n${srcs}`);
    $("#r-copy").textContent = "Đã sao chép";
  });
  $("#r-del").addEventListener("click", async () => {
    if (!confirm("Xoá câu trả lời này khỏi lịch sử?")) return;
    await getJSON(`/api/ai/history/${rec.id}`, { method: "DELETE" });
    location.href = "/lich-su-ai";
  });
}

async function initSavedAI() {
  const box = $("#ai-saved"); if (!box) return;
  try {
    const d = await getJSON(`/api/ai/history?limit=5&drug=${encodeURIComponent(box.dataset.drugTitle)}`);
    if (d.mode === "all" && d.items.length) { $(".ai-saved-list", box).innerHTML = savedCards(d.items); box.hidden = false; }
  } catch { /* lịch sử AI không bắt buộc */ }
}

const showAIBox = debounce(async (q) => {
  const box = $("#ai-box"); if (!box) return;
  q = (q || "").trim();
  if (q.length < 3) { box.hidden = true; return; }
  let items = [];
  try { const d = await getJSON(`/api/ai/history?limit=3&q=${encodeURIComponent(q)}`); if (d.mode === "all") items = d.items; } catch {}
  box.innerHTML = `<div class="ai-box-head"><span>🤖 ${items.length ? "Câu trả lời AI đã lưu" : "Chưa tìm thấy điều bạn cần trong tờ HDSD?"}</span>
    <a class="btn" href="/hoi-ai?q=${encodeURIComponent(q)}">Hỏi AI: “${esc(q.length > 60 ? q.slice(0, 60) + "…" : q)}”</a></div>${savedCards(items)}`;
  box.hidden = false;
}, 350);

/* ======================================================== Gợi ý kháng sinh */
const ABX_STATUS = {
  good: ["Đạt ngưỡng — có thể chọn", "ok"], maybe: ["Cân nhắc / phối hợp (60% – dưới ngưỡng)", "mid"],
  poor: ["Không khuyến cáo theo kinh nghiệm (<60%)", "bad"], site: ["Không phù hợp vị trí nhiễm khuẩn", "gray"],
  suspect: ["Số liệu nghi ngờ — không dùng để quyết định", "gray"], intrinsic: ["Đề kháng tự nhiên", "gray"],
  test: ["Test hỗ trợ", "gray"], nodata: ["Không có số liệu", "gray"],
};
const pctClass = (p, target) => p == null ? "na" : p >= target ? "ok" : p >= 60 ? "mid" : "bad";
const awBadge = (a, label) => `<span class="aw aw-${a || "U"}" title="Phân loại AWaRe của WHO">${esc(label)}</span>`;
const bar = (p, target) => p == null ? `<span class="muted">—</span>` :
  `<span class="pbar ${pctClass(p, target)}"><i style="width:${Math.max(2, p)}%"></i><b>${n(p)}%</b></span>`;
const leafletLink = (vi) => `<a class="mini-link" href="/?q=${encodeURIComponent(vi.split(/[ (+]/)[0])}" title="Tìm tờ HDSD trong kho">HDSD</a>`;

function initAntibiogram() {
  const el = { ds: $("#abx-ds"), area: $("#abx-area"), site: $("#abx-site"), org: $("#abx-org"), severe: $("#abx-severe"), drug: $("#abx-drug"), out: $("#abx-out") };
  const params = new URLSearchParams(location.search);
  let tab = params.get("tab") || "suggest", opts = null;
  if (params.get("dataset")) el.ds.value = params.get("dataset");
  el.severe.checked = params.get("severe") === "1";

  async function loadOptions(keep) {
    opts = await getJSON(`/api/ksd/options?dataset=${encodeURIComponent(el.ds.value)}`);
    const fill = (sel, items, first, get) => {
      const cur = keep ? sel.value : null;
      sel.innerHTML = first + items.map((x) => `<option value="${esc(get(x)[0])}">${esc(get(x)[1])}</option>`).join("");
      if (cur && [...sel.options].some((o) => o.value === cur)) sel.value = cur;
    };
    fill(el.area, opts.areas, `<option value="">Toàn viện (${opts.total} chủng)</option>`, (a) => [a.key, `${a.key} (${a.n} chủng)`]);
    fill(el.site, opts.sites, `<option value="">Mọi vị trí</option>`, (s) => [s.key, `${s.label} (${s.n})`]);
    fill(el.org, opts.organisms, `<option value="">— Chưa có kết quả cấy (điều trị kinh nghiệm) —</option>`, (o) => [o.key, `${o.name} (${o.n})`]);
    fill(el.drug, opts.antibiotics, "", (a) => [a.key, a.vi === a.key ? a.key : `${a.vi} (${a.key})`]);
    $("#abx-export").href = `/api/ksd/export.csv?dataset=${encodeURIComponent(el.ds.value)}`;
  }

  function sync() {
    const p = new URLSearchParams();
    if (el.ds.value !== el.ds.options[0].value) p.set("dataset", el.ds.value);
    for (const k of ["area", "site", "org"]) if (el[k].value) p.set(k, el[k].value);
    if (el.severe.checked) p.set("severe", "1");
    if (tab !== "suggest") { p.set("tab", tab); p.set("drug", el.drug.value); }
    history.replaceState(null, "", p.toString() ? `/khang-sinh?${p}` : "/khang-sinh");
    $$("#abx-tabs .chip").forEach((c) => c.classList.toggle("active", c.dataset.tab === tab));
    $("#abx-drug-pick").hidden = tab !== "drug";
    el.org.closest("label").hidden = tab === "drug";
    el.severe.closest("label").hidden = tab === "drug";
  }

  let seq = 0;
  async function run() {
    sync();
    const my = ++seq;
    const q = new URLSearchParams({ dataset: el.ds.value, area: el.area.value, site: el.site.value, severe: el.severe.checked });
    el.out.innerHTML = `<p class="muted">Đang tính…</p>`;
    try {
      let html;
      if (tab === "drug") html = drugView(await getJSON(`/api/ksd/drug?drug=${encodeURIComponent(el.drug.value)}&${q}`));
      else if (el.org.value) html = orgView(await getJSON(`/api/ksd/organism?org=${encodeURIComponent(el.org.value)}&${q}`));
      else html = empiricView(await getJSON(`/api/ksd/empiric?${q}`));
      if (my === seq) el.out.innerHTML = html + suspectBox();
    } catch (e) { el.out.innerHTML = `<p class="warn">Lỗi: ${esc(e.message)}</p>`; }
  }

  const siteLabel = () => el.site.value ? el.site.selectedOptions[0].textContent.replace(/\s*\(\d+\)$/, "") : "mọi vị trí";
  const areaLabel = () => el.area.value || "toàn viện";

  function aiLink(title, items, target) {
    const top = items.slice(0, 10).map((i) => `${i.vi} ${n(i.pct)}%`).join("; ");
    const q = `${title}. Kháng sinh đồ tích luỹ tại bệnh viện (${el.ds.value}, ${areaLabel()}, ${siteLabel()}) — tỷ lệ chủng nhạy: ${top}. ` +
      `Hãy đề xuất lựa chọn kháng sinh${el.severe.checked ? " cho bệnh nhân nặng/sốc nhiễm khuẩn" : ""}, liều, đường dùng, thời gian điều trị theo hướng dẫn hiện hành và cách xuống thang.`;
    return `<a class="btn ghost" href="/hoi-ai?q=${encodeURIComponent(q)}">Hỏi AI phác đồ (kèm số liệu này)</a>`;
  }

  function drugRows(items, target) {
    return items.map((i) => `<tr>
      <td><b>${esc(i.vi)}</b>${i.vi !== i.key ? `<div class="muted small">${esc(i.key)}</div>` : ""}</td>
      <td class="small">${esc(i.cls)}</td>
      <td>${awBadge(i.aware, i.aware_label)}</td>
      <td>${bar(i.pct, target)}<div class="muted small">${i.s}/${i.den} chủng${i.exact ? "" : " (tối thiểu)"}</div></td>
      <td class="small">${i.overall_pct != null ? n(i.overall_pct) + "%" : "—"}</td>
      <td class="small">${[...i.reasons, ...i.flags].map((f) => `<div>• ${esc(f)}</div>`).join("")}</td>
      <td>${leafletLink(i.vi)}</td></tr>`).join("");
  }
  const table = (body) => `<div class="tbl"><table class="abx-table"><thead><tr><th>Kháng sinh</th><th>Nhóm</th><th>AWaRe</th>
      <th>Tỷ lệ nhạy</th><th title="Mọi khu vực, mọi vị trí">Toàn viện</th><th>Lưu ý</th><th></th></tr></thead><tbody>${body}</tbody></table></div>`;

  function orgView(r) {
    if (!r.organism) return `<p class="empty">${esc(r.message || "Không có dữ liệu")}</p>`;
    const g = r.groups, t = r.target;
    const first = r.first_choice ? g.good.find((i) => i.key === r.first_choice) : null;
    let h = `<div class="abx-summary card">
      <h2>${esc(r.organism.name)} <span class="muted small">Gram ${esc(r.organism.gram)} · ${r.n} chủng · ${esc(areaLabel())} · ${esc(siteLabel())}</span></h2>
      ${r.scope_note ? `<p class="warn small">${esc(r.scope_note)}</p>` : ""}
      <div class="chips-i">${r.markers.map((m) => `<span class="chip-i ${m.pct >= 50 ? "lv-high" : m.pct >= 20 ? "lv-mid" : ""}">${esc(m.label)}: <b>${n(m.pct)}%</b></span>`).join("")}</div>`;
    if (first) h += `<div class="first-choice"><span class="fc-label">Gợi ý đầu tay (phổ hẹp nhất đạt ngưỡng ${t}%)</span>
        <b>${esc(first.vi)}</b> ${awBadge(first.aware, first.aware_label)} — ${n(first.pct)}% chủng nhạy (${first.s}/${first.den})
        ${first.flags.length ? `<div class="small">${first.flags.map(esc).join(" · ")}</div>` : ""}</div>`;
    else h += `<div class="first-choice none"><b>Không có kháng sinh đơn lẻ đạt ngưỡng ${t}%</b> với số liệu đủ tin cậy. Cân nhắc phối hợp theo bảng dưới, hội chẩn và điều chỉnh theo kháng sinh đồ của người bệnh.</div>`;
    if (r.only_reserve) h += `<p class="warn small">Chỉ còn kháng sinh nhóm Dự trữ đạt ngưỡng — cần phê duyệt/hội chẩn theo quy định quản lý kháng sinh.</p>`;
    const notes = [...r.notes, ...r.markers.filter((m) => m.note && m.pct >= 10).map((m) => m.note)];
    if (notes.length) h += `<ul class="abx-notes">${notes.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`;
    const dist = (arr, key) => arr.length > 1 ? `<span class="muted small">${arr.map((x) => `<a href="#" data-set="${key}" data-v="${esc(x.key)}">${esc(x.label)}: ${x.n}</a>`).join(" · ")}</span>` : "";
    h += `<div class="small">Số chủng theo khu vực: ${dist(r.by_area, "area") || "—"}<br>Theo vị trí: ${dist(r.by_site, "site") || "—"}</div>`;
    const all = [...g.good, ...g.maybe, ...g.poor];
    h += `<div class="actions">${aiLink(`Nhiễm khuẩn ${siteLabel()} do ${r.organism.name}`, all, t)}</div></div>`;
    for (const k of ["good", "maybe", "poor", "site", "suspect", "intrinsic", "test"]) {
      if (!g[k] || !g[k].length) continue;
      const [label, cls] = ABX_STATUS[k];
      const open = ["good", "maybe"].includes(k) || (k === "poor" && !g.good.length);
      h += `<details class="abx-sec sec-${cls}" ${open ? "open" : ""}><summary>${label} <span class="badge">${g[k].length}</span></summary>${table(drugRows(g[k], t))}</details>`;
    }
    return h;
  }

  function empiricView(r) {
    if (!r.n) return `<p class="empty">Không có dữ liệu cho lựa chọn này.</p>`;
    const t = r.target;
    let h = `<div class="abx-summary card"><h2>Điều trị kinh nghiệm <span class="muted small">${esc(areaLabel())} · ${esc(siteLabel())} · ${r.n} chủng · Gram âm ${n(r.gram_split["-"])}% / Gram dương ${n(r.gram_split["+"])}%</span></h2>
      <h3>Vi khuẩn thường gặp</h3><div class="org-bars">${r.organisms.slice(0, 10).map((o) => `
        <a href="#" class="org-bar" data-org="${esc(o.key)}"><span>${esc(o.name)}</span><span class="pbar info"><i style="width:${o.pct}%"></i><b>${n(o.pct)}% · ${o.n}</b></span></a>`).join("")}</div>
      <p class="muted small">Bấm vào vi khuẩn để xem gợi ý khi đã có kết quả cấy.</p>
      <div class="actions">${aiLink(`Điều trị kháng sinh kinh nghiệm cho nhiễm khuẩn ${siteLabel()} (${areaLabel()}); vi khuẩn thường gặp: ${r.organisms.slice(0, 5).map((o) => `${o.name} ${n(o.pct)}%`).join(", ")}`, r.coverage, t)}</div></div>`;
    const best = r.best_single ? r.coverage.find((c) => c.key === r.best_single) : null;
    const topCombo = r.combos[0];
    h += best
      ? `<div class="first-choice"><span class="fc-label">Đơn trị liệu phổ hẹp nhất bao phủ ≥ ${t}% chủng phân lập</span><b>${esc(best.vi)}</b> ${awBadge(best.aware, best.aware_label)} — ${n(best.pct)}%</div>`
      : `<div class="first-choice none"><b>Không có kháng sinh đơn lẻ bao phủ ≥ ${t}%</b> vi khuẩn thường gặp tại vị trí này.
         ${topCombo ? `Phối hợp tốt nhất theo số liệu: <b>${esc(topCombo.vi[0])} + ${esc(topCombo.vi[1])}</b> (≥ ${n(topCombo.pct)}%)${topCombo.reserve ? ` — gồm ${topCombo.reserve} thuốc nhóm <b>Dự trữ</b>, chỉ dùng khi đã hội chẩn/duyệt theo chương trình quản lý kháng sinh` : ""}.` : ""}
         Lấy bệnh phẩm cấy trước khi dùng kháng sinh và xuống thang theo kết quả.</div>`;
    const covRow = (c) => `<tr class="${c.suspect ? "row-dim" : ""}"><td><b>${esc(c.vi)}</b></td><td>${awBadge(c.aware, c.aware_label)}</td>
        <td>${bar(c.pct, t)}<div class="muted small">≈ ${c.s}/${r.n} chủng</div></td>
        <td class="small">${c.suspect ? "• Số liệu nghi ngờ (cả cột)<br>" : ""}${c.flags.map((f) => `• ${esc(f)}`).join("<br>")}</td><td>${leafletLink(c.vi)}</td></tr>`;
    const head = `<div class="tbl"><table class="abx-table"><thead><tr><th>Kháng sinh</th><th>AWaRe</th><th>Tỷ lệ chủng nhạy (mọi vi khuẩn)</th><th>Lưu ý</th><th></th></tr></thead><tbody>`;
    const main = r.coverage.slice(0, 12), rest = r.coverage.slice(12);
    h += `<details class="abx-sec sec-ok" open><summary>Độ bao phủ khi dùng đơn độc <span class="badge">${r.coverage.length}</span></summary>
      ${head}${main.map(covRow).join("")}</tbody></table></div>
      ${rest.length ? `<details><summary class="muted small">Xem thêm ${rest.length} kháng sinh bao phủ thấp</summary>${head}${rest.map(covRow).join("")}</tbody></table></div></details>` : ""}</details>`;
    if (r.combos.length) h += `<details class="abx-sec sec-mid" open><summary>Phối hợp 2 kháng sinh (bao phủ tối thiểu)</summary>
      <ul class="combo-list">${r.combos.map((c) => `<li><span class="pbar ${pctClass(c.pct, t)}"><i style="width:${c.pct}%"></i><b>≥ ${n(c.pct)}%</b></span>
        <span><b>${esc(c.vi[0])}</b> <span class="plus">+</span> <b>${esc(c.vi[1])}</b>${c.reserve ? ` <span class="aw aw-R">${c.reserve} thuốc Dự trữ</span>` : ""}</span></li>`).join("")}</ul></details>`;
    const m = r.matrix;
    h += `<details class="abx-sec"><summary>Bảng kháng sinh đồ: vi khuẩn × kháng sinh (% chủng nhạy)</summary>
      <div class="tbl matrix-wrap"><table class="matrix"><thead><tr><th>Vi khuẩn</th><th>n</th>${m.cols.map((c) => `<th><span>${esc(c.vi)}</span></th>`).join("")}</tr></thead><tbody>
      ${m.rows.map((row) => `<tr><th>${esc(row.name)}</th><td>${row.n}</td>${row.cells.map((c, j) =>
        c.k === "intrinsic" ? `<td class="cx" title="Đề kháng tự nhiên">R*</td>` : c.v == null ? `<td></td>` :
        `<td class="c-${c.k === "suspect" ? "na" : pctClass(c.v, t)}" title="${esc(m.cols[j].vi)}: ${c.s}/${c.den}${c.k === "suspect" ? " — số liệu nghi ngờ" : ""}">${Math.round(c.v)}</td>`).join("")}</tr>`).join("")}
      </tbody></table></div><p class="muted small">R* = đề kháng tự nhiên · ô xám = số liệu nghi ngờ · ô trống = không có dữ liệu.</p></details>`;
    return h;
  }

  function drugView(r) {
    const t = el.severe.checked ? 90 : 80;
    return `<div class="abx-summary card"><h2>${esc(r.vi)} <span class="muted small">${esc(r.cls)} · ${awBadge("", r.aware_label)}</span></h2>
      <p class="muted small">Tỷ lệ chủng nhạy theo từng vi khuẩn (${esc(areaLabel())}), chia theo vị trí.</p></div>
      <div class="tbl"><table class="abx-table"><thead><tr><th>Vi khuẩn</th><th>Tỷ lệ nhạy</th><th>Theo vị trí</th></tr></thead><tbody>
      ${r.organisms.map((o) => `<tr class="${o.intrinsic || o.suspect ? "row-dim" : ""}"><td><a href="#" data-org="${esc(o.key)}"><b>${esc(o.name)}</b></a>
        ${o.intrinsic ? `<div class="small">Đề kháng tự nhiên</div>` : ""}${o.suspect ? `<div class="small">Số liệu nghi ngờ</div>` : ""}</td>
        <td>${bar(o.pct, t)}<div class="muted small">${o.s}/${o.den} chủng</div></td>
        <td class="small">${o.sites.map((s) => `<span class="site-pill ${s.blocked ? "blocked" : pctClass(s.pct, t)}" title="${esc(s.blocked || "")}">${esc(s.label)}: ${s.pct != null ? n(s.pct) + "%" : "—"} (${s.den})</span>`).join(" ")}</td></tr>`).join("")}
      </tbody></table></div>`;
  }

  function suspectBox() {
    if (!opts || (!opts.suspect.length && !opts.import_checks.length)) return "";
    const col = opts.suspect.filter((s) => s.scope === "*" || ["entero", "nonfermenter", "staph", "enterococcus", "strep"].includes(s.scope));
    const cell = opts.suspect.length - col.length;
    return `<details class="abx-sec sec-gray"><summary>Kiểm tra chất lượng số liệu (${opts.suspect.length + opts.import_checks.length})</summary>
      <ul class="abx-notes">${col.map((s) => `<li><b>${esc(s.drug)}</b> (${s.scope === "*" ? "cả cột" : esc(s.scope)}): ${esc(s.reason)}</li>`).join("")}
      ${cell ? `<li>${cell} ô ghi có chủng nhạy với kháng sinh mà vi khuẩn đề kháng tự nhiên (đã bỏ qua khi gợi ý) — nên rà soát định danh/nhập liệu với khoa Vi sinh.</li>` : ""}
      ${opts.import_checks.map((c) => `<li>${esc(c)}</li>`).join("")}</ul></details>`;
  }

  el.out.addEventListener("click", (e) => {
    const a = e.target.closest("[data-org],[data-set]"); if (!a) return;
    e.preventDefault();
    if (a.dataset.org) { el.org.value = a.dataset.org; tab = "suggest"; }
    else el[a.dataset.set].value = a.dataset.v;
    run(); window.scrollTo({ top: 0, behavior: "smooth" });
  });
  $("#abx-tabs").addEventListener("click", (e) => {
    const c = e.target.closest(".chip"); if (!c) return;
    tab = c.dataset.tab; run();
  });
  for (const k of ["area", "site", "org", "severe", "drug"]) el[k].addEventListener("change", run);
  el.ds.addEventListener("change", async () => { await loadOptions(true); run(); });

  loadOptions(false).then(() => {
    for (const k of ["area", "site", "org"]) if (params.get(k)) el[k].value = params.get(k);
    if (params.get("drug")) el.drug.value = params.get("drug");
    run();
  });
}
