# Saintek Overflow

Platform web **peer tutoring dan tanya jawab akademik** bagi mahasiswa Program Studi Teknik Informatika, Fakultas Sains dan Teknologi, UIN Syarif Hidayatullah Jakarta. Proyek ini dikembangkan untuk memenuhi tugas mata kuliah **Rekayasa Perangkat Lunak** (Kelas 3A — Kelompok 10).

- **Mata Kuliah:** Rekayasa Perangkat Lunak
- **Dosen Pengampu:** Dr. Dewi Khairani, M.Sc.
- **Program Studi:** Teknik Informatika, UIN Syarif Hidayatullah Jakarta (2026)

## Akses Aplikasi (Cloud Production)

Aplikasi sudah berjalan di cloud dan dapat langsung digunakan tanpa instalasi lokal:

- **URL Aplikasi:** https://saintek-overflow-web.vercel.app
- **Cek Status Backend & Database:** https://saintek-overflow-web.vercel.app/api/health
- **Repository:** https://github.com/ulilzach38-code/saintek-overflow-web

## Anggota Kelompok 10

| No | Nama | NIM | 
| :-: | :--- | :--- | 
| 1 | Ulil Amrizach Ahmad | 1251420130 |
| 2 | Zahratunnida Ayudi | 1251420032 |
| 3 | Nafisyatul Nur Azahra | 1251420001 |
| 4 | Muhammad Hanif Ihsanullah | 1251420074 |

## Deskripsi Singkat

Saintek Overflow mengelola diskusi dan tanya jawab materi perkuliahan dalam satu sistem terstruktur agar pembahasan akademik mudah ditemukan kembali dan tidak tertumpuk di grup percakapan. Pengguna terdiri dari tiga peran (*stakeholder*):

- **Mahasiswa:** Mencari, mengajukan, dan menjawab pertanyaan serta memberikan *vote* pada jawaban.
- **Peer Tutor:** Membantu mahasiswa memahami materi dengan memberikan jawaban dan penjelasan pada pertanyaan relevan.
- **Administrator:** Mengelola akun pengguna dan memoderasi pertanyaan/jawaban yang melanggar ketentuan platform.

## Cakupan Fitur Sesuai Dokumen RPL (`saintek-overflow-fr02`)

- **FR-01 / UC-01 (Login & Sesi):** Autentikasi username/email dan password, pemblokiran akun `suspended`/`nonaktif`/`deleted`, *redirect* berdasarkan role, serta registrasi akun baru.
- **FR-02 / UC-02 (Ajukan Pertanyaan):** Formulir judul, deskripsi, kategori mata kuliah, tag topik, dan lampiran gambar opsional dengan validasi kolom wajib.
- **FR-03 / UC-03 (Menjawab Pertanyaan):** Pengiriman jawaban beserta lampiran gambar opsional pada detail pertanyaan, transisi status otomatis `Open` -> `Answered`, dan penandaan jawaban terbaik (`Resolved`).
- **FR-04 / UC-04 (Full-Text Search):** `SearchController` & `PencarianService` memindai judul, deskripsi, tag, dan jawaban lalu mengurutkan berdasarkan skor relevansi tertinggi serta menyorot kata kunci.
- **FR-05 / UC-05 (Question Status Filter):** Penyaringan *real-time* `All`, `Open`, `Answered`, dan `Resolved` ditambah filter kategori.
- **FR-06 / UC-06 (Upvote / Downvote Jawaban):** Pemberian *vote*, pembatalan *vote* saat ikon yang sama ditekan ulang, dan pembaruan skor langsung di database.
- **FR-07 & FR-08 (Validasi & Penanganan Error):** Penolakan input kosong/tidak valid, penolakan pencarian kosong atau `< 3` karakter, serta pesan informatif saat hasil/status kosong.
- **FR-09 / UC-07 (Kelola Akun Pengguna - Admin):** Daftar pengguna, pencarian & filter role/status, tambah pengguna manual (cek duplikasi email/NIM), ubah data & status (`active`/`nonaktif`/`suspended`), dan *soft delete* dengan pemutusan sesi aktif.
- **FR-10 / UC-08 (Moderasi Konten - Admin):** Antrian konten dilaporkan, log konten publik, riwayat moderasi, hapus konten dengan alasan pelanggaran, setujui laporan, edit konten `(Edited by Admin)` dengan notifikasi ke penulis, dan sanksi penulis.

## Akun Demo

> **Catatan Keamanan:** Kredensial di bawah disediakan sementara untuk keperluan demo dan evaluasi tugas RPL. Karena aplikasi dapat diakses publik, segera ganti password (terutama akun **Admin**) atau hapus tabel ini setelah penilaian selesai.

| Role | Username | Email | Password |
| :--- | :--- | :--- | :--- |
| **Mahasiswa** | `ulil.ahmad` | `ulil@saintek.uinjkt.ac.id` | `mahasiswa123` |
| **Mahasiswa** | `zahra.ayudi` | `zahra@saintek.uinjkt.ac.id` | `mahasiswa123` |
| **Peer Tutor** | `nafisyatul.az` | `nafisyatul@saintek.uinjkt.ac.id` | `tutor123` |
| **Peer Tutor** | `hanif.ihsan` | `hanif@saintek.uinjkt.ac.id` | `tutor123` |
| **Peer Tutor** | `dewi.khairani` | `dewi.khairani@uinjkt.ac.id` | `tutor123` |
| **Admin** | `admin.saintek` | `admin@saintek.uinjkt.ac.id` | `admin123` |

## Teknologi & Struktur Aplikasi

- **Hosting:** Vercel
- **Backend:** Python (`app.py`, `controllers.py`, `services.py`, `database.py`) dengan pemisahan layer mengikuti Sequence Diagram (`AuthController`, `SearchController`, `QuestionController`, `AdminController`, serta `PencarianService` dan *service* terkait).
- **Frontend:** Antarmuka web statis pada direktori `static/` (HTML, CSS, JavaScript).
- **Database Cloud:** Supabase (PostgreSQL) menggunakan driver `psycopg[binary]>=3.2.0` (`requirements.txt`).
- **Skema Database:** 6 entitas utama ERD (`users`, `categories`, `questions`, `answers`, `votes`, `moderations`) ditambah tabel pendukung (`reports`, `sessions`, `notifications`).

## Konfigurasi Database Cloud (Supabase)

Bagian ini hanya diperlukan jika ingin men-deploy ulang proyek ke instance Vercel & Supabase baru:

1. Buat project baru di [Supabase](https://supabase.com).
2. *(Opsional)* Buka **SQL Editor** di dashboard Supabase, lalu jalankan isi file `schema_supabase.sql` untuk membuat tabel, *index*, dan *seed data* awal (jika dilewati, inisialisasi aplikasi juga otomatis membuat tabel dan *seed data* saat tabel `users` masih kosong).
3. Buka **Connect -> Session/Transaction Pooler (URI)** di Supabase, lalu salin *connection string* PostgreSQL-nya dan simpan sebagai *environment variable* `DATABASE_URL` di **Vercel → Settings → Environment Variables**:
   ```env
   DATABASE_URL=postgresql://postgres.PROJECT_REF:PASSWORD@aws-0-ap-southeast-1.pooler.supabase.com:6543/postgres?sslmode=require
