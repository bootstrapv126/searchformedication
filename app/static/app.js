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
