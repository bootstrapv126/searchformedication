"""Tra cứu trực tiếp bằng AI (Claude) trên các nguồn y khoa uy tín.

Luồng xử lý một câu hỏi:

1. Lấy ngữ cảnh nội bộ: các đoạn liên quan trong tờ HDSD đã lập chỉ mục
   (thuốc được chọn + kết quả tìm kiếm toàn văn) và chỉ số bệnh nhân nếu có.
2. Gọi Claude với công cụ ``web_search`` / ``web_fetch`` chạy phía máy chủ
   Anthropic, **chỉ được phép** truy cập danh sách tên miền uy tín
   (``TRUSTED_DOMAINS``: WHO, FDA/DailyMed, EMA, NICE/BNF, PubMed, Cochrane,
   Bộ Y tế/Cục Quản lý Dược…).
3. Phát trực tiếp (streaming) trạng thái tìm kiếm và nội dung trả lời.
4. Ghép trích dẫn thành số [n] trỏ tới danh sách nguồn, rồi lưu toàn bộ vào
   lịch sử (``AIHistory``) để truy xuất về sau.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator
from urllib.parse import urlparse

from .ai_history import AIHistory
from .sections import SECTION_LABELS

log = logging.getLogger(__name__)

# Nguồn được phép tra cứu. Tên miền bao gồm cả tên miền con
# (nih.gov ⊃ pubmed.ncbi.nlm.nih.gov, dailymed.nlm.nih.gov; nice.org.uk ⊃ bnf.nice.org.uk).
TRUSTED_DOMAINS: list[str] = [
    # Cơ quan quản lý & nhãn thuốc chính thức
    "fda.gov", "nih.gov", "medlineplus.gov", "cdc.gov",
    "ema.europa.eu", "medicines.org.uk", "nice.org.uk", "tga.gov.au",
    "who.int",
    # Việt Nam
    "moh.gov.vn", "dav.gov.vn", "kcb.vn", "canhgiacduoc.org.vn",
    # Y văn & tổng quan
    "europepmc.org", "cochranelibrary.com", "nejm.org", "thelancet.com", "bmj.com",
    "jamanetwork.com", "ahajournals.org", "diabetesjournals.org",
    # Hướng dẫn điều trị của hội chuyên ngành
    "kdigo.org", "idsociety.org", "escardio.org", "ginasthma.org", "goldcopd.org",
    # Tra cứu thuốc chuyên nghiệp
    "drugs.com", "medscape.com", "msdmanuals.com", "merckmanuals.com", "mayoclinic.org",
]

SOURCE_GROUPS = [
    ("Nhãn thuốc & cơ quan quản lý", ["fda.gov", "nih.gov", "ema.europa.eu", "medicines.org.uk", "tga.gov.au",
                                     "medlineplus.gov", "cdc.gov"]),
    ("Hướng dẫn điều trị", ["who.int", "nice.org.uk", "kdigo.org", "idsociety.org", "escardio.org",
                           "ginasthma.org", "goldcopd.org"]),
    ("Việt Nam", ["moh.gov.vn", "dav.gov.vn", "kcb.vn", "canhgiacduoc.org.vn"]),
    ("Y văn", ["europepmc.org", "cochranelibrary.com", "nejm.org", "thelancet.com", "bmj.com",
               "jamanetwork.com", "ahajournals.org", "diabetesjournals.org"]),
    ("Tra cứu chuyên môn", ["drugs.com", "medscape.com", "msdmanuals.com", "merckmanuals.com", "mayoclinic.org"]),
]

# Giữ nguyên văn bản này giữa các lần gọi (không chèn ngày giờ) để tận dụng prompt caching.
SYSTEM_PROMPT = """Bạn là trợ lý dược lâm sàng hỗ trợ bác sĩ và dược sĩ tại Việt Nam tra cứu thông tin thuốc.

