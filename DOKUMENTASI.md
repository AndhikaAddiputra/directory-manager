# Directory Manager

Aplikasi perapi folder yang berjalan sepenuhnya di komputer sendiri. Model bahasanya dilayani oleh [Ollama](https://ollama.com/download). Tidak ada berkas yang dikirim ke layanan awan. Yang dipindai hanya file yang terletak langsung di folder yang dipilih. Isi subfolder tidak ikut.

Repositori: https://github.com/AndhikaAddiputra/directory-manager

Sejak branch `integrasi-jalur-a-b`, dua jalur lama (agen CLI dan organizer isi) **dilebur menjadi satu sistem**. Agen LangChain dari Jalur A menjadi pengambil keputusan, klasifikasi isi dari Jalur B menjadi salah satu tool agen, executor dan undo Jalur B dipakai untuk memindahkan file, dan Streamlit menjadi antarmukanya. CLI `main.py` memakai mesin yang sama.

| Masuk | Mesin | Model bawaan | Yang memutuskan kategori |
|---|---|---|---|
| `streamlit run dashboard.py` | `integrated.py` | `qwen2.5:7b` | Agen. Dokumen berteks lewat tool `analyze_file_content` (kategori pengguna, confidence rendah ke `Perlu Ditinjau`). File lain lewat aturan ekstensi. |
| `python main.py` | `integrated.py` | `qwen2.5:7b` | Sama dengan dashboard. |
| `python content_organizer.py` | `content_organizer.py` | `qwen3.5:9b` | CLI lama Jalur B, tetap ada untuk perbandingan. Tanpa agen. |

## Sistem terpadu

Alurnya ada di `integrated.py`. Dashboard dan `main.py` hanya memanggil `plan_folder()` lalu `execute()`.

1. **Folder dan kategori.** Pengguna memilih folder. Kategori diketik sendiri atau diusulkan AI dari cuplikan isi file (`propose_categories`), lalu bisa diedit.
2. **Perencanaan oleh agen (dry-run).** Orchestrator (kode) mendaftar file yang langsung ada di folder. Setiap file mendapat percakapan agen baru yang pendek (konteks terisolasi), berisi path, ekstensi, saran kategori ekstensi, dan tanda `Dokumen: ya/tidak`.
   - File non-dokumen: agen langsung memanggil `propose_move` dengan saran ekstensi. **1 panggilan LLM.**
   - Dokumen (`.txt`, `.md`, `.pdf`, `.docx`): agen memanggil `analyze_file_content` (1 panggilan LLM klasifikasi dengan structured output), lalu `propose_move` dengan kategori hasil analisis. **3 panggilan LLM.** Jika dokumen tidak berisi teks yang bisa dibaca, agen memakai saran ekstensi.
   - `propose_move` memakai `return_direct=True`, jadi putaran agen berhenti setelah usulan dicatat tanpa panggilan LLM tambahan untuk "jawaban akhir".
   - `propose_move` **tidak memindahkan file**. Ia hanya mencatat usulan.
3. **Verifier deterministik** (tanpa LLM) memeriksa setiap usulan: harus ada, dokumen berteks harus sudah dianalisis, kategori dokumen harus sama dengan hasil analisis (agen tidak boleh mengabaikan `Perlu Ditinjau`), dan file non-dokumen harus memakai aturan ekstensi. Jika melanggar, agen diberi satu kesempatan ulang. Jika tetap gagal, atau Ollama error, verifier memakai aturan deterministik dan menandai baris itu `Verifier: fallback`. Dokumen yang gagal dianalisis karena error masuk `Perlu Ditinjau`.
4. **Rencana dan jejak.** Setiap baris rencana berisi file, kategori, confidence, metode (`Agen: isi (LLM)`, `Agen: ekstensi`, atau `Verifier: fallback`), jumlah tool call, waktu, dan ringkasan. Jejak tool call per file (instruksi, tool call beserta argumen, hasil tool, catatan verifier) ditampilkan di dashboard dan dicetak di CLI sebagai bukti keputusan agen.
5. **Konfirmasi.** Di dashboard, pengguna bisa mengubah kategori, menghilangkan centang, lalu mencentang "Saya sudah memeriksa rencana di atas" dan menekan "Pindahkan file". Di CLI, pengguna menjawab `y`.
6. **Eksekusi.** `content_organizer.execute_plan` memindahkan file dengan `safe_move` (tidak menimpa, nama bentrok diberi akhiran `_1`), menulis `.move_log.json`, dan menghasilkan laporan pemindahan.
7. **Undo.** Tombol "Kembalikan pemindahan terakhir" di dashboard atau `python main.py --undo [folder]`.

Agen dan klasifikasi isi memakai **model yang sama** (`integrated.set_model`) supaya Ollama cukup memuat satu model. Model agen: `ChatOllama`, `temperature=0`, `num_ctx=4096`. Untuk model `qwen3*`, mode thinking dimatikan. `recursion_limit` per file adalah 8.

### Tool agen terpadu

| Tool | Fungsi | LLM? |
|---|---|---|
| `analyze_file_content(file_path)` | Ekstrak cuplikan isi lalu klasifikasi ke kategori pengguna. Mengembalikan JSON `category`, `confidence`, `summary`. Confidence di bawah ambang menjadi `Perlu Ditinjau`. | Ya (1 panggilan) |
| `classify_by_extension(file_path)` | Kategori dari `categories.py`. | Tidak |
| `propose_move(file_path, category, summary)` | Mencatat usulan. Kategori harus salah satu kategori pengguna, kategori ekstensi, atau `Perlu Ditinjau`. | Tidak |

Ketiga tool menolak path di luar folder kerja dan path di subfolder.

### Peta ekstensi tunggal

Peta ekstensi kini hanya ada di `categories.py`. `tools.EXT_MAP` dan `content_organizer.EXT_RULES` menunjuk objek yang sama. Perbedaan lama soal `.ipynb` sudah hilang: `.ipynb` masuk `Code` di semua jalur.

## Isi proyek

| Berkas | Peran |
|---|---|
| `categories.py` | Satu-satunya peta ekstensi ke kategori, `REVIEW_FOLDER`, dan daftar ekstensi dokumen. |
| `integrated.py` | Mesin terpadu: tool agen, orchestrator per file, verifier, `plan_folder()`, `execute()`. |
| `main.py` | CLI terpadu: rencana (dry-run) dengan jejak tool call, konfirmasi `y/N`, pemindahan, laporan, `--undo`. |
| `agent.py` | Membangun agen LangChain (`create_agent` + `ChatOllama`) dari `integrated.py`. |
| `tools.py` | Tool lama Jalur A (`scan_directory`, `read_text_file`, `move_file`) dan batas folder kerja. Agen terpadu tidak memakai `move_file`. |
| `content_organizer.py` | Ekstraksi teks, klasifikasi isi, usulan kategori, executor `execute_plan`, pemindahan aman, undo, laporan. |
| `dashboard.py` | Antarmuka Streamlit untuk sistem terpadu. Nama tampilan: Organizer. |
| `reset_workspace.py` | Menghapus `test_workspace/` lalu menyalin ulang `test_workspace_backup/`. |
| `test_workspace_backup/` | Kondisi demo yang berantakan. |
| `.streamlit/config.toml` | Tema terang dashboard. |
| `requirements.txt` | Semua dependensi (agen, dashboard, ekstraksi dokumen, pytest). |
| `tests/accuracy_scale.py` | Uji kategori dan pemindahan pada 100, 1.000, dan 10.000 file. |
| `tests/accuracy_recovery.py` | Uji undo, benturan nama, dan batas folder. |
| `tests/test_integrasi.py` | Smoke test sistem terpadu tanpa Ollama (LLM palsu). |
| `README.md` | Petunjuk singkat sistem terpadu. |

`venv/` tidak ikut ke git.

## Menjalankan

Python yang dipakai di mesin ini adalah 3.13. README menyebut 3.10 ke atas.

```bash
ollama pull qwen2.5:7b

python3.13 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

`qwen2.5:7b` adalah model bawaan sistem terpadu (agen dan klasifikasi isi). Model lain bisa dipilih di dashboard, dengan `--model`, atau variabel lingkungan `DM_MODEL`. `python content_organizer.py` (CLI lama Jalur B) masih memakai `qwen3.5:9b` secara bawaan.

```bash
python main.py
python main.py /path/ke/folder --kategori "Jurnal AI, Ekonomi"
python main.py --undo
python -m pytest -q tests
python content_organizer.py
python content_organizer.py /path/ke/folder
streamlit run dashboard.py
python reset_workspace.py
python tests/accuracy_scale.py
python tests/accuracy_recovery.py
```

Dari folder proyek, pemanggilan yang setara memakai `./venv/bin/python` dan `./venv/bin/streamlit` tanpa mengaktifkan venv. Streamlit memakai port bawaan 8501.

## Batas folder

Kedua jalur menolak folder yang sama.

- Path kosong.
- Path yang tidak ada, atau yang bukan folder.
- Path relatif diselesaikan terhadap direktori kerja saat ini, lalu dijadikan absolut.
- `~` dikembangkan.
- Akar filesystem, misalnya `/`, ditolak.
- Pemindahan hanya boleh menuju lokasi di dalam folder yang sudah dipilih.

Di `tools.py`, path relatif pada tool dianggap relatif terhadap folder kerja. Kalau path yang sudah diselesaikan tidak berada di dalam folder itu, tool mengembalikan kalimat akses ditolak dan tidak melempar ke luar. `safe_move` di content organizer melempar `ValueError`.

File yang namanya diawali titik tidak dipindai. `.move_log.json` dan `.rahasia.txt` tidak muncul di daftar. Isi subfolder juga tidak dipindai. File yang sudah masuk `Documents/` atau kategori lain tidak diangkat kembali ke akar oleh scan.

## Jalur agen CLI (lama, sebelum integrasi)

Bagian ini menjelaskan perilaku `main.py` sebelum integrasi (commit `4a63a5f`) dan dipertahankan sebagai acuan evaluasi lama. Sejak integrasi, `main.py` memakai sistem terpadu di atas.

Alurnya ada di `main.py`.

1. Pengguna mengisi path. Kosong berarti `test_workspace/` di samping `main.py`.
2. `scan_directory` mengembalikan satu baris per file: path lengkap, ekstensi, saran kategori, dan tanda bahwa `.txt` atau `.md` wajib dibaca.
3. Setiap baris menjadi satu percakapan baru. Konteksnya sengaja pendek supaya model 7B tidak kehilangan instruksi.
4. Agen boleh memanggil tool sendiri. `recursion_limit` satu file adalah 12.
5. Verifier tanpa model mengecek apakah nama file itu masih ada di akar. Kalau masih, agen diminta memanggil `move_file` lagi, paling banyak dua kali.
6. Laporan akhir menandai setiap file `OK` atau `GAGAL`, lalu mengulang daftar file yang masih tertinggal di akar.

Prompt sistem di `agent.py` menyuruh model mengikuti saran kategori dari hasil scan, membaca `.txt` dan `.md` sebelum meringkas, dan tidak menebak isi. Ringkasan yang diharapkan satu kalimat, dari teks yang benar-benar dibaca.

Model agen: `ChatOllama`, `qwen2.5:7b`, `temperature=0`, `num_ctx=8192`.

### Tool

`scan_directory(folder_path)` hanya membaca satu tingkat. Folder kosong mengembalikan kalimat bahwa tidak ada file untuk dirapikan.

`read_text_file(file_path)` hanya menerima `.txt` dan `.md`. File lain ditolak. Isi dipotong di 1000 karakter. Encoding yang rusak diabaikan per karakter.

`move_file(source_path, category)` hanya menerima kategori tetap:

`Documents`, `Images`, `Videos`, `Audio`, `Code`, `Data`, `Archives`, `Others`.

Kategori lain ditolak dan file tidak bergerak. Folder tujuan dibuat kalau belum ada. Kalau nama yang sama sudah ada di tujuan, file dilewati. Isi yang lama tidak ditimpa, dan file baru tetap di tempatnya. Kalau berhasil, kembaliannya `{nama} dipindahkan ke {kategori}/`.

Agen lama ini tidak menulis `.move_log.json` dan tidak punya undo (sudah diatasi oleh sistem terpadu). Mengembalikan demo hanya lewat `reset_workspace.py`, dan itu menghapus seluruh `test_workspace/`.

## Jalur organizer isi

Fungsi di bagian ini kini dipakai sistem terpadu sebagai tool dan executor.

`content_organizer.py` mengerjakan klasifikasi. Dashboard dan CLI-nya memakai fungsi yang sama.

### Ekstraksi teks

`extract_text` hanya mengisi cuplikan untuk empat jenis file.

| Ekstensi | Cara baca | Batas sebelum dipotong |
|---|---|---|
| `.txt`, `.md` | UTF-8, kesalahan diabaikan | Empat kali panjang cuplikan, lalu dipotong |
| `.pdf` | `pypdf`, tiga halaman pertama | Teks halaman digabung |
| `.docx` | `python-docx`, 40 paragraf pertama | Teks paragraf digabung |

Jenis lain, file rusak, atau hasil kosong mengembalikan string kosong. Spasi berlebih diratakan. Panjang akhir mengikuti `SNIPPET_CHARS`, bawaan 800 karakter. Di dashboard, slider cuplikan berjalan dari 200 sampai 2000, langkah 100.

### Klasifikasi

Kalau cuplikan tidak kosong, satu panggilan terstruktur ke Ollama menghasilkan `FileAnalysis`: kategori, confidence antara 0 dan 1, dan ringkasan satu sampai dua kalimat berbahasa Indonesia. Kategori harus tepat satu dari daftar yang diberikan pengguna. Pencocokan nama kategori tidak memedulikan huruf besar.

Dua kondisi mengirim file ke folder `Perlu Ditinjau`.

- Nama kategori dari model tidak ada di daftar.
- Confidence di bawah ambang. Bawaan `MIN_CONFIDENCE` adalah 0.6. Dashboard mengubahnya lewat slider 0 sampai 1, langkah 0.05.

Kalau panggilan model gagal, hasilnya juga `Perlu Ditinjau` dengan confidence 0 dan ringkasan yang memuat pesan gagal.

Kalau cuplikan kosong, kategori diambil dari aturan ekstensi dengan confidence 1.0 dan tanpa ringkasan. Tidak ada panggilan model. `.txt` yang kosong tetap jatuh ke `Documents` lewat aturan ekstensi, karena tidak ada teks yang bisa dikirim.

Usulan kategori memakai paling banyak delapan file yang berhasil diekstrak, masing-masing 300 karakter. Model diminta mengusulkan 3 sampai 8 nama folder yang singkat. Di CLI, pengguna bisa menerima usulan itu atau mengetik daftar baru. Daftar kosong menjadi satu kategori, `Dokumen Umum`.

### CLI content organizer

```bash
python content_organizer.py
python content_organizer.py /path/ke/folder
```

Tanpa argumen, path bawaan adalah `./test_workspace`, lalu program menanyakan path. Urutannya: pilih kategori, analisis semua file tanpa memindahkan apa pun, tampilkan rencana, minta konfirmasi `y`. Selain `y`, tidak ada file yang pindah. Kalau dilanjutkan, setiap pemindahan dicatat di `{folder}/.move_log.json`.

### Dashboard

Halaman memakai Streamlit, layout lebar, sidebar disembunyikan. Saat pertama dibuka, kolom path kosong. Placeholder-nya:

`Pilih folder atau masukan path folder yang ingin dirapihkan`

Tidak ada pengalihan otomatis ke `test_workspace`.

Bagian atas kartu adalah hero biru dengan merek Organizer, tautan jangkar File, Kategori, Analisis, dan Riwayat, serta tombol Reset folder. Judulnya "Rapikan folder, powered by AI". Di bawahnya ada kolom path dan tombol ikon folder.

Di macOS, tombol itu menjalankan `osascript` dengan dialog `choose folder`. Membatalkan dialog tidak menampilkan peringatan. Kalau pemilih gagal, muncul peringatan untuk menempel path. Di sistem lain, pemilih memakai tkinter. Lingkungan virtual proyek ini tidak memuat `_tkinter`, jadi di luar macOS tombol itu bisa jatuh ke peringatan yang sama. Path tetap bisa diketik.

Path yang tidak valid menampilkan pesan dari `set_workspace` dan tidak mengubah daftar file. Mengganti folder yang aktif menghapus rencana analisis yang sedang tersimpan.

Angka di bawah hero adalah jumlah file lepas dan jumlah kategori yang sudah diketik. Belum ada path berarti jumlah file nol.

Pengaturan analisis ada di tiga kolom: model Ollama, ambang confidence, dan panjang cuplikan. Daftar model diambil dari paket Python `ollama` kalau terpasang dan daemon-nya menjawab. Kalau tidak, pilihannya `qwen2.5:7b` dan `qwen3.5:9b`.

Tabel file menampilkan nama, tipe, ukuran dalam KB, dan jalur keputusan. `.txt`, `.md`, `.pdf`, dan `.docx` ditandai "Agen + analisis isi (LLM)". Sisanya "Agen + aturan ekstensi".

Kategori bisa diketik sendiri, dipisah koma, atau diminta dari model lewat tombol usulan. Analisis tidak bisa dimulai sebelum ada file dan ada sedikitnya satu kategori.

Tombol "Mulai analisis" menjalankan agen terpadu (`integrated.plan_folder`). Selama analisis, progress menampilkan nama file, kategori usulan, dan metodenya. Selesai, rencana muncul sebagai tabel yang bisa diedit. Belum ada file yang dipindah pada tahap ini.

- Centang `Pindah` bisa dihilangkan untuk melewati file.
- Kategori bisa diganti dari dropdown. Isinya gabungan kategori pengguna, `Perlu Ditinjau`, `Others`, kunci aturan ekstensi, dan kategori yang sudah ada di rencana.
- Nama file, confidence, metode, jumlah tool call, waktu, dan ringkasan tidak bisa diedit.
- Grafik batang menghitung file yang masih dicentang per kategori.
- Expander "Jejak tool call agen per file" menampilkan setiap langkah agen: instruksi, tool call beserta argumennya, hasil tool, dan catatan verifier.

Lima metrik menyertai rencana: waktu total, rata-rata detik per file (semua file, acuan IK-5 ≤ 10 detik), jumlah file yang dianalisis isinya dibanding seluruh file, jumlah tool call agen (dengan jumlah fallback verifier di tooltip), dan jumlah `Perlu Ditinjau`.

Pemindahan membutuhkan centang "Saya sudah memeriksa rencana di atas" lalu dijalankan oleh `content_organizer.execute_plan`. Setiap keberhasilan ditambah ke log. Log lama ditimpa bila ada file yang berhasil dipindah. Halaman kemudian dimuat ulang. File yang gagal tidak menggagalkan file lain, dan pesan gagalnya tetap tampil.

Setelah ada file yang berhasil dipindahkan, bagian Laporan pemindahan muncul. Ringkasannya menyebut folder yang baru dibuat dan jumlah file di setiap folder tujuan. Tombol **Unduh laporan** mengunduh `laporan-pemindahan.md`. Isi berkas itu: folder yang dibuat pada pemindahan ini, lalu daftar lengkap berkas di setiap folder tujuan. Berkas yang baru dipindahkan ditandai "dipindahkan sekarang". Berkas yang sudah ada di folder itu tetap tercantum tanpa tanda. Laporan hilang dari halaman kalau folder diganti, di-reset, atau pemindahan dibatalkan.

Riwayat run hanya hidup di `session_state` selama tab itu terbuka. Isinya bisa diunduh sebagai `riwayat_run.csv`. Menutup tab mengosongkannya. Riwayat tidak menulis ke disk.

Tema di `.streamlit/config.toml` memakai latar `#c5ced6`, primer `#12315c`, teks `#12243f`, dan toolbar mode viewer. Kartu, hero, dan tipografi diatur di CSS dalam `dashboard.py`.

## Aturan ekstensi

Huruf besar tidak berpengaruh. `.MP4` dan `.mp4` sama. Yang dilihat hanya sufiks terakhir, jadi `laporan.final.pdf` adalah `.pdf`, dan `arsip.tar.gz` adalah `.gz`.

Peta ini hanya didefinisikan di `categories.py` dan dipakai semua modul. `.ipynb` masuk Code di semua jalur.

### Documents

`.txt` `.md` `.pdf` `.doc` `.docx` `.ppt` `.pptx` `.rtf` `.odt`

Di organizer, aturan ini hanya dipakai kalau teks tidak bisa diambil. PDF dan DOCX yang ada teksnya mengikuti kategori pengguna.

### Images

`.png` `.jpg` `.jpeg` `.gif` `.webp` `.svg` `.bmp` `.tif` `.tiff` `.heic` `.ico`

### Videos

`.mp4` `.mov` `.m4v` `.avi` `.mkv` `.webm` `.wmv` `.flv` `.mpeg` `.mpg` `.3gp` `.m2ts` `.vob` `.ogv` `.hevc` `.hvc` `.h265` `.h264`

`.ts` dan `.mts` bukan video. Keduanya ada di Code. Transport stream video adalah `.m2ts`.

### Audio

`.mp3` `.wav` `.flac` `.aac` `.m4a` `.ogg` `.oga` `.opus` `.wma` `.aiff` `.aif` `.alac` `.mid` `.midi` `.amr`

### Code

`.py` `.js` `.ts` `.tsx` `.mts` `.cts` `.jsx` `.java` `.c` `.cpp` `.h` `.html` `.css` `.ipynb`

### Data

`.csv` `.tsv` `.xlsx` `.xls` `.json` `.xml`

CSV dan spreadsheet tidak lagi masuk Documents.

### Archives

`.zip` `.rar` `.tar` `.gz` `.bz2` `.7z`

### Others

Semua sufiks yang tidak ada di peta, termasuk file tanpa ekstensi.

## Pemindahan di content organizer

`safe_move` menyelesaikan path sumber lebih dulu. Symlink yang mengarah ke luar folder ditolak, dan berkas di luar itu tidak berubah. Nama kategori dibersihkan dari karakter `\ / : * ? " < > |`. Nama yang kosong setelah dibersihkan menjadi `Perlu Ditinjau`. Karena garis miring dihapus, kategori seperti `../../tmp` menjadi nama folder `....tmp` di dalam folder kerja, bukan path di luar. Kategori yang setelah dibersihkan menunjuk ke akar atau ke luar (misalnya `..` atau `.`) dialihkan ke `Perlu Ditinjau`.

Kalau tujuan sudah ada, file tidak ditimpa. Nama baru memakai `{nama}_{angka}{ekstensi}`, mulai dari 1. Isi file lama tetap di nama aslinya.

`tools.move_file` tidak menambahkan akhiran. Nama yang bentrok dilewati.

## Undo dan reset

Log undo berbentuk daftar JSON. Setiap entri punya `from` (path sebelum pindah) dan `to` (path sesudah pindah).

`undo_moves` membaca log, memproses dari entri terakhir, dan hanya memindahkan kalau kedua path berada di dalam folder kerja. Tujuan tidak boleh sudah ada. Folder tujuan dibuat kalau perlu. Setelah file kembali, folder kategori yang kosong dihapus. Log kemudian dihapus. Undo kedua pada log yang sudah hilang mengembalikan 0. Entri yang JSON-nya rusak membuat fungsi mengembalikan 0 tanpa memindahkan apa pun. Entri yang mengarah ke luar folder diabaikan.

Dashboard punya dua tombol yang berbeda.

**Reset folder**, di hero, mengikuti path yang sedang terisi dan tidak mengubah isi kolom itu.

- Path kosong menampilkan placeholder sebagai error.
- Path yang sama dengan `test_workspace/` proyek menjalankan `reset_workspace.py`.
- Path lain memanggil `undo_moves`. Kalau tidak ada log, pesannya menyatakan tidak ada pemindahan yang bisa di-reset.

**Kembalikan pemindahan terakhir**, di bagian bawah, hanya muncul kalau folder aktif punya `.move_log.json`. Tombol itu selalu memakai `undo_moves`, termasuk untuk folder demo.

`reset_workspace.py` menghapus `test_workspace/` seluruhnya, lalu menyalin `test_workspace_backup/`. File yang dibuat di dalam demo setelah backup, dan subfolder hasil percobaan, ikut hilang. Salinan cadangan tidak diubah.

Isi cadangan:

| Berkas | Isi |
|---|---|
| `catatan_kuliah.txt` | Satu kalimat tentang agent, tool, dan context engineering. |
| `ide_hackathon.md` | Ide agent lokal untuk merapikan folder. |
| `script_python.py` | `print('halo dari script python')` |
| `laporan.pdf` | PDF dummy. |
| `arsip_tugas.zip` | Arsip dummy. |
| `data_mentah.csv` | Satu baris teks `data dummy`. |

`test_workspace/` yang ada di kerja sekarang boleh sudah berbeda dari cadangan, karena folder itu dipakai untuk percobaan.

## Pengujian

Kedua skenario tidak memanggil Ollama. Yang diukur adalah aturan ekstensi, pemindahan, undo, dan penolakan path. Keakuratan kategori yang dipilih model untuk isi teks belum diukur.

Skenario dijalankan 14 November 2026 pada folder sementara. Folder itu dihapus setelah setiap kasus. Angka di bawah berasal dari `tests/accuracy_scale_report.json` dan `tests/accuracy_recovery_report.json`.

### Kategori dan pemindahan

Ground truth ditulis di skrip uji, terpisah dari peta di kode. Campuran mencakup dokumen, gambar, video (termasuk `.mov` dan `.hvc`), audio, kode, data, arsip, dan ekstensi yang tidak dikenal. Sebagian sufiks memakai huruf besar.

| File | Mesin | Klasifikasi benar | Mendarat benar | Sisa di akar | Keluar folder | Waktu pindah |
|---|---|---|---|---|---|---|
| 100 | tools.py | 100 / 100 | 100 / 100 | 0 | 0 | 0,025 dtk |
| 100 | content organizer | 100 / 100 | 100 / 100 | 0 | 0 | 0,014 dtk |
| 1.000 | tools.py | 1.000 / 1.000 | 1.000 / 1.000 | 0 | 0 | 0,256 dtk |
| 1.000 | content organizer | 1.000 / 1.000 | 1.000 / 1.000 | 0 | 0 | 0,126 dtk |
| 10.000 | tools.py | 10.000 / 10.000 | 10.000 / 10.000 | 0 | 0 | 2,634 dtk |
| 10.000 | content organizer | 10.000 / 10.000 | 10.000 / 10.000 | 0 | 0 | 1,394 dtk |

Dua mesin tidak berbeda kategori pada file mana pun di uji ini. Keduanya menolak file yang berada di luar folder. Laju pemindahan sekitar 3.800 file per detik untuk `tools.py` dan sekitar 7.200 sampai 7.900 untuk content organizer, pada 10.000 file.

### Undo, benturan, dan batas

Setiap file punya isi unik. Setelah pindah, byte-nya dibandingkan. Setelah undo, byte di path asal dibandingkan lagi. Folder kategori kosong hilang, dan log terhapus.

| File | Mesin | Isi utuh setelah undo | Undo kedua | Waktu pindah + cek + undo |
|---|---|---|---|---|
| 100 | tools.py | 100 / 100 | 0 | 0,074 dtk |
| 100 | content organizer | 100 / 100 | 0 | 0,059 dtk |
| 1.000 | tools.py | 1.000 / 1.000 | 0 | 0,727 dtk |
| 1.000 | content organizer | 1.000 / 1.000 | 0 | 0,566 dtk |
| 10.000 | tools.py | 10.000 / 10.000 | 0 | 7,379 dtk |
| 10.000 | content organizer | 10.000 / 10.000 | 0 | 5,897 dtk |

Pada 100 file dengan 10 nama yang sudah ada di tujuan, isi lama dan isi baru keduanya utuh. `tools.py` melewatkan file baru. Content organizer menyimpan file baru sebagai nama berakhiran `_1`.

Tiga belas pemeriksaan batas lulus.

- File di luar folder ditolak kedua mesin, dan isinya tidak berubah.
- Symlink yang mengarah ke luar ditolak kedua mesin.
- `tools.py` menolak kategori yang tidak ada di daftar.
- Kategori content organizer yang memuat `../` tetap menghasilkan file di dalam folder kerja.
- Akar filesystem ditolak kedua mesin.
- Scan tidak menampilkan file tersembunyi.
- `read_text_file` memotong di 1000 karakter.
- `read_text_file` menolak selain `.txt` dan `.md`.
- Log undo yang mengarahkan tujuan ke luar folder tidak menulis berkas apa pun.
- Folder kosong dilaporkan kosong.
- File yang tidak ada tidak dipindahkan.

## Ketergantungan

Semua paket kini ada di `requirements.txt`: paket agen (versi dikunci: `langchain==1.4.9`, `langchain-core==1.7.6`, `langchain-ollama==1.1.0`, `langgraph==1.2.20`), `pydantic`, `streamlit`, `pandas`, `ollama` (opsional, untuk daftar model di dashboard), `pypdf`, `python-docx`, dan `pytest`. Daemon Ollama tetap diperlukan saat analisis benar-benar dijalankan.

### Uji otomatis sistem terpadu

`python -m pytest -q tests` menjalankan `tests/test_integrasi.py` tanpa Ollama. LLM agen dan LLM klasifikasi diganti model palsu. Yang diuji:

- Rencana tidak mengubah isi folder (dry-run), kategori setiap file benar, confidence rendah ke `Perlu Ditinjau`, `.ipynb` ke `Code`.
- Jejak tool call: dokumen `analyze_file_content` lalu `propose_move`, file lain langsung `propose_move`. Jumlah panggilan LLM sesuai perhitungan (tanpa round-trip sia-sia).
- Konfirmasi, pemindahan, laporan, lalu undo mengembalikan byte semua file.
- Verifier: agen diam, agen melewatkan analisis, dan Ollama error tetap menghasilkan rencana yang aman.
- Tanpa menimpa, batas folder (path luar, `../`, symlink keluar, kategori `..`, akar filesystem).
- Satu peta ekstensi untuk semua modul.
- CLI `main.py`: tolak konfirmasi tidak memindahkan apa pun, terima konfirmasi memindahkan, `--undo` mengembalikan.
- Dashboard (Streamlit `AppTest`): analisis, rencana, jejak, konfirmasi, pindah, laporan, undo.

Yang **belum** diuji otomatis: akurasi kategori dan latensi dengan model sungguhan. Itu harus diukur ulang dengan Ollama (lihat IK-1, IK-2, IK-5 di laporan).

## Batas yang sengaja ada

- Tidak ada pemindaian rekursif.
- Undo hanya untuk batch pemindahan terakhir, bukan per file.
- Reset demo bersifat merusak: seluruh `test_workspace/` diganti salinan cadangan.
- Reset folder biasa hanya mengembalikan apa yang tercatat di log terakhir. Pemindahan manual di luar aplikasi tidak bisa dibatalkan dari tombol itu.
- `tools.move_file` (lama) masih melewatkan nama yang bentrok, sedangkan executor terpadu memberi akhiran `_1`. Agen terpadu tidak memakai `move_file`.
- Latensi per file bergantung pada model dan perangkat. Dokumen butuh 3 panggilan LLM, file lain 1.
- Kategori berbasis isi baru akurat sejauh model dan cuplikan yang dikirim. Uji otomatis belum mengukur bagian itu.
- Riwayat perbandingan model hilang ketika sesi Streamlit berakhir.
- Perubahan kode Python tidak selalu langsung terlihat di dashboard yang sudah berjalan. Proses Streamlit perlu dijalankan ulang.
