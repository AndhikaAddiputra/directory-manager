"""Smoke test sistem terpadu TANPA Ollama: LLM agen dan LLM klasifikasi dipalsukan.

Mencakup: rencana (dry-run) -> konfirmasi -> pindah -> undo, confidence rendah ->
'Perlu Ditinjau', jejak tool call, verifier fallback, batas folder, dan tanpa menimpa.
Jalankan:  python -m pytest -q tests
"""
import json
import re
from pathlib import Path

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

import categories
import content_organizer as co
import integrated as ig
import tools

CATS = ["Kuliah", "Keuangan"]


# ---------------- LLM palsu ----------------
class FakeAgentLLM(BaseChatModel):
    """Meniru agen yang patuh: dokumen -> analyze_file_content -> propose_move."""
    mode: str = "patuh"   # "patuh" | "diam" (tidak memanggil tool) | "bandel" (lewati analisis)
    calls: int = 0

    @property
    def _llm_type(self) -> str:
        return "fake-agent"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.calls += 1
        first = next(m for m in messages if m.type == "human").content
        path = re.search(r"File: (.+)", first).group(1).strip()
        saran = re.search(r"Saran kategori ekstensi: (.+)", first).group(1).strip()
        doc = "Dokumen: ya" in first
        tool_msgs = [m for m in messages if m.type == "tool"]
        last = messages[-1]
        n = len(messages)
        if self.mode == "diam":
            msg = AIMessage(content="Saya tidak yakin.")
        elif last.type == "tool" and last.name == "propose_move":
            msg = AIMessage(content="selesai")
        elif doc and self.mode == "patuh" and not any(m.name == "analyze_file_content" for m in tool_msgs):
            msg = AIMessage(content="", tool_calls=[{"name": "analyze_file_content", "args": {"file_path": path}, "id": f"a{n}"}])
        else:
            cat = saran
            for m in tool_msgs:
                if m.name == "analyze_file_content" and m.content.startswith("{"):
                    cat = json.loads(m.content)["category"]
            msg = AIMessage(content="", tool_calls=[{"name": "propose_move", "args": {"file_path": path, "category": cat}, "id": f"p{n}"}])
        return ChatResult(generations=[ChatGeneration(message=msg)])


class FakeStructured:
    def __init__(self, schema):
        self.schema = schema

    def invoke(self, prompt):
        name = re.search(r"Nama file: (.+)", prompt).group(1).strip()
        if "ambigu" in name:
            return self.schema(category="Kuliah", confidence=0.3, summary="Tidak jelas.")
        if "tagihan" in name:
            return self.schema(category="Keuangan", confidence=0.9, summary="Tagihan listrik.")
        return self.schema(category="Kuliah", confidence=0.95, summary="Catatan kuliah.")


class FakeClassifierLLM:
    def with_structured_output(self, schema):
        return FakeStructured(schema)


@pytest.fixture
def ws(tmp_path, monkeypatch):
    root = tmp_path / "ws"
    root.mkdir()
    files = {
        "catatan_kuliah.txt": "Materi kuliah agen AI minggu 3: orchestrator dan worker.",
        "tagihan.md": "Tagihan listrik bulan November Rp 350.000",
        "ambigu.txt": "lorem ipsum",
        "foto.png": "PNGDATA",
        "data.csv": "a,b\n1,2",
        "notebook.ipynb": "{}",
        "misteri.xyz": "???",
        "kosong.pdf": "bukan pdf sungguhan",   # tidak bisa diekstrak -> pakai ekstensi
    }
    for name, text in files.items():
        (root / name).write_text(text, encoding="utf-8")
    monkeypatch.setattr(co, "llm", FakeClassifierLLM())
    monkeypatch.setattr(co, "MIN_CONFIDENCE", 0.6)
    old_co, old_tools = co.WORKSPACE, tools.WORKSPACE
    ig.set_workspace(root)
    yield root
    co.WORKSPACE, tools.WORKSPACE = old_co, old_tools


def snapshot(root: Path) -> dict:
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


EXPECTED = {
    "catatan_kuliah.txt": "Kuliah",
    "tagihan.md": "Keuangan",
    "ambigu.txt": categories.REVIEW_FOLDER,
    "foto.png": "Images",
    "data.csv": "Data",
    "notebook.ipynb": "Code",
    "misteri.xyz": "Others",
    "kosong.pdf": "Documents",
}