Cách làm việc:
- Dùng công cụ web_search để tìm thông tin cập nhật. Công cụ chỉ trả kết quả từ các nguồn y khoa uy tín đã được cho phép; khi cần chi tiết (liều, chỉnh liều theo thận/gan, chống chỉ định, tương tác) hãy dùng web_fetch để đọc trang gốc.
- Thứ tự ưu tiên nguồn: (1) nhãn thuốc chính thức — FDA/DailyMed, EMA SmPC, eMC; tờ HDSD được Cục Quản lý Dược phê duyệt; (2) hướng dẫn điều trị — WHO, NICE/BNF, KDIGO, IDSA, ESC, Bộ Y tế Việt Nam; (3) tổng quan hệ thống/Cochrane, thử nghiệm trên PubMed; (4) tài liệu tra cứu chuyên môn (Medscape, MSD Manual, Drugs.com).
- Nếu có <to_hdsd_noi_bo>, đó là trích đoạn tờ HDSD của sản phẩm đang lưu hành tại cơ sở. Đối chiếu với nguồn quốc tế và nêu rõ điểm khác biệt (ghi "theo tờ HDSD nội bộ: <tên thuốc>").
- Nếu có <benh_nhan>, cá nhân hoá câu trả lời theo tuổi, cân nặng, chức năng thận (CrCl/eGFR), Child-Pugh, thai kỳ/cho con bú; trình bày phép tính liều từng bước.

