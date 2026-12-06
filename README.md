# Local File & Workspace Organizer Agent (terpadu)

Agen AI lokal (Ollama + LangChain) untuk merapikan folder. Sejak branch `integrasi-jalur-a-b`,
Jalur A (agen CLI) dan Jalur B (organizer isi + Streamlit) dilebur menjadi **satu sistem**:

- **Agen** (warisan Jalur A) adalah pengambil keputusan per file.
- **Klasifikasi isi** (warisan Jalur B) menjadi salah satu *tool* agen (`analyze_file_content`).
- Agen hanya **mengusulkan** (`propose_move`, dry-run). Setelah Anda konfirmasi, executor
  Jalur B memindahkan file dan menulis `.move_log.json`, sehingga **undo** berlaku.
- **Streamlit** dan **CLI** (`main.py`) memakai mesin yang sama (`integrated.py`).

Semua model berjalan lokal lewat Ollama di `localhost`. Tidak ada API eksternal.

## Setup
Butuh Python 3.11+ dan [Ollama](https://ollama.com/download).

```bash
ollama pull qwen2.5:7b          # model bawaan sistem terpadu (bisa diganti)

# Mac
python3.13 -m venv venv
source venv/bin/activate
# Windows (PowerShell)
py -3.13 -m venv venv
venv\Scripts\activate

pip install -r requirements.txt
```

## Menjalankan
```bash
python reset_workspace.py              # kembalikan test_workspace ke kondisi berantakan

# Dashboard (disarankan untuk demo)
streamlit run dashboard.py

# CLI
python main.py                         # interaktif: folder, kategori, rencana, konfirmasi y/N
python main.py ~/Downloads --kategori "Jurnal AI, Ekonomi" --model qwen2.5:7b
python main.py --undo                  # batalkan pemindahan terakhir (folder demo)
python main.py ~/Downloads --undo

# Uji otomatis (tanpa Ollama, LLM dipalsukan)
python -m pytest -q tests
```

Model bawaan bisa diganti dengan variabel lingkungan `DM_MODEL`, opsi `--model`, atau dropdown di dashboard.

## Struktur
- `categories.py`: **satu-satunya** peta ekstensi -> kategori (`.ipynb` = Code di semua jalur).
- `integrated.py`: mesin terpadu. Tool agen (`analyze_file_content`, `classify_by_extension`,
  `propose_move`), orchestrator per file, verifier deterministik, `plan_folder()`, `execute()`.
- `agent.py`: membangun agen LangChain (`create_agent` + `ChatOllama`) dari `integrated.py`.
- `main.py`: CLI terpadu (dry-run -> konfirmasi -> pindah -> laporan, `--undo`).
- `dashboard.py`: UI Streamlit (kategori, rencana + jejak tool call, konfirmasi, laporan, undo).
- `content_organizer.py`: ekstraksi teks, klasifikasi isi (structured output + ambang confidence),
  usulan kategori AI, executor `execute_plan`/`safe_move`, `undo_moves`, laporan pemindahan.
- `tools.py`: tool lama Jalur A (`scan_directory`, `read_text_file`, `move_file`). Agen terpadu
  tidak lagi memakai `move_file`; tool ini dipertahankan untuk uji lama di `tests/accuracy_*.py`.
- `tests/test_integrasi.py`: smoke test rencana -> konfirmasi -> pindah -> undo, batas folder,
  tanpa menimpa, fallback verifier, CLI, dan alur dashboard (AppTest).

Penjelasan lengkap ada di `DOKUMENTASI.md`.