def test_plan_confirm_move_undo(ws):
    before = snapshot(ws)
    fake = FakeAgentLLM()
    plan, traces, stats = ig.plan_folder(CATS, agent=ig.build_agent(fake))

    # Dry-run: tidak ada yang berubah
    assert snapshot(ws) == before
    got = {r["File"]: r["Kategori"] for r in plan}
    assert got == EXPECTED
    methods = {r["File"]: r["Metode"] for r in plan}
    assert methods["catatan_kuliah.txt"] == "Agen: isi (LLM)"
    assert methods["foto.png"] == "Agen: ekstensi"
    assert stats["Fallback verifier"] == 0
    # Jejak tool call: dokumen -> analyze lalu propose; gambar -> propose langsung
    doc_tools = [s["tool"] for s in traces["catatan_kuliah.txt"] if s["jenis"] == "tool_call"]
    assert doc_tools == ["analyze_file_content", "propose_move"]
    img_tools = [s["tool"] for s in traces["foto.png"] if s["jenis"] == "tool_call"]
    assert img_tools == ["propose_move"]
    # Hemat round-trip: propose_move return_direct -> 1 panggilan LLM untuk non-dokumen
    n_docs = sum(1 for f in EXPECTED if categories.is_content_file(f))
    assert fake.calls == n_docs * 2 + (len(EXPECTED) - n_docs)

    # Konfirmasi -> eksekusi lewat executor Jalur B
    plan[[r["File"] for r in plan].index("misteri.xyz")]["Pindah"] = False  # pengguna melewati satu file
    log, errors, created = ig.execute(plan)
    assert errors == []
    assert len(log) == len(EXPECTED) - 1
    assert (ws / "misteri.xyz").is_file()
    for name, cat in EXPECTED.items():
        if name != "misteri.xyz":
            assert (ws / cat / name).is_file(), name
    assert (ws / ".move_log.json").is_file()
    assert "Kuliah" in created

    report, summary = co.build_move_report(ws, log, created)
    assert "Laporan pemindahan" in report

    # Undo -> kembali persis seperti semula
    restored = co.undo_moves(ws)
    assert restored == len(EXPECTED) - 1
    assert snapshot(ws) == before
    assert not (ws / ".move_log.json").exists()


def test_verifier_fallback_when_agent_silent(ws):
    plan, traces, stats = ig.plan_folder(CATS, agent=ig.build_agent(FakeAgentLLM(mode="diam")))
    assert {r["File"]: r["Kategori"] for r in plan} == EXPECTED
    assert all(r["Metode"] == "Verifier: fallback" for r in plan)
    assert stats["Fallback verifier"] == len(EXPECTED)


def test_verifier_rejects_skipped_analysis(ws):
    plan, traces, _ = ig.plan_folder(CATS, agent=ig.build_agent(FakeAgentLLM(mode="bandel")))
    rows = {r["File"]: r for r in plan}
    # agen melewatkan analisis isi -> verifier tetap memastikan klasifikasi isi dipakai
    assert rows["tagihan.md"]["Kategori"] == "Keuangan"
    assert rows["ambigu.txt"]["Kategori"] == categories.REVIEW_FOLDER
    assert rows["tagihan.md"]["Metode"] == "Verifier: fallback"
    assert rows["foto.png"]["Metode"] == "Agen: ekstensi"


def test_agent_error_is_safe(ws):
    class Boom(FakeAgentLLM):
        def _generate(self, *a, **k):
            raise ConnectionError("Ollama tidak berjalan")

    plan, traces, _ = ig.plan_folder(CATS, agent=ig.build_agent(Boom()))
    rows = {r["File"]: r for r in plan}
    assert rows["catatan_kuliah.txt"]["Kategori"] == categories.REVIEW_FOLDER
    assert rows["foto.png"]["Kategori"] == "Images"
    assert all(p.is_file() for p in ws.iterdir() if not p.name.startswith("."))


def test_no_overwrite(ws):
    (ws / "Images").mkdir()
    (ws / "Images" / "foto.png").write_text("LAMA", encoding="utf-8")
    log, errors, _ = co.execute_plan([("foto.png", "Images")], ws)
    assert errors == []
    assert (ws / "Images" / "foto.png").read_text() == "LAMA"
    assert (ws / "Images" / "foto_1.png").read_text() == "PNGDATA"
    assert co.undo_moves(ws) == 1
    assert (ws / "foto.png").read_text() == "PNGDATA"
    assert (ws / "Images" / "foto.png").read_text() == "LAMA"


