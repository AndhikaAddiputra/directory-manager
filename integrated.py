"""integrated.py - Sistem terpadu Jalur A + Jalur B.

Peran:
- Agen LangChain (warisan Jalur A) adalah PENGAMBIL KEPUTUSAN per file.
- Klasifikasi isi Jalur B (content_organizer.analyze_content) menjadi salah satu TOOL agen.
- Agen TIDAK memindahkan file. Ia memanggil `propose_move` yang hanya MENCATAT usulan
  (dry-run). Setelah pengguna mengonfirmasi, executor Jalur B (content_organizer.execute_plan)
  yang memindahkan file dan menulis .move_log.json sehingga undo tetap berfungsi.

Alur per file (orchestrator-worker + konteks terisolasi, seperti main.py lama):
1. Orchestrator (kode) mendaftar file di folder kerja.
2. Setiap file mendapat percakapan agen baru yang pendek.
   - File non-dokumen: saran kategori ekstensi sudah ada di pesan -> agen langsung
     memanggil propose_move (1 panggilan LLM).
   - Dokumen (.txt/.md/.pdf/.docx): agen memanggil analyze_file_content (klasifikasi isi,
     confidence rendah -> "Perlu Ditinjau"), lalu propose_move (3 panggilan LLM total).
   - propose_move memakai return_direct=True: putaran agen berhenti di situ, tanpa
     panggilan LLM tambahan untuk "jawaban akhir".
3. Verifier (kode, tanpa LLM) memeriksa usulan. Bila agen tidak mengusulkan atau
   melanggar aturan, agen diberi satu kesempatan ulang; bila tetap gagal, verifier
   memakai aturan deterministik (fallback) dan menandainya di kolom Metode.

Semua panggilan model hanya ke Ollama lokal (ChatOllama, localhost). Tidak ada API eksternal.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from langchain.agents import create_agent
from langchain_core.tools import tool
from langchain_ollama import ChatOllama

import content_organizer as co
import tools as path_a_tools
from categories import CATEGORIES, REVIEW_FOLDER, ext_category, is_content_file

DEFAULT_MODEL = os.environ.get("DM_MODEL", "qwen2.5:7b")
RECURSION_LIMIT = 8      # batas langkah agen per file
MAX_RETRY = 1            # kesempatan ulang dari verifier sebelum fallback

SYSTEM_PROMPT = (
    "Kamu agen perapi file. Kamu menangani SATU file per percakapan dan TIDAK memindahkan "
    "file; kamu hanya mengusulkan lewat propose_move.\n"
    "Aturan:\n"
    "1. Jika pesan menyebut 'Dokumen: ya', panggil analyze_file_content dulu. Lalu panggil "
    "propose_move dengan kategori PERSIS dari hasil analisis (termasuk 'Perlu Ditinjau') dan "
    "ringkasannya.\n"
    "2. Jika analyze_file_content menyatakan tidak ada teks, atau pesan menyebut 'Dokumen: tidak', "
    "panggil propose_move dengan 'Saran kategori ekstensi' dari pesan. Panggil "
    "classify_by_extension hanya bila saran itu tidak ada.\n"
    "3. Selalu pakai path lengkap persis seperti di pesan. Jangan menebak isi file."
)


# ---------------- Status satu kali perencanaan ----------------
@dataclass
class RunState:
    categories: list[str] = field(default_factory=list)
    snippet_chars: int = co.SNIPPET_CHARS
    analyses: dict[str, dict] = field(default_factory=dict)   # path -> hasil analyze_file_content
    proposals: dict[str, dict] = field(default_factory=dict)  # path -> usulan propose_move


_RUN = RunState()


def set_workspace(path: str | Path) -> Path:
    """Satu folder kerja untuk kedua modul lama (tools.py & content_organizer.py)."""
    p = co.set_workspace(path)
    path_a_tools.set_workspace(p)
    return p


def workspace() -> Path:
    return co.WORKSPACE


def list_files() -> list[Path]:
    ws = co.WORKSPACE
    if not ws.exists():
        return []
    return sorted(f for f in ws.iterdir() if f.is_file() and not f.name.startswith("."))


def allowed_categories() -> list[str]:
    seen, out = set(), []
    for c in [*_RUN.categories, *CATEGORIES, REVIEW_FOLDER]:
        if c.lower() not in seen:
            seen.add(c.lower())
            out.append(c)
    return out


def _resolve_inside(file_path: str) -> Path | None:
    """Path di dalam folder kerja (file langsung di akar), selain itu None."""
    ws = co.WORKSPACE.resolve()
    try:
        p = Path(file_path)
        p = (p if p.is_absolute() else ws / p).resolve()
    except (OSError, ValueError):
        return None
    return p if p.parent == ws else None


# ---------------- Tool agen ----------------
@tool
def classify_by_extension(file_path: str) -> str:
    """Kategori file berdasarkan ekstensi (aturan tetap, tanpa LLM). Untuk file non-dokumen."""
    p = _resolve_inside(file_path)
    if p is None:
        return "Akses ditolak: di luar folder yang dipilih"
    return json.dumps({"category": ext_category(p), "confidence": 1.0}, ensure_ascii=False)


@tool
def analyze_file_content(file_path: str) -> str:
    """Membaca cuplikan isi dokumen (.txt/.md/.pdf/.docx) lalu mengklasifikasikannya ke kategori
    pengguna dengan LLM lokal. Mengembalikan JSON: category, confidence, summary.
    Confidence di bawah ambang otomatis menjadi 'Perlu Ditinjau'."""
    p = _resolve_inside(file_path)
    if p is None or not p.is_file():
        return "Akses ditolak atau file tidak ditemukan di folder yang dipilih"
    snippet = co.extract_text(p, _RUN.snippet_chars)
    if not snippet:
        return "File tidak berisi teks yang bisa dibaca. Pakai saran kategori ekstensi."
    a = co.analyze_content(p.name, snippet, _RUN.categories or [REVIEW_FOLDER])
    _RUN.analyses[str(p)] = a.model_dump()
    return json.dumps(a.model_dump(), ensure_ascii=False)


@tool(return_direct=True)
def propose_move(file_path: str, category: str, summary: str = "") -> str:
    """Mencatat USULAN pemindahan file ke folder kategori (dry-run). File BELUM dipindah;
    pemindahan baru terjadi setelah pengguna mengonfirmasi rencana."""
    p = _resolve_inside(file_path)
    if p is None or not p.is_file():
        return "Ditolak: file tidak ada di folder yang dipilih"
    lookup = {c.lower(): c for c in allowed_categories()}
    cat = lookup.get(str(category).strip().lower())
    if cat is None:
        return f"Ditolak: kategori '{category}' tidak dikenal"
    _RUN.proposals[str(p)] = {"category": cat, "summary": summary or ""}
    return f"Usulan dicatat: {p.name} -> {cat} (belum dipindah)"


AGENT_TOOLS = [analyze_file_content, classify_by_extension, propose_move]


# ---------------- Model & agen ----------------
_AGENTS: dict[str, object] = {}


def make_agent_llm(model: str) -> ChatOllama:
    kwargs = dict(model=model, temperature=0, num_ctx=4096)
    if model.startswith(("qwen3", "deepseek-r1")):
        kwargs["reasoning"] = False  # matikan mode thinking: lebih cepat
    return ChatOllama(**kwargs)


def build_agent(llm):
    return create_agent(model=llm, tools=AGENT_TOOLS, system_prompt=SYSTEM_PROMPT)


def get_agent(model: str = DEFAULT_MODEL):
    if model not in _AGENTS:
        _AGENTS[model] = build_agent(make_agent_llm(model))
    return _AGENTS[model]


def set_model(model: str):
    """Model yang sama untuk agen dan klasifikasi isi (satu model termuat di Ollama = lebih cepat)."""
    co.MODEL = model
    co.llm = co._make_llm()


# ---------------- Satu file ----------------
def _file_message(p: Path) -> str:
    doc = is_content_file(p)
    return (
        f"File: {p}\n"
        f"Ekstensi: {p.suffix or '-'}\n"
        f"Saran kategori ekstensi: {ext_category(p)}\n"
        f"Dokumen: {'ya' if doc else 'tidak'}\n"
        "Tangani file ini sesuai aturan."
    )


def _run_agent(agent, messages: list, trace: list) -> list:
    state = None
    for state in agent.stream({"messages": messages}, {"recursion_limit": RECURSION_LIMIT},
                              stream_mode="values"):
        pass
    msgs = state["messages"] if state else messages
    return msgs


def _trace_from(msgs: list) -> list[dict]:
    steps = []
    for m in msgs:
        mtype = getattr(m, "type", None)
        if mtype == "ai":
            for tc in getattr(m, "tool_calls", None) or []:
                steps.append({"jenis": "tool_call", "tool": tc["name"], "isi": json.dumps(tc["args"], ensure_ascii=False)})
            if not getattr(m, "tool_calls", None) and str(m.content).strip():
                steps.append({"jenis": "jawaban", "tool": "", "isi": str(m.content).strip()[:300]})
        elif mtype == "tool":
            steps.append({"jenis": "hasil", "tool": getattr(m, "name", "") or "", "isi": str(m.content)[:300]})
        elif mtype == "human":
            steps.append({"jenis": "instruksi", "tool": "", "isi": str(m.content).splitlines()[0][:300]})
    return steps


def _verify(p: Path) -> str | None:
    """Verifier deterministik. None = usulan sah; selain itu alasan penolakan."""
    key = str(p)
    prop = _RUN.proposals.get(key)
    if prop is None:
        return "belum ada propose_move"
    analysis = _RUN.analyses.get(key)
    if is_content_file(p) and analysis is None and co.extract_text(p, 50):
        return "dokumen berteks harus dianalisis dulu dengan analyze_file_content"
    if analysis is not None and prop["category"].lower() != analysis["category"].lower():
        return f"kategori harus sama dengan hasil analisis: {analysis['category']}"
    if analysis is None and not is_content_file(p) and prop["category"] != ext_category(p):
        return f"file non-dokumen harus memakai saran ekstensi: {ext_category(p)}"
    return None


def plan_file(p: Path, agent) -> tuple[dict, list[dict]]:
    """Jalankan agen untuk satu file. Mengembalikan (baris rencana, jejak tool call)."""
    t0 = time.perf_counter()
    key = str(p)
    _RUN.proposals.pop(key, None)
    _RUN.analyses.pop(key, None)
    messages = [{"role": "user", "content": _file_message(p)}]
    error_note, method = "", ""
    try:
        messages = _run_agent(agent, messages, [])
        problem = _verify(p)
        for _ in range(MAX_RETRY):
            if problem is None:
                break
            _RUN.proposals.pop(key, None)
            messages = _run_agent(agent, list(messages) + [{
                "role": "user", "content": f"Verifier: {problem}. Perbaiki dan panggil propose_move."}], [])
            problem = _verify(p)
    except Exception as e:  # Ollama mati, recursion limit, dsb.
        problem, error_note = f"agen gagal: {e}", str(e)
    trace = _trace_from(messages) if messages and not isinstance(messages[0], dict) else []

    if problem is None:
        prop = _RUN.proposals[key]
        analysis = _RUN.analyses.get(key)
        category = prop["category"]
        confidence = analysis["confidence"] if analysis else 1.0
        summary = (analysis or {}).get("summary") or prop.get("summary", "")
        method = "Agen: isi (LLM)" if analysis else "Agen: ekstensi"
    else:
        # Fallback deterministik (tetap aman: file berteks diklasifikasi kode, bukan agen)
        analysis = _RUN.analyses.get(key)
        if analysis is None and is_content_file(p) and not error_note:
            snippet = co.extract_text(p, _RUN.snippet_chars)
            if snippet:
                analysis = co.analyze_content(p.name, snippet, _RUN.categories or [REVIEW_FOLDER]).model_dump()
        if analysis:
            category, confidence, summary = analysis["category"], analysis["confidence"], analysis["summary"]
        elif error_note and is_content_file(p) and co.extract_text(p, 50):
            category, confidence, summary = REVIEW_FOLDER, 0.0, f"(agen gagal: {error_note[:120]})"
        else:
            category, confidence, summary = ext_category(p), 1.0, ""
        method = "Verifier: fallback"
        trace.append({"jenis": "verifier", "tool": "", "isi": f"{problem} -> fallback ke {category}"})

    tool_calls = sum(1 for s in trace if s["jenis"] == "tool_call")
    row = {
        "Pindah": True, "File": p.name, "Kategori": category,
        "Confidence": round(float(confidence), 2), "Metode": method,
        "Tool calls": tool_calls, "Waktu (dtk)": round(time.perf_counter() - t0, 2),
        "Ringkasan": summary,
    }
    return row, trace


# ---------------- Seluruh folder (dry-run) ----------------
def plan_folder(
    categories: list[str],
    model: str | None = None,
    min_conf: float | None = None,
    snippet_chars: int | None = None,
    agent=None,
    on_file: Callable[[int, int, dict, list], None] | None = None,
) -> tuple[list[dict], dict[str, list], dict]:
    """Buat rencana untuk semua file di folder kerja. TIDAK ada file yang dipindah."""
    model = model or DEFAULT_MODEL
    if agent is None:
        set_model(model)
        agent = get_agent(model)
    if min_conf is not None:
        co.MIN_CONFIDENCE = min_conf
    _RUN.categories = list(categories)
    _RUN.snippet_chars = snippet_chars or co.SNIPPET_CHARS
    _RUN.analyses.clear()
    _RUN.proposals.clear()
    co.CURRENT_CATEGORIES[:] = list(categories)

    files = list_files()
    plan, traces = [], {}
    total_start = time.perf_counter()
    for i, f in enumerate(files):
        row, trace = plan_file(f, agent)
        plan.append(row)
        traces[f.name] = trace
        if on_file:
            on_file(i, len(files), row, trace)
    total = time.perf_counter() - total_start
    llm_rows = [r for r in plan if r["Metode"] == "Agen: isi (LLM)"]
    stats = {
        "Model": model, "Total (dtk)": round(total, 1), "File": len(plan),
        "Rata-rata per file (dtk)": round(total / len(plan), 2) if plan else 0,
        "File via LLM": len(llm_rows),
        "Rata-rata per file LLM (dtk)": round(sum(r["Waktu (dtk)"] for r in llm_rows) / len(llm_rows), 2)
        if llm_rows else 0,
        "Tool calls": sum(r["Tool calls"] for r in plan),
        "Fallback verifier": sum(1 for r in plan if r["Metode"] == "Verifier: fallback"),
        "Perlu Ditinjau": sum(1 for r in plan if r["Kategori"] == REVIEW_FOLDER),
    }
    return plan, traces, stats


def execute(plan: list[dict]) -> tuple[list, list, list]:
    """Jalankan rencana yang sudah dikonfirmasi lewat executor Jalur B (+ .move_log.json)."""
    moves = [(r["File"], r["Kategori"]) for r in plan if r.get("Pindah", True)]
    return co.execute_plan(moves)