Yêu cầu câu trả lời:
- Viết bằng tiếng Việt, dạng Markdown, ngắn gọn, đi thẳng vào câu hỏi. Mở đầu bằng mục "**Tóm tắt**" 2–4 gạch đầu dòng, sau đó là các mục chi tiết với tiêu đề ###.
- Ghi liều đầy đủ: lượng, đơn vị, đường dùng, khoảng cách, thời gian, liều tối đa; nêu rõ đối tượng (người lớn/trẻ em/suy thận/suy gan).
- Mọi con số và khuyến cáo quan trọng phải dựa trên nguồn đã tìm được. Không bịa liều hay tài liệu. Nếu nguồn mâu thuẫn hoặc không tìm thấy, nói rõ.
- Giữ tên hoạt chất theo INN; có thể ghi tên tiếng Việt kèm theo.
- Kết thúc bằng mục "### Lưu ý" nêu cảnh báo an toàn quan trọng và nhắc rằng thông tin cần được nhân viên y tế đánh giá trên từng người bệnh."""

PRIORITY_SECTIONS = ["chi_dinh", "lieu_dung", "chong_chi_dinh", "than_trong", "tuong_tac", "thai_ky",
                     "tac_dung_phu", "qua_lieu", "duoc_dong", "thanh_phan"]

MAX_CONTINUATIONS = 4
STATUS_LABELS = {
    "ok": "Hoàn tất", "refusal": "Bị từ chối", "truncated": "Bị cắt ngắn", "error": "Lỗi",
}


class AIUnavailable(RuntimeError):
    pass


@dataclass
class AskRequest:
    question: str
    drug_ids: list[int] = field(default_factory=list)
    patient_summary: str = ""          # mô tả dạng văn bản để gửi cho model
    patient_snapshot: dict | None = None  # lưu vào lịch sử
    use_local: bool = True


def _domain(url: str) -> str:
    host = urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def _get(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _clip(text: str, n: int) -> str:
    text = text.strip()
    return text if len(text) <= n else text[:n].rsplit(" ", 1)[0] + " …"


class AILookup:
    """Điều phối một lượt hỏi AI: ngữ cảnh nội bộ → Claude + web → lưu lịch sử."""

    def __init__(self, settings, history: AIHistory, engine=None,
                 client_factory: Callable[[], Any] | None = None):
        self.settings = settings
        self.history = history
        self.engine = engine
        self._client_factory = client_factory
        self._client = None
        self.domains = list(settings.ai_domains or TRUSTED_DOMAINS)
        self.use_location = True

    # -- client -------------------------------------------------------------
    def client(self):
        if self._client is None:
            if self._client_factory:
                self._client = self._client_factory()
            else:
                try:
                    import anthropic
                except ImportError as e:  # pragma: no cover - phụ thuộc môi trường
                    raise AIUnavailable("Chưa cài thư viện 'anthropic' (pip install -r requirements.txt).") from e
                try:
                    self._client = anthropic.Anthropic()
                except Exception as e:  # thiếu thông tin xác thực
                    raise AIUnavailable(
                        "Chưa cấu hình xác thực Claude API: chạy `ant auth login` trên máy chủ "
                        "hoặc đặt biến môi trường ANTHROPIC_API_KEY.") from e
        return self._client

    # -- ngữ cảnh nội bộ ------------------------------------------------------
    def local_context(self, req: AskRequest, budget: int = 14000) -> tuple[str, list[dict]]:
        """Trích các mục tờ HDSD liên quan, giới hạn ~``budget`` ký tự."""
        if not self.engine or not req.use_local:
            return "", []
        drugs: list[dict] = []
        seen: set[int] = set()
        for did in req.drug_ids[:5]:
            d = self.engine.drug(did)
            if d and d["id"] not in seen:
                drugs.append({"drug": d, "pinned": True, "hits": []})
                seen.add(d["id"])
        if not drugs:
            # Không chọn thuốc: chỉ lấy tờ HDSD của thuốc được nhắc tên trong câu hỏi
            # (tránh đưa thuốc không liên quan từ kết quả tìm gần đúng vào ngữ cảnh).
            for d in mentioned_drugs(self.engine, req.question)[:3]:
                full = self.engine.drug(d["id"])
                if full:
                    drugs.append({"drug": full, "pinned": False, "hits": []})
        if not drugs:
            return "", []

        per_drug = budget // len(drugs)
        parts, refs = [], []
        for item in drugs:
            d = item["drug"]
            by_key: dict[str, str] = {}
            for s in d["sections"]:
                by_key[s["key"]] = (by_key.get(s["key"], "") + "\n" + s["content"]).strip()
            order = [k for k in item["hits"] if k in by_key]
            order += [k for k in PRIORITY_SECTIONS if k in by_key and k not in order]
            used, chunks, left = [], [], per_drug
            for k in order:
                if left < 200:
                    break
                text = _clip(by_key[k], min(left, 3500))
                chunks.append(f"[{SECTION_LABELS.get(k, k)}]\n{text}")
                used.append(SECTION_LABELS.get(k, k))
                left -= len(text)
            meta = " · ".join(x for x in [", ".join(d["ingredient_list"]), d.get("atc") or ""] if x)
            parts.append(f'<tai_lieu thuoc="{d["title"]}" hoat_chat="{meta}">\n' + "\n\n".join(chunks)
                         + "\n</tai_lieu>")
            refs.append({"id": d["id"], "title": d["title"], "sections": used, "pinned": item["pinned"]})
        return "<to_hdsd_noi_bo>\n" + "\n".join(parts) + "\n</to_hdsd_noi_bo>", refs

    def build_prompt(self, req: AskRequest) -> tuple[str, list[dict]]:
        ctx, refs = self.local_context(req)
        blocks = [f"<cau_hoi>\n{req.question.strip()}\n</cau_hoi>"]
        if req.patient_summary:
            blocks.append(f"<benh_nhan>\n{req.patient_summary}\n</benh_nhan>")
        if ctx:
            blocks.append(ctx)
        return "\n\n".join(blocks), refs

    def tools(self) -> list[dict]:
        # allowed_callers=["direct"]: gọi tìm kiếm trực tiếp để nhận đủ khối kết quả và trích dẫn
        # theo nguồn (web_search_result_location) cho từng câu trả lời.
        search: dict = {
            "type": "web_search_20260318", "name": "web_search", "allowed_callers": ["direct"],
            "max_uses": self.settings.ai_max_searches, "allowed_domains": list(self.domains),
        }
        if self.use_location:
            search["user_location"] = {"type": "approximate", "country": "VN", "timezone": "Asia/Ho_Chi_Minh"}
        tools: list[dict] = [search]
        if self.settings.ai_max_fetches > 0:
            tools.append({
                "type": "web_fetch_20260318", "name": "web_fetch", "allowed_callers": ["direct"],
                "max_uses": self.settings.ai_max_fetches, "allowed_domains": list(self.domains),
                "citations": {"enabled": True}, "max_content_tokens": 30000,
            })
        return tools

    def _adjust_for(self, e: Exception) -> str | None:
        """Tự sửa cấu hình khi API trả 400 vì một tên miền/vị trí không được hỗ trợ."""
        if type(e).__name__ != "BadRequestError":
            return None
        msg = str(e)
        m = re.search(r"allowed_domains\.(\d+)", msg)
        if m and int(m.group(1)) < len(self.domains) and len(self.domains) > 1:
            bad = self.domains.pop(int(m.group(1)))
            return f"Bỏ qua nguồn không truy cập được: {bad}"
        if self.use_location and ("user_location" in msg or "country" in msg):
            self.use_location = False
            return "Bỏ định vị kết quả tìm kiếm theo Việt Nam"
        return None

    # -- gọi Claude -----------------------------------------------------------
    def _params(self) -> dict:
        return {
            "model": self.settings.ai_model,
            "max_tokens": 64000,
            "system": SYSTEM_PROMPT,
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": self.settings.ai_effort},
            "tools": self.tools(),
            # Nếu model chính từ chối vì lý do chính sách, máy chủ tự thử lại bằng model dự phòng mặc định.
            "betas": ["server-side-fallback-2026-07-01"],
            "fallbacks": "default",
        }

    def ask(self, req: AskRequest) -> Iterator[dict]:
        """Sinh các sự kiện: status, search, fetch, results, text, done | error."""
        t0 = time.monotonic()
        question = req.question.strip()
        rec: dict[str, Any] = {
            "question": question, "patient": req.patient_snapshot, "status": "error", "answer": "",
            "sources": [], "searches": [], "usage": {}, "model": self.settings.ai_model,
        }
        try:
            prompt, refs = self.build_prompt(req)
        except Exception:  # pragma: no cover
            log.exception("build_prompt")
            prompt, refs = f"<cau_hoi>\n{question}\n</cau_hoi>", []
        rec["local_refs"] = refs
        rec["drug_titles"] = "; ".join(r["title"] for r in refs)
        if refs:
            yield {"type": "local", "refs": refs}

        collector = _Collector()
        try:
            client = self.client()
            messages: list[dict] = [{"role": "user", "content": prompt}]
            params = self._params()
            yield {"type": "status", "text": "Đang phân tích câu hỏi…"}
            for turn in range(MAX_CONTINUATIONS + 1):
                msg = None
                for attempt in range(4):
                    try:
                        with client.beta.messages.stream(messages=messages, **params) as stream:
                            for event in stream:
                                for out in collector.on_event(event):
                                    yield out
                            msg = stream.get_final_message()
                        break
                    except Exception as e:
                        fix = None if (attempt == 3 or collector.started) else self._adjust_for(e)
                        if not fix:
                            raise
                        log.warning("Điều chỉnh yêu cầu sau lỗi 400: %s", fix)
                        params["tools"] = self.tools()
                        yield {"type": "status", "text": fix}
                collector.add_message(msg)
                stop = _get(msg, "stop_reason")
                if stop == "pause_turn" and turn < MAX_CONTINUATIONS:
                    # Lượt dài bị tạm dừng phía máy chủ: gửi lại nguyên nội dung assistant để tiếp tục.
                    messages = messages + [{"role": "assistant", "content": _get(msg, "content")}]
                    yield {"type": "status", "text": "Đang tiếp tục tra cứu…"}
                    continue
                break

            stop = collector.stop_reason
            answer, sources = collector.render()
            rec.update(answer=answer, sources=sources, searches=collector.searches, usage=collector.usage,
                       model=collector.model or self.settings.ai_model)
            if stop == "refusal":
                rec["status"] = "refusal"
                rec["error"] = "Model từ chối trả lời yêu cầu này."
                if not answer:
                    rec["answer"] = "_Yêu cầu bị từ chối. Hãy diễn đạt lại câu hỏi theo hướng chuyên môn._"
            elif stop in ("max_tokens", "pause_turn"):
                rec["status"] = "truncated"
                rec["error"] = "Câu trả lời bị cắt ngắn (đạt giới hạn độ dài hoặc số lượt tra cứu)."
            elif not answer.strip():
                rec["status"] = "error"
                rec["error"] = "Không nhận được nội dung trả lời."
            else:
                rec["status"] = "ok"
        except AIUnavailable as e:
            rec["error"] = str(e)
        except Exception as e:
            rec["error"] = _describe_error(e)
            log.warning("AI lookup lỗi: %s", e)
            if collector.text_parts:
                rec["answer"], rec["sources"] = collector.render()
                rec["searches"], rec["usage"] = collector.searches, collector.usage

        rec["duration_ms"] = int((time.monotonic() - t0) * 1000)
        if rec["status"] == "error" and not rec["answer"]:
            # Không lưu các lần lỗi cấu hình/mạng trống rỗng vào lịch sử truy xuất.
            yield {"type": "error", "message": rec["error"]}
            return
        rec["id"] = self.history.save(rec)
        yield {"type": "done", "record": self.history.get(rec["id"])}


class _Collector:
    """Gom nội dung trả lời, trích dẫn và kết quả tìm kiếm qua các lượt stream."""

    def __init__(self):
        self.text_parts: list[tuple[str, list]] = []   # (text, citations)
        self.results: dict[str, dict] = {}             # url -> {title, page_age}
        self.fetch_titles: dict[str, str] = {}         # tiêu đề tài liệu web_fetch -> url
        self.searches: list[dict] = []
        self.usage: dict[str, int] = {}
        self.stop_reason: str | None = None
        self.model: str | None = None
        self.started = False

    # sự kiện stream ------------------------------------------------------------
    def on_event(self, event) -> Iterator[dict]:
        etype = _get(event, "type")
        if etype == "text":
            self.started = True
            yield {"type": "text", "text": _get(event, "text", "")}
        elif etype == "content_block_start":
            block = _get(event, "content_block")
            btype = _get(block, "type")
            if btype == "server_tool_use":
                self.started = True
                name = _get(block, "name")
                yield {"type": "status", "text": "Đang tìm trên nguồn uy tín…" if name == "web_search"
                       else "Đang đọc tài liệu gốc…"}
            elif btype == "thinking":
                yield {"type": "status", "text": "Đang suy luận…"}
        elif etype == "content_block_stop":
            block = _get(event, "content_block")
            btype = _get(block, "type")
            if btype == "server_tool_use":
                inp = _get(block, "input") or {}
                if _get(block, "name") == "web_search" and _get(inp, "query"):
                    yield {"type": "search", "query": _get(inp, "query")}
                elif _get(block, "name") == "web_fetch" and _get(inp, "url"):
                    yield {"type": "fetch", "url": _get(inp, "url"), "domain": _domain(_get(inp, "url"))}
            elif btype == "web_search_tool_result":
                content = _get(block, "content")
                if isinstance(content, list):
                    found = [{"url": _get(r, "url"), "title": _get(r, "title"), "domain": _domain(_get(r, "url", ""))}
                             for r in content if _get(r, "url")]
                    yield {"type": "results", "count": len(found), "items": found[:6]}
                else:
                    yield {"type": "status", "text": f"Lỗi tìm kiếm: {_get(content, 'error_code', '?')}"}

    # tổng hợp sau mỗi lượt -------------------------------------------------------
    def add_message(self, msg) -> None:
        self.stop_reason = _get(msg, "stop_reason")
        self.model = _get(msg, "model") or self.model
        u = _get(msg, "usage")
        if u is not None:
            for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"):
                self.usage[k] = self.usage.get(k, 0) + int(_get(u, k, 0) or 0)
            stu = _get(u, "server_tool_use")
            if stu is not None:
                for k in ("web_search_requests", "web_fetch_requests"):
                    self.usage[k] = self.usage.get(k, 0) + int(_get(stu, k, 0) or 0)
        tool_inputs: dict[str, tuple[str, dict]] = {}
        for b in _get(msg, "content") or []:
            btype = _get(b, "type")
            if btype == "text":
                self.text_parts.append((_get(b, "text", ""), list(_get(b, "citations") or [])))
            elif btype == "server_tool_use":
                inp = _get(b, "input") or {}
                tool_inputs[_get(b, "id")] = (_get(b, "name"), inp)
                if _get(b, "name") == "web_search":
                    self.searches.append({"kind": "search", "query": _get(inp, "query", "")})
                elif _get(b, "name") == "web_fetch":
                    self.searches.append({"kind": "fetch", "url": _get(inp, "url", "")})
            elif btype == "web_search_tool_result":
                content = _get(b, "content")
                if isinstance(content, list):
                    for r in content:
                        url = _get(r, "url")
                        if url and url not in self.results:
                            self.results[url] = {"title": _get(r, "title") or "", "page_age": _get(r, "page_age")}
            elif btype == "web_fetch_tool_result":
                content = _get(b, "content")
                url = _get(content, "url")
                if url:
                    doc = _get(content, "content")
                    title = _get(doc, "title") or ""
                    self.results.setdefault(url, {"title": title, "page_age": _get(content, "retrieved_at")})
                    if title:
                        self.fetch_titles[title] = url

    def _citation_url(self, c) -> tuple[str | None, str]:
        ctype = _get(c, "type")
        url = _get(c, "url")
        title = _get(c, "title") or _get(c, "document_title") or ""
        if not url and ctype in ("char_location", "page_location", "content_block_location"):
            url = self.fetch_titles.get(title)
            if not url and len(self.fetch_titles) == 1:
                url = next(iter(self.fetch_titles.values()))
        return url, title

    def render(self) -> tuple[str, list[dict]]:
        """Ghép văn bản + số trích dẫn [n]; trả về (markdown, danh sách nguồn)."""
        order: dict[str, int] = {}
        sources: list[dict] = []
        out = []
        for text, cits in self.text_parts:
            out.append(text)
            nums = []
            for c in cits:
                url, title = self._citation_url(c)
                if not url:
                    continue
                if url not in order:
                    order[url] = len(sources) + 1
                    info = self.results.get(url, {})
                    sources.append({"n": order[url], "url": url, "title": title or info.get("title") or url,
                                    "domain": _domain(url), "page_age": info.get("page_age"), "cited": True,
                                    "quotes": []})
                src = sources[order[url] - 1]
                quote = (_get(c, "cited_text") or "").strip()
                if quote and quote not in src["quotes"] and len(src["quotes"]) < 3:
                    src["quotes"].append(quote)
                if order[url] not in nums:
                    nums.append(order[url])
            if nums:
                trail = re.search(r"\s*$", out[-1])
                body = out[-1][:trail.start()] if trail else out[-1]
                out[-1] = body + "".join(f"[{n}]" for n in nums) + (trail.group(0) if trail else "")
        for url, info in self.results.items():
            if url not in order:
                sources.append({"n": None, "url": url, "title": info.get("title") or url, "domain": _domain(url),
                                "page_age": info.get("page_age"), "cited": False, "quotes": []})
        return "".join(out).strip(), sources


def mentioned_drugs(engine, question: str) -> list[dict]:
    """Thuốc trong kho có tên/hoạt chất xuất hiện trong câu hỏi (chịu lỗi chính tả, tên tiếng Anh)."""
    from rapidfuzz import fuzz

    from .textnorm import normalize, tokens

    engine.refresh()
    qtoks = [t for t in tokens(normalize(question)) if len(t) >= 4]
    if not qtoks:
        return []

    def hit(word: str) -> float:
        if len(word) < 4:
            return 0.0
        return max((100.0 if t == word else fuzz.ratio(t, word) for t in qtoks), default=0.0)

    scored = []
    for d in engine.drugs:
        keys = []
        title = d["norm_title"].split()
        if title:
            keys.append(title[0])
        for ing in d.get("norm_ings", []):
            words = [w for w in ing.split() if len(w) >= 5 and not w.isdigit()]
            if words:
                keys.append(max(words, key=len))
        best = max((hit(k) for k in keys), default=0.0)
        if best >= 88:
            scored.append((best, d))
    scored.sort(key=lambda t: -t[0])
    return [d for _, d in scored]


def _describe_error(e: Exception) -> str:
    name = type(e).__name__
    msg = str(e)
    if name == "AuthenticationError":
        return ("Xác thực Claude API thất bại: chạy `ant auth login` trên máy chủ hoặc kiểm tra "
                "ANTHROPIC_API_KEY.")
    if name == "PermissionDeniedError":
        return "Tài khoản API không có quyền dùng model hoặc công cụ tìm kiếm web (kiểm tra Console)."
    if name == "RateLimitError":
        return "Vượt giới hạn tốc độ của Claude API, vui lòng thử lại sau ít phút."
    if name == "BadRequestError":
        return f"Yêu cầu không hợp lệ: {msg[:300]}"
    if name in ("APIConnectionError", "APITimeoutError"):
        return "Không kết nối được tới Claude API (kiểm tra mạng / proxy của máy chủ)."
    if name in ("InternalServerError", "OverloadedError") or "overloaded" in msg.lower():
        return "Dịch vụ Claude đang quá tải, vui lòng thử lại."
    if name == "APIStatusError":
        return f"Lỗi từ Claude API: {msg[:300]}"
    return f"Lỗi: {msg[:300]}"


def patient_summary(derived: dict, raw: dict) -> str:
    """Tóm tắt chỉ số bệnh nhân (không định danh) để gửi kèm câu hỏi."""
    lines = []
    if derived.get("age_years") is not None:
        lines.append(f"Tuổi: {derived['display']['age_years']} năm ({derived.get('age_group') or ''})")
    if raw.get("sex"):
        lines.append("Giới: " + ("nam" if raw["sex"] == "M" else "nữ"))
    for k, label, unit in [("weight", "Cân nặng", "kg"), ("height", "Chiều cao", "cm"), ("bmi", "BMI", ""),
                           ("bsa", "Diện tích da", "m²"), ("ibw", "Cân nặng lý tưởng", "kg")]:
        if derived.get(k) is not None:
            lines.append(f"{label}: {derived[k]} {unit}".strip())
    if derived.get("scr_mgdl") is not None:
        lines.append(f"Creatinin huyết thanh: {derived['scr_mgdl']} mg/dL")
    if derived.get("renal") is not None:
        lines.append(f"Chức năng thận: {derived['renal']} mL/phút ({derived.get('renal_source')}; "
                     f"{derived.get('renal_label') or ''})")
    if derived.get("child_pugh"):
        lines.append(f"Chức năng gan: {derived.get('hepatic_label') or derived['child_pugh']}")
    if derived.get("pregnant"):
        lines.append("Đang mang thai")
    if derived.get("breastfeeding"):
        lines.append("Đang cho con bú")
    return "\n".join(lines)


def domain_groups(domains: list[str]) -> list[tuple[str, list[str]]]:
    rest = set(domains)
    out = []
    for label, ds in SOURCE_GROUPS:
        got = [d for d in ds if d in rest]
        rest -= set(got)
        if got:
            out.append((label, got))
    if rest:
        out.append(("Khác", sorted(rest)))
    return out


def sse(event: dict) -> str:
    return "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