def test_workspace_boundary(ws, tmp_path):
    outside = tmp_path / "rahasia.txt"
    outside.write_text("JANGAN DISENTUH", encoding="utf-8")
    ig._RUN.categories = CATS
    assert "ditolak" in ig.analyze_file_content.invoke({"file_path": str(outside)}).lower()
    assert "ditolak" in ig.propose_move.invoke({"file_path": str(outside), "category": "Kuliah"}).lower()
    assert "ditolak" in ig.propose_move.invoke({"file_path": "../rahasia.txt", "category": "Kuliah"}).lower()
    assert "ditolak" in ig.propose_move.invoke({"file_path": str(ws / "foto.png"), "category": "../../etc"}).lower()
    log, errors, _ = co.execute_plan([("../rahasia.txt", "Kuliah"), (str(outside), "Kuliah")], ws)
    assert log == [] and len(errors) == 2
    assert outside.read_text() == "JANGAN DISENTUH"
    # kategori jahat tetap di dalam folder kerja
    log, errors, _ = co.execute_plan([("data.csv", ".."), ("foto.png", "../x")], ws)
    for e in log:
        assert Path(e["to"]).resolve().is_relative_to(ws.resolve())
    assert not (tmp_path / "data.csv").exists()
    # symlink ke luar ditolak
    (ws / "tautan.txt").symlink_to(outside)
    log, errors, _ = co.execute_plan([("tautan.txt", "Kuliah")], ws)
    assert log == [] and outside.read_text() == "JANGAN DISENTUH"
    with pytest.raises(ValueError):
        ig.set_workspace("/")
    # propose_move tidak memindahkan file
    assert "dicatat" in ig.propose_move.invoke({"file_path": str(ws / "misteri.xyz"), "category": "Others"})
    assert (ws / "misteri.xyz").is_file()


def test_single_extension_map():
    assert co.EXT_RULES is categories.EXT_MAP and tools.EXT_MAP is categories.EXT_MAP
    for cat, exts in categories.EXT_MAP.items():
        for ext in exts:
            f = Path(f"x{ext}")
            assert co.ext_category(f) == tools._saran_kategori(f) == cat
    assert co.ext_category(Path("a.IPYNB")) == "Code"


def test_cli_dry_run_confirm_and_undo(ws, monkeypatch, capsys):
    import main
    monkeypatch.setattr(ig, "get_agent", lambda model=ig.DEFAULT_MODEL: ig.build_agent(FakeAgentLLM()))
    monkeypatch.setattr(ig, "set_model", lambda model: None)
    before = snapshot(ws)
    monkeypatch.setattr("builtins.input", lambda *_: "n")
    assert main.main([str(ws), "--kategori", "Kuliah, Keuangan"]) == 0
    assert snapshot(ws) == before   # ditolak -> tidak ada yang pindah
    monkeypatch.setattr("builtins.input", lambda *_: "y")
    assert main.main([str(ws), "--kategori", "Kuliah, Keuangan"]) == 0
    out = capsys.readouterr().out
    assert "[Tool call] analyze_file_content" in out and "RENCANA PEMINDAHAN" in out
    assert (ws / "Kuliah" / "catatan_kuliah.txt").is_file()
    assert main.main([str(ws), "--undo"]) == 0
    assert snapshot(ws) == before


def test_dashboard_renders():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "dashboard.py"), default_timeout=60)
    at.run()
    assert not at.exception


def test_dashboard_full_flow(ws, monkeypatch):
    """Dashboard: agen -> rencana + jejak -> konfirmasi -> pindah -> laporan -> undo."""
    from streamlit.testing.v1 import AppTest
    monkeypatch.setattr(ig, "get_agent", lambda model=ig.DEFAULT_MODEL: ig.build_agent(FakeAgentLLM()))
    monkeypatch.setattr(ig, "set_model", lambda model: None)
    before = snapshot(ws)
    at = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "dashboard.py"), default_timeout=60)
    at.session_state["folder_path"] = str(ws)
    at.session_state["cats_raw"] = "Kuliah, Keuangan"
    at.run()

    def button(label):
        return next(b for b in at.button if b.label == label)

    button("Mulai analisis").click().run()
    assert not at.exception
    plan = at.session_state["plan"]
    assert {r["File"]: r["Kategori"] for r in plan} == EXPECTED
    assert at.session_state["traces"]["tagihan.md"]
    assert snapshot(ws) == before  # dry-run
    at.checkbox[0].check().run()
    button("Pindahkan file").click().run()
    assert not at.exception
    assert (ws / "Keuangan" / "tagihan.md").is_file()
    assert (ws / ".move_log.json").is_file()
    assert "Laporan pemindahan" in at.session_state["move_report"]
    button("Kembalikan pemindahan terakhir").click().run()
    assert not at.exception
    assert snapshot(ws) == before
