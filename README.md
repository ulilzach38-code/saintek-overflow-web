# Saintek Overflow

Platform web **peer tutoring dan tanya jawab akademik** Program Studi Teknik Informatika, UIN Syarif Hidayatullah Jakarta (Tugas Mata Kuliah Rekayasa Perangkat Lunak — Kelompok 10).

## Cara Menjalankan Aplikasi

### Opsi A — Mode Database Cloud: Supabase (PostgreSQL)
1. Buat project baru di [Supabase](https://supabase.com).
2. *(Opsional)* Buka **SQL Editor** di dashboard Supabase, lalu jalankan isi file `schema_supabase.sql` (jika tidak dijalankan manual, `app.py` juga otomatis membuat tabel & *seed data* saat pertama kali dijalankan).
3. Buka **Connect &rarr; Session/Transaction Pooler (URI)** di Supabase dan salin connection string PostgreSQL-nya.
4. Salin `.env.example` menjadi `.env`, lalu isi `DATABASE_URL`:
   ```env
   DATABASE_URL=postgresql://postgres.PROJECT_REF:PASSWORD@aws-0-ap-southeast-1.pooler.supabase.com:6543/postgres?sslmode=require
   PORT=8000
   ```
5. Pasang driver PostgreSQL dan jalankan server:
   ```bash
   cd "C:\saintek-overflow"
   pip install -r requirements.txt
   python app.py
   ```

### Opsi B — Mode Database Lokal (SQLite)
Jika tidak mengatur `DATABASE_URL` (tanpa `.env`), aplikasi otomatis memakai database SQLite lokal (`saintek_overflow.db`) tanpa dependensi eksternal:

```bash
cd "C:\saintek-overflow"
python app.py
```

Buka browser dan kunjungi: **http://127.0.0.1:8000** (cek status koneksi DB di `GET /api/health`).

## Akun Demo

| Role | Username | Email | Password |
| --- | --- | --- | --- |
| **Mahasiswa** | `ulil.ahmad` | `ulil@saintek.uinjkt.ac.id` | `mahasiswa123` |
| **Mahasiswa** | `zahra.ayudi` | `zahra@saintek.uinjkt.ac.id` | `mahasiswa123` |
| **Mahasiswa** | `nafisyatul.az` | `nafisyatul@saintek.uinjkt.ac.id` | `mahasiswa123` |
| **Mahasiswa** | `hanif.ihsan` | `hanif@saintek.uinjkt.ac.id` | `mahasiswa123` |
| **Dosen** | `dewi.khairani` | `dewi.khairani@uinjkt.ac.id` | `dosen123` |
| **Admin** | `admin.saintek` | `admin@saintek.uinjkt.ac.id` | `admin123` |

## Cakupan Fitur Sesuai Dokumen RPL (`saintek-overflow-fr02`)

- **FR-01 / UC-01 (Login & Sesi):** Autentikasi username/email dan password, pemblokiran akun `suspended`/`nonaktif`/`deleted`, redirect berdasarkan role, serta registrasi akun baru.
- **Profil Pengguna:** Menu akun menampilkan peran dan menyediakan riwayat pertanyaan, jawaban, serta rating. Pemilik dapat menghapus kontennya dari forum, membatalkan rating, dan membuka pertanyaan dari riwayat jawaban.
- **FR-02 / UC-02 (Ajukan Pertanyaan):** Formulir judul, deskripsi, tag topik, dan lampiran gambar opsional dengan validasi kolom wajib.
- **FR-03 / UC-03 (Menjawab Pertanyaan):** Pengiriman jawaban beserta lampiran gambar opsional pada detail pertanyaan, transisi status otomatis `Open` -> `Answered`, dan penandaan jawaban terbaik (`Resolved`).
- **FR-04 / UC-04 (Full-Text Search):** `SearchController` & `PencarianService` memindai judul, deskripsi, tag, dan jawaban lalu mengurutkan berdasarkan skor relevansi tertinggi serta menyorot kata kunci.
- **FR-05 / UC-05 (Question Status Filter):** Penyaringan real-time `All`, `Open`, `Answered`, dan `Resolved`.
- **FR-06 / UC-06 (Upvote / Downvote Jawaban):** Pemberian vote, pembatalan vote saat ikon yang sama ditekan ulang, dan pembaruan skor langsung di database.
- **FR-07 & FR-08 (Validasi & Penanganan Error):** Penolakan input kosong/tidak valid, penolakan pencarian kosong atau `< 3` karakter, serta pesan informatif saat hasil/status kosong.
- **FR-09 / UC-07 (Kelola Akun Pengguna - Admin):** Daftar pengguna, pencarian & filter role/status, tambah pengguna manual (cek duplikasi email/NIM), ubah data & status (`active`/`nonaktif`/`suspended`), dan soft delete dengan pemutusan sesi aktif.
- **FR-10 / UC-08 (Moderasi Konten - Admin):** Antrian konten dilaporkan, log konten publik, riwayat moderasi, hapus konten dengan alasan pelanggaran, setujui laporan, edit konten `(Edited by Admin)` dengan notifikasi ke penulis, dan sanksi penulis.

## Menjalankan Pengujian Otomatis

```bash
python tests/test_app.py
```
