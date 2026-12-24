-- ============================================================
-- Saintek Overflow — Skema Database PostgreSQL untuk Supabase
-- Jalankan script ini di Supabase Dashboard -> SQL Editor
-- ============================================================

CREATE TABLE IF NOT EXISTS users (
    user_id SERIAL PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    nim TEXT UNIQUE,
    prodi TEXT NOT NULL DEFAULT 'Teknik Informatika',
    email TEXT NOT NULL UNIQUE,
    password TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('mahasiswa', 'dosen', 'admin')),
    account_status TEXT NOT NULL DEFAULT 'active'
        CHECK (account_status IN ('active', 'nonaktif', 'suspended', 'deleted')),
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

ALTER TABLE users DROP CONSTRAINT IF EXISTS users_role_check;
UPDATE users SET role = 'mahasiswa' WHERE role = 'tutor';
ALTER TABLE users ADD CONSTRAINT users_role_check
    CHECK (role IN ('mahasiswa', 'dosen', 'admin'));

CREATE TABLE IF NOT EXISTS categories (
    category_id SERIAL PRIMARY KEY,
    category_name TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS questions (
    question_id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(user_id),
    category_id INTEGER NOT NULL REFERENCES categories(category_id),
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    tags TEXT NOT NULL DEFAULT '',
    image_url TEXT,
    status TEXT NOT NULL DEFAULT 'Open'
        CHECK (status IN ('Open', 'Answered', 'Resolved')),
    is_hidden SMALLINT NOT NULL DEFAULT 0,
    edited_by_admin SMALLINT NOT NULL DEFAULT 0,
    views INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS answers (
    answer_id SERIAL PRIMARY KEY,
    question_id INTEGER NOT NULL REFERENCES questions(question_id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(user_id),
    answer_text TEXT NOT NULL,
    image_url TEXT,
    score INTEGER NOT NULL DEFAULT 0,
    is_accepted SMALLINT NOT NULL DEFAULT 0,
    confirmed_by INTEGER REFERENCES users(user_id) ON DELETE SET NULL,
    is_hidden SMALLINT NOT NULL DEFAULT 0,
    edited_by_admin SMALLINT NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

ALTER TABLE answers ADD COLUMN IF NOT EXISTS confirmed_by INTEGER REFERENCES users(user_id) ON DELETE SET NULL;

CREATE TABLE IF NOT EXISTS answer_comments (
    comment_id SERIAL PRIMARY KEY,
    answer_id INTEGER NOT NULL REFERENCES answers(answer_id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(user_id),
    comment_text TEXT NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS votes (
    vote_id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(user_id),
    answer_id INTEGER NOT NULL REFERENCES answers(answer_id) ON DELETE CASCADE,
    vote_type TEXT NOT NULL CHECK (vote_type IN ('upvote', 'downvote')),
    rating SMALLINT NOT NULL DEFAULT 5 CHECK (rating BETWEEN 1 AND 5),
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (user_id, answer_id)
);

CREATE TABLE IF NOT EXISTS moderations (
    moderation_id SERIAL PRIMARY KEY,
    admin_id INTEGER NOT NULL REFERENCES users(user_id),
    question_id INTEGER REFERENCES questions(question_id),
    answer_id INTEGER REFERENCES answers(answer_id),
    action TEXT NOT NULL CHECK (action IN ('delete', 'edit', 'approve', 'suspend_user')),
    reason TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS reports (
    report_id SERIAL PRIMARY KEY,
    reporter_id INTEGER NOT NULL REFERENCES users(user_id),
    question_id INTEGER REFERENCES questions(question_id),
    answer_id INTEGER REFERENCES answers(answer_id),
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'resolved')),
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    expires_at TIMESTAMP NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS notifications (
    notification_id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    message TEXT NOT NULL,
    question_id INTEGER REFERENCES questions(question_id) ON DELETE SET NULL,
    is_read SMALLINT NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Indexes untuk performa pencarian & filter
CREATE INDEX IF NOT EXISTS idx_questions_status ON questions(status) WHERE is_hidden = 0;
CREATE INDEX IF NOT EXISTS idx_questions_category ON questions(category_id) WHERE is_hidden = 0;
CREATE INDEX IF NOT EXISTS idx_answers_question ON answers(question_id) WHERE is_hidden = 0;
CREATE INDEX IF NOT EXISTS idx_reports_status ON reports(status);

-- ============================================================
-- Seed Data Awal (Opsional — init_db() di app.py juga otomatis
-- mengisi data ini jika tabel users masih kosong)
-- ============================================================
INSERT INTO users (username, full_name, nim, prodi, email, password, role, account_status)
VALUES
    ('ulil.ahmad', 'Ulil Amrizach Ahmad', '1251420130', 'Teknik Informatika', 'ulil@saintek.uinjkt.ac.id', '2a885efa21d73c72c7bc0eb80da8553a$9208b96536bcf4e4ed83f8729090e78a058296727dc42184a502a77bed655df2', 'mahasiswa', 'active'),
    ('zahra.ayudi', 'Zahratunnida Ayudi', '1251420032', 'Teknik Informatika', 'zahra@saintek.uinjkt.ac.id', '2a885efa21d73c72c7bc0eb80da8553a$9208b96536bcf4e4ed83f8729090e78a058296727dc42184a502a77bed655df2', 'mahasiswa', 'active'),
    ('nafisyatul.az', 'Nafisyatul Nur Azahra', '1251420001', 'Teknik Informatika', 'nafisyatul@saintek.uinjkt.ac.id', '2a885efa21d73c72c7bc0eb80da8553a$9208b96536bcf4e4ed83f8729090e78a058296727dc42184a502a77bed655df2', 'mahasiswa', 'active'),
    ('hanif.ihsan', 'Muhammad Hanif Ihsanullah', '1251420074', 'Teknik Informatika', 'hanif@saintek.uinjkt.ac.id', '2a885efa21d73c72c7bc0eb80da8553a$9208b96536bcf4e4ed83f8729090e78a058296727dc42184a502a77bed655df2', 'mahasiswa', 'active'),
    ('dewi.khairani', 'Dr. Dewi Khairani, M.Sc.', 'NIP19850101', 'Teknik Informatika', 'dewi.khairani@uinjkt.ac.id', '8007d0cf713c254b8c8f184fbedbad35$fd79e69bf3b297fccc1d58e83f80c79b4c0d0bcc4b3474636389a8ff1f692d5f', 'dosen', 'active'),
    ('admin.saintek', 'Administrator Saintek', 'ADM001', 'Fakultas Sains & Teknologi', 'admin@saintek.uinjkt.ac.id', '6938021d56ebb7e5a9e5f3c53119ed58$183e76c600f9e320cfa759ac97cccc34517ddaf1ac7cca0ec173ed4641aa688d', 'admin', 'active'),
    ('budi.nonaktif', 'Budi Santoso', '1251420199', 'Sistem Informasi', 'budi@saintek.uinjkt.ac.id', '2a885efa21d73c72c7bc0eb80da8553a$9208b96536bcf4e4ed83f8729090e78a058296727dc42184a502a77bed655df2', 'mahasiswa', 'suspended')
ON CONFLICT (username) DO NOTHING;

UPDATE users
SET role = 'mahasiswa',
    password = '2a885efa21d73c72c7bc0eb80da8553a$9208b96536bcf4e4ed83f8729090e78a058296727dc42184a502a77bed655df2'
WHERE username IN ('nafisyatul.az', 'hanif.ihsan');

UPDATE users
SET role = 'dosen',
    password = '8007d0cf713c254b8c8f184fbedbad35$fd79e69bf3b297fccc1d58e83f80c79b4c0d0bcc4b3474636389a8ff1f692d5f'
WHERE username = 'dewi.khairani';

INSERT INTO categories (category_name)
VALUES
    ('Rekayasa Perangkat Lunak'),
    ('Algoritma & Struktur Data'),
    ('Basis Data'),
    ('Kalkulus & Matematika Diskrit'),
    ('Jaringan Komputer'),
    ('Pemrograman Web'),
    ('Kecerdasan Buatan')
ON CONFLICT (category_name) DO NOTHING;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM questions) THEN
        INSERT INTO questions (user_id, category_id, title, description, tags, status, is_hidden, edited_by_admin, views, created_at)
        VALUES
            (1, 4, 'Bagaimana cara menyelesaikan rumus integral parsial untuk fungsi eksponensial dan trigonometri?', 'Saya masih bingung saat mengerjakan soal Kalkulus II: integral dari e^x * sin(x) dx. Ketika memakai rumus integral parsial dua kali, bentuknya kembali lagi ke soal awal. Bagaimana langkah aljabar untuk memindahkan suku tersebut agar mendapatkan hasil akhirnya?', 'kalkulus,integral parsial,matematika', 'Resolved', 0, 0, 48, NOW() - INTERVAL '72 hours'),
            (2, 1, 'Perbedaan mendasar antara Sequence Diagram dan Activity Diagram pada perancangan RPL', 'Dalam menyusun dokumen SKPL / Perancangan Sistem mata kuliah Rekayasa Perangkat Lunak, kapan kita sebaiknya memakai Sequence Diagram dan kapan Activity Diagram? Apakah keduanya menggambarkan alur yang sama atau fokusnya berbeda?', 'uml,rpl,sequence diagram,activity diagram', 'Answered', 0, 0, 35, NOW() - INTERVAL '48 hours'),
            (1, 3, 'Cara menentukan kardinalitas 1:N dan M:N pada Entity Relationship Diagram (ERD)', 'Pada kasus sistem forum tanya jawab seperti Saintek Overflow, relasi antara User dan Vote itu sebaiknya dibuat entitas tersendiri dengan dua relasi 1:N atau cukup relasi M:N langsung antara User dan Answer?', 'erd,database,normalisasi,sql', 'Answered', 0, 0, 29, NOW() - INTERVAL '30 hours'),
            (2, 2, 'Analisis kompleksitas waktu QuickSort pada kasus terburuk (Worst Case) dan cara menghindarinya', 'Dosen menjelaskan bahwa QuickSort rata-rata berjalan O(n log n), tetapi bisa turun menjadi O(n^2). Mengapa hal itu bisa terjadi pada array yang sudah terurut, dan strategi pemilihan pivot apa yang paling efektif?', 'algoritma,quicksort,kompleksitas', 'Open', 0, 0, 14, NOW() - INTERVAL '12 hours'),
            (1, 5, 'Perbedaan cara kerja TCP Three-Way Handshake dengan UDP pada komunikasi jaringan', 'Mengapa aplikasi video streaming lebih memilih UDP daripada TCP padahal TCP menjamin paket sampai secara berurutan? Mohon penjelasannya terkait header dan latensi.', 'jaringan,tcp,udp,protokol', 'Open', 0, 0, 11, NOW() - INTERVAL '5 hours'),
            (7, 6, 'Jual jasa joki tugas UTS dan skripsi murah meriah hubungi WA 0812xxx', 'Halo teman-teman yang sibuk dan tidak sempat mengerjakan tugas kuliah RPL atau pemrograman, kami menerima jasa joki cepat dan aman.', 'iklan,jasa', 'Open', 0, 0, 4, NOW() - INTERVAL '2 hours'),
            (1, 6, 'Bagaimana memilih struktur komponen pada aplikasi web berbasis Flask?', 'Saya merancang aplikasi Flask dan bingung membagi route, logika bisnis, serta akses database agar kode tidak terlalu bercampur.', 'flask,web,rpl,arsitektur', 'Answered', 0, 0, 8, NOW() - INTERVAL '1 hour'),
            (1, 1, 'Bagaimana menyusun use case dan activity diagram yang konsisten?', 'Use case yang saya buat berbeda urutan langkahnya dengan activity diagram. Bagaimana memastikan aktor, tujuan, dan alur alternatif tetap konsisten?', 'uml,rpl,use case,activity diagram', 'Answered', 0, 0, 7, NOW() - INTERVAL '1 hour'),
            (1, 3, 'Kapan indeks database perlu ditambahkan pada tabel dengan data besar?', 'Saya memiliki tabel dengan banyak data dan query lambat pada kolom WHERE dan JOIN. Kapan indeks layak ditambahkan dan apa dampaknya pada penulisan data?', 'database,indeks,query,normalisasi', 'Answered', 0, 0, 9, NOW() - INTERVAL '1 hour'),
            (1, 2, 'Strategi optimasi mana yang efektif untuk array hampir terurut pada QuickSort?', 'QuickSort pada array hampir terurut kadang menghasilkan partisi timpang. Strategi pemilihan pivot dan optimasi apa yang dapat digunakan?', 'algoritma,quicksort,pivot', 'Answered', 0, 0, 6, NOW() - INTERVAL '1 hour'),
            (1, 5, 'Kapan TCP lebih tepat digunakan dibanding UDP?', 'Saya membandingkan TCP dan UDP untuk aplikasi transfer file dan streaming. Dalam kondisi apa TCP menjadi pilihan yang lebih tepat?', 'jaringan,tcp,udp', 'Answered', 0, 0, 5, NOW() - INTERVAL '1 hour'),
            (1, 6, 'Apa perbedaan PUT dan PATCH pada REST API?', 'Saat membuat endpoint untuk memperbarui profil pengguna, kapan sebaiknya memakai PUT dan kapan memakai PATCH?', 'rest api,http,web', 'Answered', 0, 0, 8, NOW() - INTERVAL '1 hour'),
            (2, 3, 'Bagaimana menentukan bentuk normal yang tepat untuk sebuah tabel?', 'Saya menemui tabel dengan ketergantungan antar kolom yang berulang. Bagaimana cara menentukan apakah tabel sudah memenuhi 1NF, 2NF, atau 3NF?', 'database,normalisasi,1nf,3nf', 'Answered', 0, 0, 7, NOW() - INTERVAL '1 hour'),
            (1, 1, 'Kapan sequence diagram diperlukan dalam perancangan sistem?', 'Saya sedang menyusun rancangan sistem dan belum yakin kapan sequence diagram memberi informasi yang tidak cukup dijelaskan use case atau activity diagram.', 'uml,sequence diagram,rpl', 'Answered', 0, 0, 6, NOW() - INTERVAL '1 hour'),
            (2, 2, 'Apa perbedaan hashing dan encryption pada penyimpanan password?', 'Dalam menyimpan password akun, kapan hashing digunakan dan apa bedanya dari encryption? Apakah password perlu didekripsi kembali?', 'algoritma,keamanan,password,hashing', 'Answered', 0, 0, 10, NOW() - INTERVAL '1 hour');

        INSERT INTO answers (question_id, user_id, answer_text, score, is_accepted, is_hidden, edited_by_admin, created_at)
        VALUES
            (1, 3, E'Kunci dari integral berulang seperti ∫ e^x sin(x) dx adalah teknik pemisalan I = ∫ e^x sin(x) dx.\n\nLangkahnya:\n1. Lakukan integral parsial pertama (u = sin(x), dv = e^x dx) -> I = e^x sin(x) - ∫ e^x cos(x) dx.\n2. Lakukan integral parsial kedua pada suku integral terakhir (u = cos(x), dv = e^x dx) -> I = e^x sin(x) - [e^x cos(x) + ∫ e^x sin(x) dx].\n3. Karena bentuk ∫ e^x sin(x) dx muncul lagi sebagai -I, pindahkan ke ruas kiri:\n   2I = e^x (sin(x) - cos(x))\n   I = 1/2 e^x (sin(x) - cos(x)) + C.', 5, 1, 0, 0, NOW() - INTERVAL '70 hours'),
            (1, 4, 'Sebagai tambahan tips: kamu juga bisa memakai aturan LIATE (Logaritma, Invers trigonometri, Aljabar, Trigonometri, Eksponensial) atau metode tabel (DI method) agar tanda plus-minus pada integral parsial berulang tidak tertukar.', 2, 0, 0, 0, NOW() - INTERVAL '68 hours'),
            (2, 5, E'Keduanya saling melengkapi namun punya sudut pandang berbeda:\n- Activity Diagram memodelkan alur kerja (workflow) atau proses bisnis dari langkah ke langkah beserta percabangan keputusan (decision) dan aktivitas paralel.\n- Sequence Diagram memodelkan interaksi antar objek/komponen sistem (Boundary, Control, Entity) secara kronologis berdasarkan urutan waktu pengiriman pesan (message passing).', 4, 0, 0, 0, NOW() - INTERVAL '45 hours'),
            (3, 4, 'Sangat disarankan menjadikan VOTE sebagai entitas terpisah dengan relasi 1:N dari USER dan 1:N dari ANSWER. Alasannya karena kita perlu menyimpan atribut tambahan pada relasi tersebut seperti vote_type (upvote/downvote) dan created_at, serta menjaga integritas 1 user hanya memberi 1 vote per jawaban.', 3, 0, 0, 0, NOW() - INTERVAL '25 hours'),
            (7, 3, 'Arsitektur Flask dapat dipisahkan menjadi route/controller untuk HTTP, service untuk aturan bisnis, dan repository/database untuk akses data. Pemisahan ini membuat fitur lebih mudah diuji, dipelihara, dan dikembangkan.', 0, 0, 0, 0, NOW() - INTERVAL '1 hour'),
            (8, 3, 'Use case dan activity diagram sebaiknya disusun dari proses yang sama. Pastikan aktor dan tujuan use case dipakai sebagai konteks, sedangkan langkah, percabangan, dan alur alternatif activity diagram menjelaskan urutan aktivitas secara lebih rinci.', 0, 0, 0, 0, NOW() - INTERVAL '1 hour'),
            (9, 3, 'Indeks perlu dipertimbangkan pada kolom yang sering digunakan WHERE, JOIN, atau ORDER BY dan memiliki tingkat selektivitas yang membantu. Sebelum menambah indeks, periksa query plan, ukuran tabel, dan dampaknya terhadap biaya penulisan.', 0, 0, 0, 0, NOW() - INTERVAL '1 hour'),
            (10, 3, 'Untuk array hampir terurut, median-of-three atau random pivot dapat mengurangi risiko partisi sangat timpang. Pada partisi kecil, insertion sort juga dapat digunakan sebagai optimasi tambahan, tetapi algoritma hibrida dan analisis kasus tetap perlu dipertimbangkan.', 0, 0, 0, 0, NOW() - INTERVAL '1 hour'),
            (11, 3, 'TCP lebih tepat ketika integritas, urutan, dan penerimaan lengkap data prioritas, seperti transfer file. UDP lebih tepat ketika latensi atau respons waktu nyata lebih penting daripada kehilangan sebagian kecil paket, seperti beberapa aplikasi streaming atau game.', 0, 0, 0, 0, NOW() - INTERVAL '1 hour'),
            (12, 3, 'PUT digunakan untuk mengganti representasi resource secara utuh, sedangkan PATCH digunakan untuk mengubah sebagian field. Untuk memperbarui profil, PATCH sering lebih fleksibel jika klien hanya mengirim field yang berubah, sementara PUT memerlukan representasi lengkap sesuai kontrak API.', 0, 0, 0, 0, NOW() - INTERVAL '1 hour'),
            (13, 3, 'Periksa ketergantungan fungsional dan atribut berulang. 1NF menuntut nilai atomik, 2NF menghapus ketergantungan parsial pada kunci komposit, dan 3NF menghapus ketergantungan transitif. Normalisasi harus tetap mempertimbangkan kebutuhan query dan performa.', 0, 0, 0, 0, NOW() - INTERVAL '1 hour'),
            (14, 3, 'Sequence diagram bermanfaat ketika urutan pengiriman pesan antar objek atau komponen perlu dijelaskan secara kronologis, terutama untuk skenario yang melibatkan beberapa boundary, controller, service, atau entitas.', 0, 0, 0, 0, NOW() - INTERVAL '1 hour'),
            (15, 3, 'Hashing password bersifat satu arah dan setiap verifikasi dilakukan dengan membandingkan hasil hash setelah diberi salt. Encryption bersifat reversible dan memerlukan pengelolaan kunci; untuk password autentikasi sebaiknya memakai hashing kuat, bukan encryption.', 0, 0, 0, 0, NOW() - INTERVAL '1 hour');

        INSERT INTO votes (user_id, answer_id, vote_type)
        VALUES
            (1, 1, 'upvote'), (2, 1, 'upvote'), (4, 1, 'upvote'), (5, 1, 'upvote'), (6, 1, 'upvote'),
            (1, 2, 'upvote'), (3, 2, 'upvote'),
            (1, 3, 'upvote'), (2, 3, 'upvote'), (3, 3, 'upvote'), (4, 3, 'upvote'),
            (1, 4, 'upvote'), (2, 4, 'upvote'), (3, 4, 'upvote')
        ON CONFLICT (user_id, answer_id) DO NOTHING;

        INSERT INTO reports (reporter_id, question_id, answer_id, reason, status)
        VALUES (2, 6, NULL, 'Spam / Promosi Joki Tugas Akademik', 'pending');
    END IF;
END $$;
