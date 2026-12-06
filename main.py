"""CLI sistem terpadu (Jalur A + Jalur B).

Alur:
1. Pilih folder dan kategori (ketik sendiri atau diusulkan AI dari isi file).
2. Agen menyusun RENCANA per file (dry-run): dokumen dianalisis isinya lewat tool
   analyze_file_content, file lain memakai aturan ekstensi. Jejak tool call dicetak.
3. Rencana ditampilkan; file baru dipindah setelah Anda menjawab "y".
4. Pemindahan memakai executor yang sama dengan dashboard dan dicatat di .move_log.json.
   Batalkan dengan:  python main.py --undo [folder]

Contoh:
    python main.py                       # interaktif, folder demo test_workspace/
    python main.py ~/Downloads --kategori "Jurnal AI, Ekonomi"
    python main.py --undo
"""
import argparse
import sys
from pathlib import Path

import content_organizer as co
import integrated as ig

DEMO = Path(__file__).parent / "test_workspace"


def print_trace(trace):
    for s in trace:
        if s["jenis"] == "tool_call":
            print(f"    [Tool call] {s['tool']}({s['isi']})")
        elif s["jenis"] == "hasil":
            print(f"    [Hasil {s['tool']}] {s['isi'][:160]}")
        elif s["jenis"] == "verifier":
            print(f"    [Verifier] {s['isi']}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Perapi folder berbasis agen AI lokal (Ollama).")
    ap.add_argument("folder", nargs="?", help="folder yang dirapikan (default: test_workspace/)")
    ap.add_argument("--undo", action="store_true", help="kembalikan pemindahan terakhir (.move_log.json)")
    ap.add_argument("--model", default=ig.DEFAULT_MODEL, help=f"model Ollama (default {ig.DEFAULT_MODEL})")
    ap.add_argument("--kategori", help="daftar kategori dipisah koma (lewati pertanyaan)")
    ap.add_argument("--min-conf", type=float, default=co.MIN_CONFIDENCE, help="ambang confidence")
    ap.add_argument("--yes", action="store_true", help="langsung pindahkan tanpa konfirmasi")
    args = ap.parse_args(argv)

    print("=== LOCAL WORKSPACE ORGANIZER AGENT (terpadu) ===")
    folder = args.folder
    if folder is None and not args.undo:
        folder = input(f"Path folder yang ingin dirapikan [{DEMO.resolve()}]: ").strip()
    try:
        ws = ig.set_workspace(folder or DEMO)
    except ValueError as e:
        print(e)
        return 1
    print(f"Folder: {ws}")

    if args.undo:
        n = co.undo_moves(ws)
        print(f"{n} file dikembalikan." if n else "Tidak ada pemindahan yang bisa dibatalkan.")
        return 0

    files = ig.list_files()
    if not files:
        print(f"Tidak ada file lepas di {ws}.")
        return 0

    ig.set_model(args.model)
    if args.kategori:
        cats = [c.strip() for c in args.kategori.split(",") if c.strip()] or ["Dokumen Umum"]
    else:
        cats = co.ask_categories(files)
    print(f"\nKategori dipakai: {', '.join(cats)}\n")

    def on_file(i, n, row, trace):
        print(f"[{i + 1}/{n}] {row['File']} -> {row['Kategori']}  ({row['Metode']}, {row['Waktu (dtk)']} dtk)")
        print_trace(trace)

    plan, _, stats = ig.plan_folder(cats, model=args.model, min_conf=args.min_conf, on_file=on_file)
    print(f"\nTotal {stats['Total (dtk)']} dtk, rata-rata {stats['Rata-rata per file (dtk)']} dtk/file, "
          f"{stats['Tool calls']} tool call, fallback verifier {stats['Fallback verifier']}.")

    print("\n=== RENCANA PEMINDAHAN (dry-run, belum ada yang dipindah) ===")
    for r in plan:
        print(f"- {r['File']} -> {r['Kategori']} (confidence {r['Confidence']:.2f}, {r['Metode']})")
        if r["Ringkasan"]:
            print(f"    ringkasan: {r['Ringkasan']}")
    if not args.yes and input("\nLanjutkan memindahkan? [y/N]: ").strip().lower() != "y":
        print("Dibatalkan. Tidak ada file yang dipindah.")
        return 0

    log, errors, created = ig.execute(plan)
    for err in errors:
        print(f"  [Gagal] {err}")
    print("\n=== LAPORAN AKHIR ===")
    if log:
        report, _ = co.build_move_report(ws, log, created)
        print(report)
        print(f"Log undo: {ws / '.move_log.json'}  (batalkan: python main.py --undo \"{ws}\")")
    else:
        print("Tidak ada file yang dipindah.")
    sisa = [f.name for f in ig.list_files()]
    print("[Verifier] Semua file sudah rapi." if not sisa else f"[Verifier] Masih tersisa: {sisa}")
    return 0 if not errors else 2


if __name__ == "__main__":
    sys.exit(main())
