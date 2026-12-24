/**
 * Saintek Overflow Frontend Application
 * Implements HalamanPencarian, HalamanDetail, Auth, Ask Question, Voting, and Admin Dashboard.
 */

const state = {
  user: null,
  stats: null,
  keyword: "",
  tag: "",
  questions: [],
  activeQuestion: null,
  detailReturnView: "forum",
  view: "forum", // 'forum' | 'detail' | 'admin' | 'profile'
  adminTab: "users", // 'users' | 'moderation'
  modSubtab: "reports", // 'reports' | 'public' | 'logs'
  adminModData: null,
  notifications: [],
};

// --- Helpers ---
function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function highlightText(text, keyword) {
  const safe = escapeHtml(text);
  const kw = (keyword || "").trim();
  if (kw.length < 3) return safe;
  const tokens = [...new Set(kw.split(/\s+/).filter((t) => t.length >= 2))];
  if (!tokens.length) return safe;
  const escapedTokens = tokens.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const regex = new RegExp(`(${escapedTokens.join("|")})`, "gi");
  return safe.replace(regex, '<mark class="hl">$1</mark>');
}

function formatDate(dateStr) {
  if (!dateStr) return "";
  return dateStr.slice(0, 16).replace("T", " ");
}

function roleLabel(role) {
  if (role === "dosen") return "Dosen";
  if (role === "admin") return "Admin";
  return "Mahasiswa";
}

function renderTutorAchievementBadge(visible) {
  return visible ? '<span class="tutor-achievement-badge" title="Pencapaian: aktif membantu mahasiswa">✦ Tutor</span>' : "";
}

function showToast(message, type = "info") {
  const container = document.getElementById("toast-container");
  const el = document.createElement("div");
  el.className = `toast toast-${type}`;
  el.textContent = message;
  container.appendChild(el);
  setTimeout(() => {
    el.remove();
  }, 3600);
}

async function apiFetch(url, options = {}) {
  const cfg = {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    credentials: "same-origin",
    ...options,
  };
  const res = await fetch(url, cfg);
  let data = {};
  try {
    data = await res.json();
  } catch {
    data = {};
  }
  if (!res.ok) {
    const err = new Error(data.error || "Terjadi kesalahan pada permintaan.");
    err.status = res.status;
    throw err;
  }
  return data;
}

// --- Modal Management ---
function openModal(title, bodyHtml) {
  document.getElementById("modal-title").textContent = title;
  document.getElementById("modal-body").innerHTML = bodyHtml;
  document.getElementById("modal-backdrop").classList.remove("hidden");
}

function closeModal() {
  document.getElementById("modal-backdrop").classList.add("hidden");
  document.getElementById("modal-body").innerHTML = "";
}

function openImageLightbox(src, title = "Lampiran Gambar") {
  openModal(
    title,
    `<img src="${escapeHtml(src)}" alt="${escapeHtml(title)}" class="lightbox-img" />`
  );
}

function renderImageUploaderHtml(prefix) {
  return `
    <div class="form-group">
      <label for="${prefix}-img-input">Lampiran Gambar (Opsional)</label>
      <div class="image-upload-box">
        <div class="image-upload-row">
          <input type="file" id="${prefix}-img-input" accept="image/png,image/jpeg,image/webp,image/gif" style="font-size:0.82rem; max-width:100%;" />
          <span class="image-upload-hint">PNG, JPG, WEBP, GIF &bull; Maks. 2 MB (bisa Ctrl+V)</span>
        </div>
        <div id="${prefix}-img-preview-wrap" class="image-preview-wrap hidden">
          <img id="${prefix}-img-preview" src="" alt="Pratinjau lampiran" />
          <button type="button" id="${prefix}-img-remove" class="image-remove-btn" title="Hapus gambar">&times;</button>
        </div>
      </div>
    </div>
  `;
}

function readAndCompressImage(file) {
  return new Promise((resolve, reject) => {
    const allowed = ["image/png", "image/jpeg", "image/webp", "image/gif"];
    if (!allowed.includes(file.type)) {
      reject(new Error("Format gambar harus PNG, JPG, WEBP, atau GIF."));
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      reject(new Error("Ukuran file terlalu besar (maksimal 5 MB sebelum kompresi)."));
      return;
    }
    const reader = new FileReader();
    reader.onerror = () => reject(new Error("Gagal membaca file gambar."));
    reader.onload = () => {
      const dataUrl = reader.result;
      if (file.type === "image/gif" || dataUrl.length <= 1_800_000) {
        if (dataUrl.length > 2_700_000) {
          reject(new Error("Ukuran gambar GIF maksimal 2 MB."));
          return;
        }
        resolve(dataUrl);
        return;
      }
      const img = new Image();
      img.onerror = () => reject(new Error("File gambar tidak valid."));
      img.onload = () => {
        const maxWidth = 1400;
        let { width, height } = img;
        if (width > maxWidth) {
          height = Math.round((height * maxWidth) / width);
          width = maxWidth;
        }
        const canvas = document.createElement("canvas");
        canvas.width = width;
        canvas.height = height;
        const ctx = canvas.getContext("2d");
        ctx.drawImage(img, 0, 0, width, height);
        const compressed = canvas.toDataURL("image/jpeg", 0.84);
        if (compressed.length > 2_700_000) {
          reject(new Error("Ukuran gambar setelah kompresi masih melebihi 2 MB."));
          return;
        }
        resolve(compressed);
      };
      img.src = dataUrl;
    };
    reader.readAsDataURL(file);
  });
}

function setupImagePicker(prefix, pasteTargetId = null) {
  let currentDataUrl = null;
  const input = document.getElementById(`${prefix}-img-input`);
  const wrap = document.getElementById(`${prefix}-img-preview-wrap`);
  const preview = document.getElementById(`${prefix}-img-preview`);
  const removeBtn = document.getElementById(`${prefix}-img-remove`);

  const setImage = (url) => {
    currentDataUrl = url;
    if (url) {
      preview.src = url;
      wrap.classList.remove("hidden");
    } else {
      preview.src = "";
      wrap.classList.add("hidden");
      input.value = "";
    }
  };

  const handleFile = async (file) => {
    if (!file) return;
    try {
      const dataUrl = await readAndCompressImage(file);
      setImage(dataUrl);
    } catch (err) {
      showToast(err.message, "error");
      input.value = "";
    }
  };

  input.addEventListener("change", () => {
    if (input.files && input.files[0]) handleFile(input.files[0]);
  });

  removeBtn.addEventListener("click", () => setImage(null));

  if (pasteTargetId) {
    const target = document.getElementById(pasteTargetId);
    if (target) {
      target.addEventListener("paste", (e) => {
        const items = e.clipboardData?.items || [];
        for (const item of items) {
          if (item.type.startsWith("image/")) {
            const file = item.getAsFile();
            if (file) {
              e.preventDefault();
              handleFile(file);
              showToast("Gambar dari clipboard berhasil dilampirkan.", "info");
            }
            break;
          }
        }
      });
    }
  }

  return {
    getValue: () => currentDataUrl,
    reset: () => setImage(null),
  };
}

const FST_PRODI_LIST = [
  "Teknik Informatika",
  "Sistem Informasi",
  "Teknik Pertambangan",
  "Agribisnis",
  "Matematika",
  "Fisika",
  "Kimia",
  "Biologi",
];

function applyStats(stats) {
  if (!stats) return;
  state.stats = stats;

  // Statistik bersifat pelengkap: jangan hentikan pemuatan feed jika
  // salah satu elemen statistik tidak tersedia di halaman.
  const counters = {
    "count-all": stats.total_questions,
    "count-open": stats.open_count,
    "count-answered": stats.answered_count,
    "count-resolved": stats.resolved_count,
  };

  Object.entries(counters).forEach(([id, value]) => {
    const element = document.getElementById(id);
    if (element) element.textContent = String(value ?? 0);
  });
}

function renderNotificationsList(items) {
  state.notifications = items || [];
  const unread = state.notifications.filter((n) => !n.is_read).length;
  const badge = document.getElementById("notif-badge");
  badge.textContent = String(unread);
  badge.classList.toggle("hidden", unread === 0);

  const list = document.getElementById("notif-list");
  if (!state.notifications.length) {
    list.innerHTML = `<div class="notif-item muted-xs">Belum ada notifikasi.</div>`;
  } else {
    list.innerHTML = state.notifications
      .map(
        (n) => `
        <div class="notif-item ${n.is_read ? "" : "unread"} ${n.question_id ? "notif-clickable" : ""}" ${n.question_id ? `role="button" tabindex="0" data-question-id="${Number(n.question_id)}" aria-label="Buka pertanyaan terkait notifikasi"` : ""}>
          <div>${escapeHtml(n.message)}</div>
          <div class="muted-xs">${formatDate(n.created_at)}</div>
        </div>`
      )
      .join("");
  }
}

// --- Initialization ---
async function init() {
  initTheme();
  bindGlobalEvents();

  try {
    const boot = await apiFetch("/api/bootstrap");
    state.user = boot.user || null;
    renderAuthArea();
    if (state.user) {
      renderNotificationsList(boot.notifications || []);
      startNotificationPolling();
    }

    // Kegagalan memperbarui statistik tidak boleh menggagalkan feed.
    try {
      applyStats(boot.stats);
    } catch (error) {
      console.warn("Statistik gagal ditampilkan:", error);
    }

    state.questions = boot.questions?.items || [];
    renderQuestionList(boot.questions?.empty_message);
  } catch (error) {
    console.warn("Bootstrap gagal, menggunakan pemuatan terpisah:", error);
    try {
      await loadCurrentUser();
    } catch (userError) {
      console.warn("Data pengguna gagal dimuat:", userError);
    }
    try {
      await loadStats();
    } catch (statsError) {
      console.warn("Statistik gagal dimuat:", statsError);
    }
    await loadQuestions(false);
  }
}

function initTheme() {
  const saved = localStorage.getItem("saintek_theme");
  if (saved === "dark") {
    document.body.classList.add("dark");
    document.getElementById("theme-icon").textContent = "☀️";
  }
}

function bindGlobalEvents() {
  document.getElementById("theme-toggle").addEventListener("click", () => {
    const isDark = document.body.classList.toggle("dark");
    localStorage.setItem("saintek_theme", isDark ? "dark" : "light");
    document.getElementById("theme-icon").textContent = isDark ? "☀️" : "🌙";
  });

  document.getElementById("brand-home").addEventListener("click", (e) => {
    e.preventDefault();
    resetToForum();
  });

  document.addEventListener("click", (e) => {
    const userMenu = document.getElementById("user-menu");
    if (!userMenu) return;
    const toggle = e.target.closest("#user-menu-toggle");
    if (toggle) {
      const menu = document.getElementById("user-menu-dropdown");
      const isExpanded = toggle.getAttribute("aria-expanded") === "true";
      toggle.setAttribute("aria-expanded", String(!isExpanded));
      menu.classList.toggle("hidden", isExpanded);
      return;
    }
    if (!userMenu.contains(e.target)) {
      const menu = document.getElementById("user-menu-dropdown");
      const toggleButton = document.getElementById("user-menu-toggle");
      menu.classList.add("hidden");
      toggleButton.setAttribute("aria-expanded", "false");
    }
  });

  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    const menu = document.getElementById("user-menu-dropdown");
    const toggle = document.getElementById("user-menu-toggle");
    if (menu && toggle) {
      menu.classList.add("hidden");
      toggle.setAttribute("aria-expanded", "false");
    }
  });

  document.getElementById("modal-close").addEventListener("click", closeModal);
  document.getElementById("modal-backdrop").addEventListener("click", (e) => {
    if (e.target.id === "modal-backdrop") closeModal();
  });

  document.getElementById("guide-btn").addEventListener("click", () => {
    openModal("Panduan Tanya Jawab", `
      <ul class="guide-list guide-modal-list">
        <li>Gunakan fitur <strong>pencarian</strong> (min. 3 karakter) sebelum membuat pertanyaan baru.</li>
        <li>Tulis judul yang spesifik, detail kendala, dan tag topik terkait.</li>
        <li>Berikan <strong>Rating Bintang</strong> pada jawaban yang akurat dan membantu.</li>
        <li>Tandai <strong>Resolved</strong> jika pertanyaan sudah terselesaikan.</li>
      </ul>
    `);
  });

  // Search Form (FR-04, FR-08)
  const searchInput = document.getElementById("search-input");
  const clearBtn = document.getElementById("clear-search-btn");

  searchInput.addEventListener("input", () => {
    clearBtn.classList.toggle("hidden", !searchInput.value);
  });

  clearBtn.addEventListener("click", () => {
    searchInput.value = "";
    clearBtn.classList.add("hidden");
    state.keyword = "";
    state.tag = "";
    hideSearchFeedback();
    switchView("forum");
    loadQuestions(false);
  });

  document.addEventListener("click", (e) => {
    const tagButton = e.target instanceof Element ? e.target.closest(".tag-filter-btn") : null;
    if (!tagButton) return;
    e.preventDefault();
    e.stopPropagation();
    filterQuestionsByTag(tagButton.dataset.tag || "");
  }, true);

  document.getElementById("search-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const val = searchInput.value.trim();
    if (!val || val.length < 3) {
      showSearchFeedback("Masukkan minimal 3 karakter untuk mencari.", "warning");
      return;
    }
    state.keyword = val;
    state.tag = "";
    switchView("forum");
    await loadQuestions(true);
  });

  // Ask question button
  document.getElementById("ask-btn").addEventListener("click", () => {
    if (!state.user) {
      showToast("Silakan login terlebih dahulu untuk mengajukan pertanyaan.", "error");
      openAuthModal("login");
      return;
    }
    openAskModal();
  });

  // Auth / Admin Nav
  document.getElementById("open-login-btn").addEventListener("click", () => openAuthModal("login"));
  document.getElementById("admin-nav-btn").addEventListener("click", () => openAdminDashboard());
  document.getElementById("back-to-forum-btn").addEventListener("click", () => resetToForum());
  document.getElementById("profile-back-btn").addEventListener("click", () => resetToForum());

  // Notifications
  document.getElementById("notif-btn").addEventListener("click", (e) => {
    e.stopPropagation();
    document.getElementById("notif-dropdown").classList.toggle("hidden");
  });
  document.getElementById("mark-read-btn").addEventListener("click", async () => {
    await apiFetch("/api/notifications/read", { method: "POST" });
    await loadNotifications();
  });

  // Tangani klik notifikasi dari document (capture) agar tetap berfungsi
  // meskipun isi daftar notifikasi dirender ulang.
  const handleNotificationActivation = (e) => {
    const target = e.target instanceof Element
      ? e.target.closest("#notif-list [data-question-id]")
      : null;
    if (!target) return;
    if (e.type === "keydown" && e.key !== "Enter" && e.key !== " ") return;
    if (e.type === "keydown") e.preventDefault();

    const questionId = Number(target.getAttribute("data-question-id"));
    if (!Number.isInteger(questionId) || questionId <= 0) {
      showToast("Pertanyaan terkait notifikasi tidak ditemukan.", "error");
      return;
    }
    e.preventDefault();
    e.stopPropagation();
    document.getElementById("notif-dropdown").classList.add("hidden");
    openQuestionDetail(questionId);
  };
  document.addEventListener("click", handleNotificationActivation, true);
  document.addEventListener("keydown", handleNotificationActivation, true);
  document.addEventListener("click", (e) => {
    const wrapper = document.getElementById("notif-wrapper");
    if (!wrapper.contains(e.target)) {
      document.getElementById("notif-dropdown").classList.add("hidden");
    }
  });

  // Admin tabs & filters
  document.querySelectorAll("[data-admin-tab]").forEach((tab) => {
    tab.addEventListener("click", () => {
      state.adminTab = tab.dataset.adminTab;
      document.querySelectorAll("[data-admin-tab]").forEach((t) => t.classList.toggle("active", t === tab));
      document.getElementById("admin-users-panel").classList.toggle("hidden", state.adminTab !== "users");
      document.getElementById("admin-moderation-panel").classList.toggle("hidden", state.adminTab !== "moderation");
      if (state.adminTab === "users") loadAdminUsers();
      else loadAdminModeration();
    });
  });

  document.getElementById("admin-user-search").addEventListener("input", () => loadAdminUsers());
  document.getElementById("admin-user-role").addEventListener("change", () => loadAdminUsers());
  document.getElementById("admin-user-status").addEventListener("change", () => loadAdminUsers());
  document.getElementById("admin-add-user-btn").addEventListener("click", () => openAdminUserModal(null));

  document.querySelectorAll("[data-mod-subtab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.modSubtab = btn.dataset.modSubtab;
      document.querySelectorAll("[data-mod-subtab]").forEach((b) => b.classList.toggle("active", b === btn));
      renderModerationSubtab();
    });
  });
}

function resetToForum() {
  state.keyword = "";
  document.getElementById("search-input").value = "";
  document.getElementById("clear-search-btn").classList.add("hidden");
  hideSearchFeedback();
  switchView("forum");
  loadQuestions(false);
}

function switchView(viewName) {
  state.view = viewName;
  const forumView = document.getElementById("forum-view");
  const centerFeed = document.getElementById("center-feed");
  const detailView = document.getElementById("question-detail-view");
  const profileView = document.getElementById("profile-view");
  const adminView = document.getElementById("admin-view");

  if (viewName === "admin") {
    forumView.classList.add("hidden");
    profileView.classList.add("hidden");
    adminView.classList.remove("hidden");
  } else if (viewName === "detail") {
    adminView.classList.add("hidden");
    profileView.classList.add("hidden");
    forumView.classList.remove("hidden");
    centerFeed.classList.add("hidden");
    detailView.classList.remove("hidden");
  } else if (viewName === "profile") {
    adminView.classList.add("hidden");
    forumView.classList.add("hidden");
    profileView.classList.remove("hidden");
  } else {
    adminView.classList.add("hidden");
    profileView.classList.add("hidden");
    forumView.classList.remove("hidden");
    detailView.classList.add("hidden");
    centerFeed.classList.remove("hidden");
  }
}

// --- Auth & Notifications ---
async function loadCurrentUser() {
  try {
    const res = await apiFetch("/api/auth/me");
    state.user = res.user;
    renderAuthArea();
    if (state.user) {
      await loadNotifications();
      startNotificationPolling();
    }
  } catch {
    state.user = null;
    renderAuthArea();
  }
}

function renderAuthArea() {
  const area = document.getElementById("auth-area");
  const adminBtn = document.getElementById("admin-nav-btn");
  const notifWrapper = document.getElementById("notif-wrapper");

  if (!state.user) {
    adminBtn.classList.add("hidden");
    notifWrapper.classList.add("hidden");
    area.innerHTML = `<button type="button" id="open-login-btn" class="btn btn-primary btn-sm">Masuk</button>`;
    document.getElementById("open-login-btn").addEventListener("click", () => openAuthModal("login"));
    return;
  }

  notifWrapper.classList.remove("hidden");
  adminBtn.classList.toggle("hidden", state.user.role !== "admin");

  area.innerHTML = `
    <div class="user-menu" id="user-menu">
      <button type="button" id="user-menu-toggle" class="user-menu-toggle" aria-haspopup="true" aria-controls="user-menu-dropdown" aria-expanded="false">
        ${escapeHtml(state.user.username)}
      </button>
      <div id="user-menu-dropdown" class="user-menu-dropdown hidden">
        <div class="user-menu-status">
          <span class="account-status-icon role-${escapeHtml(state.user.role)}" aria-hidden="true"></span>
          <span>${roleLabel(state.user.role)}</span>
        </div>
        <button type="button" id="profile-btn" class="user-menu-profile">Profil</button>
        <button type="button" id="logout-btn" class="user-menu-logout">Keluar</button>
      </div>
    </div>
  `;
  document.getElementById("profile-btn").addEventListener("click", async () => {
    document.getElementById("user-menu-dropdown").classList.add("hidden");
    document.getElementById("user-menu-toggle").setAttribute("aria-expanded", "false");
    await openProfilePage();
  });
  document.getElementById("logout-btn").addEventListener("click", async () => {
    try {
      await apiFetch("/api/auth/logout", { method: "POST" });
      state.user = null;
      if (notificationPollingTimer !== null) {
        clearInterval(notificationPollingTimer);
        notificationPollingTimer = null;
      }
      renderAuthArea();
      showToast("Anda telah keluar.", "info");
      if (state.view === "admin" || state.view === "profile") switchView("forum");
      if (state.view === "detail" && state.activeQuestion) {
        await openQuestionDetail(state.activeQuestion.question_id);
      }
    } catch (err) {
      showToast(err.message, "error");
    }
  });
}

async function openProfilePage() {
  if (!state.user) {
    showToast("Silakan login untuk melihat profil.", "error");
    openAuthModal("login");
    return;
  }
  try {
    await refreshProfilePage();
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function refreshProfilePage() {
  const activity = await apiFetch("/api/profile/activity");
  renderProfilePage(activity);
  switchView("profile");
}

function renderProfilePage(activity) {
  document.getElementById("profile-name").textContent = state.user.full_name;
  document.getElementById("profile-identity").innerHTML =
    `@${escapeHtml(state.user.username)} · ${roleLabel(state.user.role)} ${renderTutorAchievementBadge(activity.achievement?.has_tutor_badge)}`;

  const questionList = document.getElementById("profile-questions");
  questionList.innerHTML = activity.questions.length
    ? activity.questions.map((question) => `
        <article class="profile-activity-item">
          <div class="profile-activity-meta">
            <span class="status-badge status-${escapeHtml(question.status)}">${escapeHtml(question.status)}</span>
            ${question.is_hidden ? `<span class="status-badge status-acc-suspended">Disembunyikan</span>` : ""}
            <time>${formatDate(question.created_at)}</time>
            ${question.is_hidden ? "" : `<button type="button" class="profile-delete-btn" data-kind="question" data-id="${question.question_id}" aria-label="Hapus pertanyaan" title="Hapus pertanyaan">${renderTrashIcon()}</button>`}
          </div>
          <button type="button" class="profile-question-link" data-qid="${question.question_id}" ${question.is_hidden ? "disabled" : ""}>
            ${escapeHtml(question.title)}
          </button>
          <span class="muted-xs">${question.answer_count} jawaban</span>
        </article>`)
      .join("")
    : `<p class="profile-empty">Belum ada pertanyaan yang diunggah.</p>`;

  const ratingList = document.getElementById("profile-ratings");
  ratingList.innerHTML = activity.ratings.length
    ? activity.ratings.map((rating) => `
        <article class="profile-activity-item">
          <div class="profile-activity-meta">
            <span class="profile-rating-stars" aria-label="${rating.rating} dari 5 bintang">${"★".repeat(rating.rating)}${"☆".repeat(5 - rating.rating)}</span>
            <time>${formatDate(rating.created_at)}</time>
          </div>
          <strong>${escapeHtml(rating.question_title)}</strong>
          <p>${escapeHtml(rating.answer_text)}</p>
          <span class="muted-xs">Jawaban dari ${escapeHtml(rating.answer_author)}${rating.answer_hidden ? " · Disembunyikan" : ""}</span>
          <button type="button" class="btn btn-outline btn-xs profile-cancel-rating" data-aid="${rating.answer_id}">Batalkan rating</button>
        </article>`)
      .join("")
    : `<p class="profile-empty">Belum ada rating yang diberikan.</p>`;

  const answerList = document.getElementById("profile-answers");
  answerList.innerHTML = activity.answers.length
    ? activity.answers.map((answer) => `
        <article class="profile-activity-item">
          <div class="profile-activity-meta">
            <span class="status-badge status-${escapeHtml(answer.question_status)}">${escapeHtml(answer.question_status)}</span>
            ${answer.is_accepted ? `<span class="status-badge status-Resolved">Jawaban Terbaik</span>` : ""}
            ${answer.is_hidden ? `<span class="status-badge status-acc-suspended">Disembunyikan</span>` : ""}
            <time>${formatDate(answer.created_at)}</time>
            ${answer.is_hidden ? "" : `<button type="button" class="profile-delete-btn" data-kind="answer" data-id="${answer.answer_id}" aria-label="Hapus jawaban" title="Hapus jawaban">${renderTrashIcon()}</button>`}
          </div>
          <button type="button" class="profile-answer-link" data-qid="${answer.question_id}" data-aid="${answer.answer_id}" ${answer.question_hidden ? "disabled" : ""}>
            <strong>${escapeHtml(answer.question_title)}</strong>
            <span>${escapeHtml(answer.answer_text)}</span>
          </button>
          ${answer.question_hidden ? `<span class="muted-xs">Pertanyaan sudah dihapus dari forum</span>` : ""}
          ${answer.edited_by_admin ? `<span class="muted-xs">Diedit oleh admin</span>` : ""}
        </article>`)
      .join("")
    : `<p class="profile-empty">Belum ada balasan yang dikirim.</p>`;

  questionList.querySelectorAll(".profile-question-link:not(:disabled)").forEach((button) => {
    button.addEventListener("click", () => openQuestionDetail(Number(button.dataset.qid), "profile"));
  });
  answerList.querySelectorAll(".profile-answer-link:not(:disabled)").forEach((button) => {
    button.addEventListener("click", () =>
      openQuestionDetail(Number(button.dataset.qid), "profile", Number(button.dataset.aid))
    );
  });
  document.querySelectorAll(".profile-delete-btn").forEach((button) => {
    button.addEventListener("click", () =>
      confirmDeleteProfileItem(button.dataset.kind, Number(button.dataset.id))
    );
  });
  document.querySelectorAll(".profile-cancel-rating").forEach((button) => {
    button.addEventListener("click", () => cancelProfileRating(Number(button.dataset.aid)));
  });
}

function renderTrashIcon() {
  return `<svg viewBox="0 0 20 20" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <path d="M3.5 5.5h13M8 5.5V3.8h4v1.7m-6.5 0 .7 11h7.6l.7-11M8.2 8.3v5.5m3.6-5.5v5.5" />
  </svg>`;
}

function confirmDeleteProfileItem(kind, id) {
  const isQuestion = kind === "question";
  const label = isQuestion ? "pertanyaan" : "jawaban";
  openModal(
    `Hapus ${isQuestion ? "Pertanyaan" : "Jawaban"}`,
    `
      <p>Konten ini akan dihapus dari forum dan tidak lagi ditampilkan di riwayat profil.</p>
      <div class="form-actions">
        <button type="button" class="btn btn-outline" id="cancel-profile-delete">Batal</button>
        <button type="button" class="btn btn-danger" id="confirm-profile-delete">Hapus ${label}</button>
      </div>
    `
  );
  document.getElementById("cancel-profile-delete").addEventListener("click", closeModal);
  document.getElementById("confirm-profile-delete").addEventListener("click", async () => {
    const confirmButton = document.getElementById("confirm-profile-delete");
    confirmButton.disabled = true;
    try {
      const res = await apiFetch(`/api/${isQuestion ? "questions" : "answers"}/${id}`, {
        method: "DELETE",
      });
      closeModal();
      showToast(res.message, "success");
      try {
        await refreshProfilePage();
      } catch (err) {
        showToast(err.message, "error");
      }
    } catch (err) {
      confirmButton.disabled = false;
      showToast(err.message, "error");
    }
  });
}

async function cancelProfileRating(answerId) {
  const cancelButton = document.querySelector(`.profile-cancel-rating[data-aid="${answerId}"]`);
  if (cancelButton) cancelButton.disabled = true;
  try {
    await apiFetch(`/api/answers/${answerId}/vote`, { method: "DELETE" });
    showToast("Rating berhasil dibatalkan.", "success");
    try {
      await refreshProfilePage();
    } catch (err) {
      showToast(err.message, "error");
    }
  } catch (err) {
    showToast(err.message, "error");
    if (cancelButton) cancelButton.disabled = false;
  }
}

async function loadNotifications() {
  if (!state.user) return;
  try {
    const res = await apiFetch("/api/notifications");
    renderNotificationsList(res.items || []);
  } catch (error) {
    console.warn("Notifikasi gagal diperbarui:", error);
  }
}

// Perbarui notifikasi otomatis selama sesi login aktif.
// Interval 8 detik agar notifikasi baru muncul tanpa refresh halaman.
let notificationPollingTimer = null;
function startNotificationPolling() {
  if (notificationPollingTimer !== null) {
    clearInterval(notificationPollingTimer);
  }
  if (!state.user) return;
  notificationPollingTimer = setInterval(loadNotifications, 8000);
}

function openAuthModal(defaultTab = "login") {
  openModal(
    "Masuk ke Saintek Overflow",
    `
    <div class="sub-tabs" style="margin-bottom: 1rem;">
      <button type="button" class="chip ${defaultTab === "login" ? "active" : ""}" id="auth-tab-login">Login</button>
      <button type="button" class="chip ${defaultTab === "register" ? "active" : ""}" id="auth-tab-register">Daftar Akun Baru</button>
    </div>
    <div id="auth-error" class="alert alert-error hidden"></div>
    <form id="auth-login-form" class="${defaultTab === "login" ? "" : "hidden"}">
      <div class="form-group">
        <label for="login-identifier">Username atau Email Kampus</label>
        <input class="form-control" id="login-identifier" placeholder="Contoh: ulil.ahmad atau ulil@saintek.uinjkt.ac.id" required />
      </div>
      <div class="form-group">
        <label for="login-password">Password</label>
        <input type="password" class="form-control" id="login-password" placeholder="Masukkan password" required />
      </div>
      <div class="form-actions">
        <button type="button" class="btn btn-outline" id="cancel-auth">Batal</button>
        <button type="submit" class="btn btn-primary">Login</button>
      </div>
    </form>

    <form id="auth-register-form" class="${defaultTab === "register" ? "" : "hidden"}">
      <div class="form-group">
        <label for="reg-fullname">Nama Lengkap</label>
        <input class="form-control" id="reg-fullname" required />
      </div>
      <div class="form-group">
        <label for="reg-username">Username</label>
        <input class="form-control" id="reg-username" required />
      </div>
      <div class="form-group">
        <label for="reg-email">Email Kampus</label>
        <input type="email" class="form-control" id="reg-email" placeholder="nama@saintek.uinjkt.ac.id" required />
      </div>
      <div class="form-group">
        <label for="reg-nim">NIM</label>
        <input class="form-control" id="reg-nim" placeholder="Contoh: 1251420130" />
      </div>
      <div class="form-group">
        <label for="reg-prodi">Program Studi</label>
        <select class="form-control" id="reg-prodi">
          ${FST_PRODI_LIST.map((p) => `<option value="${escapeHtml(p)}">${escapeHtml(p)}</option>`).join("")}
        </select>
      </div>
      <div class="form-group">
        <label for="reg-role">Peran (Role)</label>
        <select class="form-control" id="reg-role">
          <option value="mahasiswa">Mahasiswa</option>
        </select>
      </div>
      <div class="form-group">
        <label for="reg-password">Password (minimal 6 karakter)</label>
        <input type="password" class="form-control" id="reg-password" required />
      </div>
      <div class="form-actions">
        <button type="button" class="btn btn-outline" id="cancel-reg">Batal</button>
        <button type="submit" class="btn btn-primary">Daftar &amp; Masuk</button>
      </div>
    </form>
    `
  );

  const loginForm = document.getElementById("auth-login-form");
  const regForm = document.getElementById("auth-register-form");
  const tabLogin = document.getElementById("auth-tab-login");
  const tabReg = document.getElementById("auth-tab-register");
  const errBox = document.getElementById("auth-error");

  const showErr = (msg) => {
    errBox.textContent = msg;
    errBox.classList.remove("hidden");
  };

  tabLogin.addEventListener("click", () => {
    tabLogin.classList.add("active");
    tabReg.classList.remove("active");
    loginForm.classList.remove("hidden");
    regForm.classList.add("hidden");
    errBox.classList.add("hidden");
  });

  tabReg.addEventListener("click", () => {
    tabReg.classList.add("active");
    tabLogin.classList.remove("active");
    regForm.classList.remove("hidden");
    loginForm.classList.add("hidden");
    errBox.classList.add("hidden");
  });

  document.getElementById("cancel-auth").addEventListener("click", closeModal);
  document.getElementById("cancel-reg").addEventListener("click", closeModal);

  loginForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    errBox.classList.add("hidden");
    const submitBtn = loginForm.querySelector('button[type="submit"]');
    const origText = submitBtn.textContent;
    submitBtn.disabled = true;
    submitBtn.textContent = "Memproses...";
    try {
      const res = await apiFetch("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({
          identifier: document.getElementById("login-identifier").value,
          password: document.getElementById("login-password").value,
        }),
      });
      state.user = res.user;
      closeModal();
      renderAuthArea();
      await loadNotifications();
      startNotificationPolling();
      showToast(`Selamat datang, ${res.user.full_name}!`, "success");
      if (res.user.role === "admin") {
        openAdminDashboard();
      } else if (state.view === "detail" && state.activeQuestion) {
        await openQuestionDetail(state.activeQuestion.question_id);
      }
    } catch (err) {
      showErr(err.message);
    } finally {
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.textContent = origText;
      }
    }
  });

  regForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    errBox.classList.add("hidden");
    try {
      const res = await apiFetch("/api/auth/register", {
        method: "POST",
        body: JSON.stringify({
          full_name: document.getElementById("reg-fullname").value,
          username: document.getElementById("reg-username").value,
          email: document.getElementById("reg-email").value,
          nim: document.getElementById("reg-nim").value,
          prodi: document.getElementById("reg-prodi").value,
          role: document.getElementById("reg-role").value,
          password: document.getElementById("reg-password").value,
        }),
      });
      state.user = res.user;
      closeModal();
      renderAuthArea();
      await loadNotifications();
      startNotificationPolling();
      await loadStats();
      showToast("Pendaftaran berhasil! Selamat datang di Saintek Overflow.", "success");
    } catch (err) {
      showErr(err.message);
    }
  });
}

// --- Forum Feed & Search (FR-04, FR-08) ---
async function loadStats() {
  const stats = await apiFetch("/api/stats");
  applyStats(stats);
}

function showSearchFeedback(msg, type = "warning") {
  const box = document.getElementById("search-feedback");
  box.className = `alert alert-${type}`;
  box.textContent = msg;
  box.classList.remove("hidden");
}

function hideSearchFeedback() {
  const box = document.getElementById("search-feedback");
  box.classList.add("hidden");
}

function filterQuestionsByTag(tag) {
  const cleanTag = String(tag || "").trim();
  if (!cleanTag) return;
  state.tag = cleanTag;
  state.keyword = "";
  const searchInput = document.getElementById("search-input");
  const clearBtn = document.getElementById("clear-search-btn");
  if (searchInput) searchInput.value = "";
  if (clearBtn) clearBtn.classList.add("hidden");
  switchView("forum");
  loadQuestions(false);
}

function renderActiveFilters() {
  const container = document.getElementById("active-filters");
  const chips = [];
  if (state.keyword) {
    chips.push(`<span class="filter-tag">Kata kunci: "${escapeHtml(state.keyword)}"</span>`);
  }
  if (state.tag) {
    chips.push(`<span class="filter-tag">Hashtag: #${escapeHtml(state.tag)} <button type="button" class="filter-clear-tag" aria-label="Hapus filter hashtag">×</button></span>`);
  }
  container.innerHTML = chips.join("");
  const clearTag = container.querySelector(".filter-clear-tag");
  if (clearTag) clearTag.addEventListener("click", () => {
    state.tag = "";
    loadQuestions(false);
  });
}

async function loadQuestions(isSearchAction = false) {
  hideSearchFeedback();
  renderActiveFilters();

  const params = new URLSearchParams();
  if (state.keyword) params.set("keyword", state.keyword);
  if (state.tag) params.set("tag", state.tag);
  if (isSearchAction) params.set("search_action", "1");

  try {
    const res = await apiFetch(`/api/questions?${params.toString()}`);
    state.questions = res.items || [];
    renderQuestionList(res.empty_message);
  } catch (err) {
    showSearchFeedback(err.message, err.status >= 500 ? "error" : "warning");
    if (err.status >= 500) {
      document.getElementById("question-list").innerHTML = "";
    }
  }
}

function renderQuestionList(emptyMessage) {
  const container = document.getElementById("question-list");
  if (!state.questions.length) {
    container.innerHTML = `
      <div class="card empty-state">
        <h3>Hasil Tidak Ditemukan</h3>
        <p>${escapeHtml(emptyMessage || "Tidak ada pertanyaan yang sesuai.")}</p>
      </div>
    `;
    return;
  }

  container.innerHTML = state.questions
    .map((q) => {
      const tags = (q.tags || "")
        .split(",")
        .map((t) => t.trim())
        .filter(Boolean);
      return `
      <article class="card q-card" data-qid="${q.question_id}">
        <div class="q-card-top">
          <span class="status-badge status-${escapeHtml(q.status)}">${escapeHtml(q.status)}</span>
          ${q.has_image ? `<span class="img-badge">🖼️ Gambar</span>` : ""}
          ${q.edited_by_admin ? `<span class="edited-badge">(Edited by Admin)</span>` : ""}
          ${q.relevance_score > 0 ? `<span class="muted-xs" style="margin-left:auto;">Relevansi: ${q.relevance_score}</span>` : ""}
        </div>
        <h3 class="q-title">${highlightText(q.title, state.keyword)}</h3>
        <p class="q-snippet">${highlightText(q.snippet || q.description, state.keyword)}</p>
        <div class="q-card-footer">
          <div class="tag-row">
            ${tags.map((t) => `<button type="button" class="tag-pill tag-filter-btn" data-tag="${escapeHtml(t)}">#${escapeHtml(t)}</button>`).join("")}
          </div>
          <div class="q-meta">
            <span>💬 ${q.answer_count} jawaban</span>
            <span>👁 ${q.views}</span>
            <span>
              <span class="role-badge role-${escapeHtml(q.author_role)}">${roleLabel(q.author_role)}</span>
              ${escapeHtml(q.author_name)}
            </span>
          </div>
        </div>
      </article>
      `;
    })
    .join("");

  container.querySelectorAll(".q-card").forEach((card) => {
    card.addEventListener("click", () => {
      openQuestionDetail(Number(card.dataset.qid));
    });
  });
}

// --- Ask Question Modal (FR-02, FR-07) ---
function openAskModal() {
  openModal(
    "Ajukan Pertanyaan Akademik",
    `
    <div id="ask-error" class="alert alert-error hidden"></div>
    <form id="ask-form" novalidate>
      <div class="form-group">
        <label for="ask-title">Judul Pertanyaan *</label>
        <input class="form-control" id="ask-title" placeholder="Contoh: Bagaimana cara menentukan titik ekuivalen titrasi asam-basa?" />
      </div>
      <div class="form-group">
        <label for="ask-tags">Tag Topik (pisahkan dengan koma)</label>
        <input class="form-control" id="ask-tags" placeholder="Contoh: kimia analitik, titrasi, praktikum" />
      </div>
      <div class="form-group">
        <label for="ask-desc">Detail Pertanyaan *</label>
        <textarea class="form-control" id="ask-desc" rows="5" placeholder="Jelaskan konteks materi kuliah, bagian yang belum dipahami, atau percobaan yang sudah dilakukan..."></textarea>
      </div>
      ${renderImageUploaderHtml("ask")}
      <div class="form-actions">
        <button type="button" class="btn btn-outline" id="cancel-ask">Batal</button>
        <button type="submit" class="btn btn-primary">Kirim Pertanyaan</button>
      </div>
    </form>
    `
  );

  const askPicker = setupImagePicker("ask", "ask-desc");
  document.getElementById("cancel-ask").addEventListener("click", closeModal);
  document.getElementById("ask-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = e.currentTarget;
    const submitBtn = form.querySelector('button[type="submit"]');
    const origText = submitBtn.textContent;
    const errBox = document.getElementById("ask-error");
    errBox.classList.add("hidden");
    submitBtn.disabled = true;
    submitBtn.textContent = "Mengirim...";
    try {
      const created = await apiFetch("/api/questions", {
        method: "POST",
        body: JSON.stringify({
          title: document.getElementById("ask-title").value,
          tags: document.getElementById("ask-tags").value,
          description: document.getElementById("ask-desc").value,
          image_url: askPicker.getValue(),
        }),
      });
      closeModal();
      showToast("Pertanyaan berhasil dipublikasikan!", "success");
      state.activeQuestion = created;
      state.detailReturnView = "forum";
      switchView("detail");
      renderQuestionDetail(created);
      Promise.all([loadStats(), loadQuestions(false)]);
    } catch (err) {
      errBox.textContent = err.message;
      errBox.classList.remove("hidden");
    } finally {
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.textContent = origText;
      }
    }
  });
}

// --- Question Detail, Answer, Voting, Report (FR-03, FR-06, FR-07) ---
async function openQuestionDetail(questionId, returnView = "forum", answerId = null) {
  try {
    const q = await apiFetch(`/api/questions/${questionId}`);
    state.activeQuestion = q;
    state.detailReturnView = returnView;
    switchView("detail");
    renderQuestionDetail(q);
    if (answerId !== null) {
      const answerCard = document.querySelector(`.answer-card[data-aid="${answerId}"]`);
      if (answerCard) {
        answerCard.scrollIntoView({ behavior: "smooth", block: "center" });
        answerCard.classList.add("profile-answer-highlight");
        setTimeout(() => answerCard.classList.remove("profile-answer-highlight"), 2400);
      }
    }
  } catch (err) {
    showToast(err.message, "error");
  }
}

function renderQuestionDetail(q) {
  const view = document.getElementById("question-detail-view");
  const tags = (q.tags || "")
    .split(",")
    .map((t) => t.trim())
    .filter(Boolean);

  const canResolve =
    state.user &&
    q.status !== "Resolved" &&
    q.answers.length > 0 &&
    (state.user.user_id === q.user_id || state.user.role === "dosen" || state.user.role === "admin");

  view.innerHTML = `
    <div class="detail-back">
      <button type="button" id="back-feed-btn" class="btn btn-outline btn-sm">&larr; ${state.detailReturnView === "profile" ? "Kembali ke Profil" : state.detailReturnView === "admin" ? "Kembali ke Dashboard Admin" : "Kembali ke Daftar Pertanyaan"}</button>
    </div>

    <article class="card detail-card">
      <div class="q-card-top">
        <span class="status-badge status-${escapeHtml(q.status)}">${escapeHtml(q.status)}</span>
        ${q.edited_by_admin ? `<span class="edited-badge">(Edited by Admin)</span>` : ""}
        <span class="muted-xs" style="margin-left:auto;">${formatDate(q.created_at)} &bull; ${q.views} kali dilihat</span>
      </div>
      <h1 class="detail-title">${escapeHtml(q.title)}</h1>
      <div class="detail-body">${escapeHtml(q.description)}</div>
      ${
        q.image_url
          ? `<div class="attachment-wrap"><img src="${escapeHtml(q.image_url)}" alt="Lampiran pertanyaan" class="attachment-img zoomable-img" data-title="${escapeHtml(q.title)}" /></div>`
          : ""
      }
      <div class="tag-row" style="margin-bottom: 1rem;">
        ${tags.map((t) => `<button type="button" class="tag-pill tag-filter-btn" data-tag="${escapeHtml(t)}">#${escapeHtml(t)}</button>`).join("")}
      </div>
      <div class="detail-actions">
        <div class="q-meta">
          <span>Ditanyakan oleh <strong>${escapeHtml(q.author_name)}</strong></span>
          <span class="role-badge role-${escapeHtml(q.author_role)}">${roleLabel(q.author_role)}</span>
          <span>(${escapeHtml(q.author_prodi)})</span>
        </div>
        <div style="display:flex; gap:0.5rem; flex-wrap:wrap;">
          ${
            canResolve
              ? `<button type="button" id="resolve-q-btn" class="btn btn-success btn-xs">Tandai Selesai (Resolved)</button>`
              : ""
          }
          <button type="button" class="btn btn-outline btn-xs report-btn" data-type="question" data-id="${q.question_id}">
            Laporkan
          </button>
        </div>
      </div>
    </article>

    <div class="answers-header">
      <h3 style="margin:0;">${q.answers.length} Jawaban</h3>
    </div>

    <div id="answers-list">
      ${
        q.answers.length
          ? q.answers
              .map((a) => {
                const userStars = a.user_rating || 0;
                const ratingSummary = a.rating_count
                  ? `<span class="rating-avg-badge">★ ${Number(a.avg_rating).toFixed(1)}</span> <span>(${a.rating_count} penilaian)</span>`
                  : `<span>Belum ada rating</span>`;
                return `
          <div class="card answer-card ${a.is_accepted && a.confirmed_by_name ? "accepted" : ""}" data-aid="${a.answer_id}">
            <div class="answer-main">
              <div class="q-card-top">
                <span class="role-badge role-${escapeHtml(a.author_role)}">${roleLabel(a.author_role)}</span>
                <strong>${escapeHtml(a.author_name)}</strong>
                ${renderTutorAchievementBadge(a.has_tutor_badge)}
                ${a.is_accepted && a.confirmed_by_name ? `<span class="lecturer-confirmation-badge">Terkonfirmasi oleh dosen: ${escapeHtml(a.confirmed_by_name)}</span>` : ""}
                ${a.edited_by_admin ? `<span class="edited-badge">(Edited by Admin)</span>` : ""}
                <span class="muted-xs" style="margin-left:auto;">${formatDate(a.created_at)}</span>
              </div>
              <div class="answer-text">${escapeHtml(a.answer_text)}</div>
              ${
                a.image_url
                  ? `<div class="attachment-wrap"><img src="${escapeHtml(a.image_url)}" alt="Lampiran jawaban" class="attachment-img zoomable-img" data-title="Lampiran Jawaban (${escapeHtml(a.author_name)})" /></div>`
                  : ""
              }
              <div class="rating-bar" data-aid="${a.answer_id}">
                <div class="star-row" role="group" aria-label="Beri rating bintang">
                  ${[1, 2, 3, 4, 5]
                    .map(
                      (star) => `
                    <button type="button" class="star-btn ${star <= userStars ? "filled" : ""}" data-star="${star}" data-aid="${a.answer_id}" aria-pressed="${star <= userStars}" title="Beri ${star} bintang">★</button>
                  `
                    )
                    .join("")}
                </div>
                <div class="rating-meta" id="rating-meta-${a.answer_id}">
                  ${ratingSummary}
                  ${userStars ? `<span class="muted-xs">&bull; Rating Anda: ${userStars}★</span>` : ""}
                </div>
              </div>
              <section class="answer-comments">
                <div class="answer-comments-heading">Diskusi (${(a.comments || []).length})</div>
                <div class="answer-comment-list">
                  ${(a.comments || []).map((comment) => `
                    <div class="answer-comment">
                      <div class="answer-comment-meta">
                        <strong>${escapeHtml(comment.author_name)}</strong>
                        <span class="role-badge role-${escapeHtml(comment.author_role)}">${roleLabel(comment.author_role)}</span>
                        <time>${formatDate(comment.created_at)}</time>
                      </div>
                      <p>${escapeHtml(comment.comment_text)}</p>
                    </div>`).join("") || '<p class="answer-comments-empty">Belum ada balasan. Mulai diskusinya!</p>'}
                </div>
                <form class="answer-comment-form" data-aid="${a.answer_id}">
                  <textarea class="form-control" name="comment_text" rows="2" maxlength="1000" placeholder="Tulis balasan untuk jawaban ini (maks. 1000 karakter)..."></textarea>
                  <button type="submit" class="btn btn-outline btn-xs">Kirim Balasan</button>
                </form>
              </section>
              <div class="answer-footer">
                <span>${escapeHtml(a.author_prodi)}</span>
                <div style="display:flex; gap:0.45rem;">
                  ${
                    state.user?.role === "dosen"
                      ? `<button type="button" class="btn btn-outline btn-xs accept-ans-btn" data-aid="${a.answer_id}">${a.is_accepted && a.confirmed_by_name ? "Cabut Konfirmasi" : "Konfirmasi Jawaban Terbaik"}</button>`
                      : ""
                  }
                  <button type="button" class="btn btn-outline btn-xs report-btn" data-type="answer" data-id="${a.answer_id}">Laporkan</button>
                </div>
              </div>
            </div>
          </div>`;
              })
              .join("")
          : `<div class="card empty-state"><p>Belum ada jawaban. Jadilah orang pertama yang membantu menjawab!</p></div>`
      }
    </div>

    <div class="card answer-form-card">
      <h3 style="margin:0 0 0.75rem;">Berikan Jawaban Anda</h3>
      <div id="answer-error" class="alert alert-error hidden"></div>
      <form id="answer-form" novalidate>
        <div class="form-group">
          <textarea id="answer-textarea" class="form-control" rows="4" placeholder="Tulis penjelasan atau solusi secara terstruktur (minimal 10 karakter)..."></textarea>
        </div>
        ${renderImageUploaderHtml("ans")}
        <div class="form-actions">
          <button type="submit" class="btn btn-primary">Kirim Jawaban</button>
        </div>
      </form>
    </div>
  `;

  const ansPicker = setupImagePicker("ans", "answer-textarea");

  view.querySelectorAll(".zoomable-img").forEach((img) => {
    img.addEventListener("click", () => openImageLightbox(img.src, img.dataset.title || "Lampiran Gambar"));
  });

  document.getElementById("back-feed-btn").addEventListener("click", async () => {
    const returnView = state.detailReturnView;
    state.detailReturnView = "forum";
    if (returnView === "profile") {
      switchView("profile");
      return;
    }
    if (returnView === "admin") {
      switchView("admin");
      renderModerationSubtab();
      return;
    }
    switchView("forum");
    await loadQuestions(false);
  });

  // Star Rating buttons (FR-06)
  view.querySelectorAll(".rating-bar").forEach((bar) => {
    const aid = Number(bar.dataset.aid);
    const stars = [...bar.querySelectorAll(".star-btn")];
    const starRow = bar.querySelector(".star-row");

    stars.forEach((btn) => {
      const starVal = Number(btn.dataset.star);
      btn.addEventListener("mouseenter", () => {
        stars.forEach((s) => s.classList.toggle("preview", Number(s.dataset.star) <= starVal));
      });
      btn.addEventListener("click", async () => {
        if (!state.user) {
          showToast("Silakan login untuk memberikan rating bintang.", "error");
          openAuthModal("login");
          return;
        }
        stars.forEach((s) => {
          s.disabled = true;
        });
        try {
          const res = await apiFetch(`/api/answers/${aid}/vote`, {
            method: "POST",
            body: JSON.stringify({ rating: starVal }),
          });
          const activeCount = res.user_rating || 0;
          stars.forEach((s) => {
            s.classList.remove("preview");
            s.classList.toggle("filled", Number(s.dataset.star) <= activeCount);
            s.setAttribute("aria-pressed", String(Number(s.dataset.star) <= activeCount));
          });
          const metaEl = document.getElementById(`rating-meta-${aid}`);
          const avgHtml = res.rating_count
            ? `<span class="rating-avg-badge">★ ${Number(res.avg_rating).toFixed(1)}</span> <span>(${res.rating_count} penilaian)</span>`
            : `<span>Belum ada rating</span>`;
          const userHtml = res.user_rating ? `<span class="muted-xs">&bull; Rating Anda: ${res.user_rating}★</span>` : "";
          metaEl.innerHTML = `${avgHtml} ${userHtml}`;
        } catch (err) {
          showToast(err.message, "error");
        } finally {
          stars.forEach((s) => {
            s.disabled = false;
          });
        }
      });
    });
    starRow.addEventListener("mouseleave", () => {
      stars.forEach((s) => s.classList.remove("preview"));
    });
  });

  // Reply to any answer
  view.querySelectorAll(".answer-comment-form").forEach((form) => {
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!state.user) {
        showToast("Silakan login terlebih dahulu untuk membalas jawaban.", "error");
        openAuthModal("login");
        return;
      }
      const textarea = form.querySelector("textarea[name='comment_text']");
      const submitBtn = form.querySelector('button[type="submit"]');
      const commentText = textarea.value.trim();
      if (commentText.length < 2) {
        showToast("Balasan minimal 2 karakter.", "error");
        return;
      }
      submitBtn.disabled = true;
      try {
        await apiFetch(`/api/answers/${Number(form.dataset.aid)}/comments`, {
          method: "POST",
          body: JSON.stringify({ comment_text: commentText }),
        });
        await openQuestionDetail(q.question_id);
        showToast("Balasan berhasil dikirim.", "success");
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        submitBtn.disabled = false;
      }
    });
  });

  // Resolve question
  const resolveBtn = document.getElementById("resolve-q-btn");
  if (resolveBtn) {
    resolveBtn.addEventListener("click", async () => {
      try {
        const updated = await apiFetch(`/api/questions/${q.question_id}/resolve`, {
          method: "POST",
          body: JSON.stringify({}),
        });
        state.activeQuestion = updated;
        renderQuestionDetail(updated);
        await loadStats();
        showToast("Pertanyaan ditandai sebagai Resolved!", "success");
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  }

  view.querySelectorAll(".accept-ans-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const answerId = Number(btn.dataset.aid);
      const isConfirmed = btn.textContent.trim() === "Cabut Konfirmasi";
      try {
        const updated = await apiFetch(`/api/answers/${answerId}/confirm`, {
          method: isConfirmed ? "DELETE" : "POST",
        });
        state.activeQuestion = updated;
        renderQuestionDetail(updated);
        showToast(isConfirmed ? "Konfirmasi dosen berhasil dicabut." : "Jawaban berhasil dikonfirmasi oleh dosen.", "success");
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  });

  // Report buttons
  view.querySelectorAll(".report-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (!state.user) {
        showToast("Silakan login untuk melaporkan konten.", "error");
        openAuthModal("login");
        return;
      }
      openReportModal(btn.dataset.type, Number(btn.dataset.id));
    });
  });

  // Submit Answer (FR-03, FR-07)
  document.getElementById("answer-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!state.user) {
      showToast("Silakan login terlebih dahulu untuk menjawab.", "error");
      openAuthModal("login");
      return;
    }
    const form = e.currentTarget;
    const submitBtn = form.querySelector('button[type="submit"]');
    const origText = submitBtn.textContent;
    const errBox = document.getElementById("answer-error");
    errBox.classList.add("hidden");
    submitBtn.disabled = true;
    submitBtn.textContent = "Mengirim...";
    try {
      await apiFetch(`/api/questions/${q.question_id}/answers`, {
        method: "POST",
        body: JSON.stringify({
          answer_text: document.getElementById("answer-textarea").value,
          image_url: ansPicker.getValue(),
        }),
      });
      showToast("Jawaban berhasil ditambahkan!", "success");
      await openQuestionDetail(q.question_id);
      loadStats();
    } catch (err) {
      errBox.textContent = err.message;
      errBox.classList.remove("hidden");
    } finally {
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.textContent = origText;
      }
    }
  });
}

function openReportModal(contentType, contentId) {
  openModal(
    "Laporkan Konten ke Admin",
    `
    <div id="report-error" class="alert alert-error hidden"></div>
    <form id="report-form">
      <div class="form-group">
        <label for="report-reason">Alasan Pelaporan</label>
        <select class="form-control" id="report-reason-select" style="margin-bottom:0.5rem;">
          <option value="Spam / Promosi Komersial">Spam / Promosi Komersial</option>
          <option value="SARA / Ujaran Kebencian">SARA / Ujaran Kebencian</option>
          <option value="Kata Kasar / Tidak Pantas">Kata Kasar / Tidak Pantas</option>
          <option value="Di Luar Topik Akademik">Di Luar Topik Akademik</option>
          <option value="Plagiarisme / Joki Tugas">Plagiarisme / Joki Tugas</option>
          <option value="other">Lainnya...</option>
        </select>
        <input class="form-control hidden" id="report-reason-custom" placeholder="Tuliskan detail alasan pelaporan..." />
      </div>
      <div class="form-actions">
        <button type="button" class="btn btn-outline" id="cancel-report">Batal</button>
        <button type="submit" class="btn btn-danger">Kirim Laporan</button>
      </div>
    </form>
    `
  );

  const select = document.getElementById("report-reason-select");
  const custom = document.getElementById("report-reason-custom");
  select.addEventListener("change", () => {
    custom.classList.toggle("hidden", select.value !== "other");
  });
  document.getElementById("cancel-report").addEventListener("click", closeModal);
  document.getElementById("report-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const reason = select.value === "other" ? custom.value : select.value;
    const errBox = document.getElementById("report-error");
    try {
      const payload = { reason };
      if (contentType === "question") payload.question_id = contentId;
      else payload.answer_id = contentId;
      const res = await apiFetch("/api/reports", { method: "POST", body: JSON.stringify(payload) });
      closeModal();
      showToast(res.message, "success");
    } catch (err) {
      errBox.textContent = err.message;
      errBox.classList.remove("hidden");
    }
  });
}

// --- Admin Dashboard (FR-09, FR-10, UC-07, UC-08) ---
async function openAdminDashboard() {
  if (!state.user || state.user.role !== "admin") {
    showToast("Akses hanya untuk Administrator.", "error");
    return;
  }
  switchView("admin");
  await Promise.all([loadAdminUsers(), loadAdminModeration()]);
}

async function loadAdminUsers() {
  const search = document.getElementById("admin-user-search").value.trim();
  const role = document.getElementById("admin-user-role").value;
  const status = document.getElementById("admin-user-status").value;

  const params = new URLSearchParams({ role, status });
  if (search) params.set("search", search);

  try {
    const res = await apiFetch(`/api/admin/users?${params.toString()}`);
    renderAdminUsersTable(res.items || []);
  } catch (err) {
    showToast(err.message, "error");
  }
}

function renderAdminUsersTable(users) {
  const tbody = document.getElementById("admin-users-tbody");
  if (!users.length) {
    tbody.innerHTML = `<tr><td colspan="7" style="text-align:center; padding:1.5rem;">Tidak ada pengguna yang cocok dengan filter.</td></tr>`;
    return;
  }

  tbody.innerHTML = users
    .map(
      (u) => `
      <tr>
        <td>
          <strong>${escapeHtml(u.full_name)}</strong><br />
          <span class="muted-xs">@${escapeHtml(u.username)}</span>
        </td>
        <td><code>${escapeHtml(u.nim || "-")}</code></td>
        <td>${escapeHtml(u.email)}</td>
        <td>${escapeHtml(u.prodi)}</td>
        <td><span class="role-badge role-${escapeHtml(u.role)}">${roleLabel(u.role)}</span></td>
        <td><span class="status-badge status-acc-${escapeHtml(u.account_status)}">${escapeHtml(u.account_status)}</span></td>
        <td>
          <div style="display:flex; gap:0.35rem; flex-wrap:wrap;">
            <button type="button" class="btn btn-outline btn-xs edit-user-btn" data-uid="${u.user_id}">Detail / Edit</button>
            ${
              u.user_id !== state.user.user_id && u.account_status !== "deleted"
                ? `<button type="button" class="btn btn-danger btn-xs del-user-btn" data-uid="${u.user_id}" data-name="${escapeHtml(u.full_name)}">Hapus</button>`
                : ""
            }
          </div>
        </td>
      </tr>`
    )
    .join("");

  tbody.querySelectorAll(".edit-user-btn").forEach((btn) => {
    const u = users.find((x) => x.user_id === Number(btn.dataset.uid));
    btn.addEventListener("click", () => openAdminUserModal(u));
  });

  tbody.querySelectorAll(".del-user-btn").forEach((btn) => {
    btn.addEventListener("click", () => confirmDeleteUser(Number(btn.dataset.uid), btn.dataset.name));
  });
}

function openAdminUserModal(userObj) {
  const isEdit = Boolean(userObj);
  openModal(
    isEdit ? `Detail / Edit Akun: ${userObj.full_name}` : "Tambah Pengguna Baru",
    `
    <div id="admin-user-err" class="alert alert-error hidden"></div>
    <form id="admin-user-form" novalidate>
      <div class="form-group">
        <label>Nama Lengkap *</label>
        <input class="form-control" id="au-fullname" value="${escapeHtml(userObj?.full_name || "")}" required />
      </div>
      ${
        !isEdit
          ? `<div class="form-group">
              <label>Username *</label>
              <input class="form-control" id="au-username" required />
            </div>`
          : ""
      }
      <div class="form-group">
        <label>Email Kampus *</label>
        <input type="email" class="form-control" id="au-email" value="${escapeHtml(userObj?.email || "")}" required />
      </div>
      <div class="form-group">
        <label>NIM / NIP</label>
        <input class="form-control" id="au-nim" value="${escapeHtml(userObj?.nim || "")}" />
      </div>
      <div class="form-group">
        <label>Program Studi</label>
        <input class="form-control" id="au-prodi" list="admin-prodi-list" value="${escapeHtml(userObj?.prodi || "Teknik Informatika")}" />
        <datalist id="admin-prodi-list">
          ${FST_PRODI_LIST.map((p) => `<option value="${escapeHtml(p)}"></option>`).join("")}
        </datalist>
      </div>
      <div class="form-group">
        <label>Role</label>
        <select class="form-control" id="au-role">
          <option value="mahasiswa" ${userObj?.role === "mahasiswa" ? "selected" : ""}>Mahasiswa</option>
          <option value="dosen" ${userObj?.role === "dosen" ? "selected" : ""}>Dosen</option>
          <option value="admin" ${userObj?.role === "admin" ? "selected" : ""}>Admin</option>
        </select>
      </div>
      ${
        isEdit
          ? `<div class="form-group">
              <label>Status Akun</label>
              <select class="form-control" id="au-status">
                <option value="active" ${userObj.account_status === "active" ? "selected" : ""}>Active</option>
                <option value="nonaktif" ${userObj.account_status === "nonaktif" ? "selected" : ""}>Nonaktif</option>
                <option value="suspended" ${userObj.account_status === "suspended" ? "selected" : ""}>Suspended</option>
              </select>
            </div>`
          : `<div class="form-group">
              <label>Password Awal *</label>
              <input type="password" class="form-control" id="au-password" value="saintek123" required />
            </div>`
      }
      <div class="form-actions">
        <button type="button" class="btn btn-outline" id="cancel-au">Batal</button>
        <button type="submit" class="btn btn-primary">${isEdit ? "Simpan Perubahan" : "Simpan Pengguna"}</button>
      </div>
    </form>
    `
  );

  document.getElementById("cancel-au").addEventListener("click", closeModal);
  document.getElementById("admin-user-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errBox = document.getElementById("admin-user-err");
    errBox.classList.add("hidden");
    try {
      if (isEdit) {
        await apiFetch(`/api/admin/users/${userObj.user_id}`, {
          method: "PUT",
          body: JSON.stringify({
            full_name: document.getElementById("au-fullname").value,
            email: document.getElementById("au-email").value,
            nim: document.getElementById("au-nim").value,
            prodi: document.getElementById("au-prodi").value,
            role: document.getElementById("au-role").value,
            account_status: document.getElementById("au-status").value,
          }),
        });
        showToast("Data pengguna berhasil diperbarui.", "success");
      } else {
        await apiFetch("/api/admin/users", {
          method: "POST",
          body: JSON.stringify({
            full_name: document.getElementById("au-fullname").value,
            username: document.getElementById("au-username").value,
            email: document.getElementById("au-email").value,
            nim: document.getElementById("au-nim").value,
            prodi: document.getElementById("au-prodi").value,
            role: document.getElementById("au-role").value,
            password: document.getElementById("au-password").value,
          }),
        });
        showToast("Pengguna baru berhasil ditambahkan.", "success");
      }
      closeModal();
      await Promise.all([loadAdminUsers(), loadStats()]);
    } catch (err) {
      errBox.textContent = err.message;
      errBox.classList.remove("hidden");
    }
  });
}

function confirmDeleteUser(userId, fullName) {
  openModal(
    "Konfirmasi Hapus Akun",
    `
    <p>Apakah Anda yakin ingin menghapus akun <strong>${escapeHtml(fullName)}</strong> secara permanen? Sesi aktif pengguna ini akan langsung diputus.</p>
    <div class="form-actions">
      <button type="button" class="btn btn-outline" id="cancel-del-u">Batal</button>
      <button type="button" class="btn btn-danger" id="confirm-del-u">Ya, Hapus</button>
    </div>
    `
  );
  document.getElementById("cancel-del-u").addEventListener("click", closeModal);
  document.getElementById("confirm-del-u").addEventListener("click", async () => {
    try {
      const res = await apiFetch(`/api/admin/users/${userId}`, { method: "DELETE" });
      closeModal();
      showToast(res.message, "success");
      await Promise.all([loadAdminUsers(), loadStats()]);
    } catch (err) {
      showToast(err.message, "error");
    }
  });
}

async function loadAdminModeration() {
  try {
    const data = await apiFetch("/api/admin/moderation");
    state.adminModData = data;
    document.getElementById("mod-pending-count").textContent = String((data.reports || []).length);
    renderModerationSubtab();
  } catch (err) {
    showToast(err.message, "error");
  }
}

function renderModerationSubtab() {
  const container = document.getElementById("mod-subcontent");
  const data = state.adminModData;
  if (!data) return;

  if (state.modSubtab === "reports") {
    const reports = data.reports || [];
    if (!reports.length) {
      container.innerHTML = `<div class="empty-state"><p>Tidak ada antrian konten yang dilaporkan saat ini.</p></div>`;
      return;
    }
    container.innerHTML = reports
      .map(
        (r) => `
      <div class="mod-card">
        <div class="q-card-top">
          <span class="status-badge status-Open">Dilaporkan (${escapeHtml(r.content_type)})</span>
          <strong>Alasan: ${escapeHtml(r.reason)}</strong>
          <span class="muted-xs" style="margin-left:auto;">Pelapor: ${escapeHtml(r.reporter_name)} &bull; ${formatDate(r.created_at)}</span>
        </div>
        <div style="margin:0.5rem 0;">
          <strong>Judul Pertanyaan:</strong> ${escapeHtml(r.question_title || "-")}
          <p class="muted-sm" style="white-space:pre-wrap; margin-top:0.35rem;">${escapeHtml(r.content_body || "")}</p>
          ${
            r.image_url
              ? `<div class="attachment-wrap"><img src="${escapeHtml(r.image_url)}" alt="Lampiran konten dilaporkan" class="attachment-img" style="max-height:220px;" /></div>`
              : ""
          }
          <div class="muted-xs">Penulis: <strong>${escapeHtml(r.author_name)}</strong> (@${escapeHtml(r.author_username)}) &bull; Status akun: <strong>${escapeHtml(r.author_status)}</strong></div>
        </div>
        <div class="mod-card-actions">
          <button type="button" class="btn btn-danger btn-xs mod-del-btn" data-type="${r.content_type}" data-cid="${r.content_type === "question" ? r.question_id : r.answer_id}" data-rid="${r.report_id}" data-aid="${r.author_id}" data-aname="${escapeHtml(r.author_name)}">Hapus Konten</button>
          <button type="button" class="btn btn-outline btn-xs mod-edit-btn" data-type="${r.content_type}" data-cid="${r.content_type === "question" ? r.question_id : r.answer_id}" data-rid="${r.report_id}" data-title="${escapeHtml(r.question_title || "")}" data-body="${escapeHtml(r.content_body || "")}">Edit Konten</button>
          <button type="button" class="btn btn-success btn-xs mod-approve-btn" data-type="${r.content_type}" data-cid="${r.content_type === "question" ? r.question_id : r.answer_id}" data-rid="${r.report_id}">Abaikan Laporan / Setujui</button>
          <button type="button" class="btn btn-outline btn-xs mod-sanction-btn" data-uid="${r.author_id}">Beri Sanksi Penulis</button>
        </div>
      </div>`
      )
      .join("");
  } else if (state.modSubtab === "public") {
    const qs = data.public_questions || [];
    container.innerHTML = `
      <h4 style="margin:0.8rem 0 0.4rem;">Daftar Pertanyaan Publik</h4>
      ${qs
        .map(
          (q) => `
        <div class="mod-card">
          <div class="q-card-top">
            <span class="status-badge status-${escapeHtml(q.status)}">${escapeHtml(q.status)}</span>
            ${q.is_hidden ? `<span class="status-badge status-acc-suspended">Disembunyikan</span>` : ""}
            ${q.edited_by_admin ? `<span class="edited-badge">(Edited by Admin)</span>` : ""}
            <span class="muted-xs" style="margin-left:auto;">${escapeHtml(q.author_name)} &bull; ${formatDate(q.created_at)}</span>
          </div>
          <strong>${escapeHtml(q.title)}</strong>
          <p class="muted-sm">${escapeHtml(q.description)}</p>
          <div class="mod-card-actions">
            <button type="button" class="btn btn-primary btn-xs mod-view-question-btn" data-qid="${q.question_id}">Lihat Pertanyaan</button>
            ${
              !q.is_hidden
                ? `<button type="button" class="btn btn-danger btn-xs mod-del-btn" data-type="question" data-cid="${q.question_id}" data-rid="" data-aid="${q.author_id}" data-aname="${escapeHtml(q.author_name)}">Hapus Konten</button>`
                : `<button type="button" class="btn btn-success btn-xs mod-approve-btn" data-type="question" data-cid="${q.question_id}" data-rid="">Pulihkan Konten</button>`
            }
            <button type="button" class="btn btn-outline btn-xs mod-edit-btn" data-type="question" data-cid="${q.question_id}" data-rid="" data-title="${escapeHtml(q.title)}" data-body="${escapeHtml(q.description)}">Edit Konten</button>
          </div>
        </div>`
        )
        .join("")}
    `;
  } else {
    const logs = data.logs || [];
    if (!logs.length) {
      container.innerHTML = `<div class="empty-state"><p>Belum ada riwayat tindakan moderasi.</p></div>`;
      return;
    }
    container.innerHTML = `
      <div class="table-wrap" style="margin-top:0.75rem;">
        <table class="data-table">
          <thead>
            <tr>
              <th>Waktu</th>
              <th>Admin</th>
              <th>Aksi</th>
              <th>Alasan</th>
              <th>Catatan</th>
            </tr>
          </thead>
          <tbody>
            ${logs
              .map(
                (l) => `
              <tr>
                <td>${formatDate(l.created_at)}</td>
                <td>${escapeHtml(l.admin_name)}</td>
                <td><span class="role-badge role-admin">${escapeHtml(l.action)}</span></td>
                <td>${escapeHtml(l.reason)}</td>
                <td>${escapeHtml(l.notes)}</td>
              </tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
    `;
    return;
  }

  // Bind moderation action buttons
  container.querySelectorAll(".mod-del-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      openModDeleteModal(
        btn.dataset.type,
        Number(btn.dataset.cid),
        btn.dataset.rid ? Number(btn.dataset.rid) : null,
        Number(btn.dataset.aid),
        btn.dataset.aname
      );
    });
  });

  container.querySelectorAll(".mod-view-question-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      openQuestionDetail(Number(btn.dataset.qid), "admin");
    });
  });

  container.querySelectorAll(".mod-edit-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      openModEditModal(
        btn.dataset.type,
        Number(btn.dataset.cid),
        btn.dataset.rid ? Number(btn.dataset.rid) : null,
        btn.dataset.title,
        btn.dataset.body
      );
    });
  });

  container.querySelectorAll(".mod-approve-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        await apiFetch("/api/admin/moderation/action", {
          method: "POST",
          body: JSON.stringify({
            action: "approve",
            content_type: btn.dataset.type,
            content_id: Number(btn.dataset.cid),
            report_id: btn.dataset.rid ? Number(btn.dataset.rid) : null,
          }),
        });
        showToast("Konten disetujui dan dikembalikan ke status bersih.", "success");
        await Promise.all([loadAdminModeration(), loadQuestions(false), loadStats()]);
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  });

  container.querySelectorAll(".mod-sanction-btn").forEach((btn) => {
    btn.addEventListener("click", () => openSanctionModal(Number(btn.dataset.uid)));
  });
}

function openModDeleteModal(contentType, contentId, reportId, authorId, authorName) {
  openModal(
    "Konfirmasi Hapus Konten Melanggar",
    `
    <div id="mod-del-err" class="alert alert-error hidden"></div>
    <form id="mod-del-form">
      <div class="form-group">
        <label>Pilih Alasan Pelanggaran *</label>
        <select class="form-control" id="mod-del-reason">
          <option value="Spam / Promosi Komersial">Spam / Promosi Komersial</option>
          <option value="SARA / Ujaran Kebencian">SARA / Ujaran Kebencian</option>
          <option value="Kata Kasar / Tidak Pantas">Kata Kasar / Tidak Pantas</option>
          <option value="Di Luar Topik Akademik">Di Luar Topik Akademik</option>
          <option value="Plagiarisme / Kecurangan Akademik">Plagiarisme / Kecurangan Akademik</option>
        </select>
      </div>
      <div class="form-group">
        <label style="display:flex; align-items:center; gap:0.5rem; font-weight:500;">
          <input type="checkbox" id="mod-also-suspend" />
          Beri Sanksi Penulis (${escapeHtml(authorName)}) menjadi Suspended
        </label>
      </div>
      <div class="form-actions">
        <button type="button" class="btn btn-outline" id="cancel-mod-del">Batal</button>
        <button type="submit" class="btn btn-danger">Konfirmasi Hapus</button>
      </div>
    </form>
    `
  );
  document.getElementById("cancel-mod-del").addEventListener("click", closeModal);
  document.getElementById("mod-del-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiFetch("/api/admin/moderation/action", {
        method: "POST",
        body: JSON.stringify({
          action: "delete",
          content_type: contentType,
          content_id: contentId,
          report_id: reportId,
          reason: document.getElementById("mod-del-reason").value,
        }),
      });
      if (document.getElementById("mod-also-suspend").checked && authorId) {
        await apiFetch(`/api/admin/users/${authorId}`, {
          method: "PUT",
          body: JSON.stringify({ account_status: "suspended" }),
        });
      }
      closeModal();
      showToast("Konten berhasil dihapus dari tampilan publik.", "success");
      await Promise.all([loadAdminModeration(), loadAdminUsers(), loadQuestions(false), loadStats()]);
    } catch (err) {
      const box = document.getElementById("mod-del-err");
      box.textContent = err.message;
      box.classList.remove("hidden");
    }
  });
}

function openModEditModal(contentType, contentId, reportId, curTitle, curBody) {
  openModal(
    "Sunting Konten (Edited by Admin)",
    `
    <div id="mod-edit-err" class="alert alert-error hidden"></div>
    <form id="mod-edit-form">
      ${
        contentType === "question"
          ? `<div class="form-group">
              <label>Judul Pertanyaan</label>
              <input class="form-control" id="mod-edit-title" value="${escapeHtml(curTitle)}" />
            </div>`
          : ""
      }
      <div class="form-group">
        <label>Isi Konten</label>
        <textarea class="form-control" id="mod-edit-body" rows="6">${escapeHtml(curBody)}</textarea>
      </div>
      <div class="form-actions">
        <button type="button" class="btn btn-outline" id="cancel-mod-edit">Batal</button>
        <button type="submit" class="btn btn-primary">Simpan Suntingan</button>
      </div>
    </form>
    `
  );
  document.getElementById("cancel-mod-edit").addEventListener("click", closeModal);
  document.getElementById("mod-edit-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiFetch("/api/admin/moderation/action", {
        method: "POST",
        body: JSON.stringify({
          action: "edit",
          content_type: contentType,
          content_id: contentId,
          report_id: reportId,
          new_title: contentType === "question" ? document.getElementById("mod-edit-title").value : null,
          new_body: document.getElementById("mod-edit-body").value,
          reason: "Penyuntingan konten sensitif/tidak pantas oleh Admin",
        }),
      });
      closeModal();
      showToast("Konten disunting (Edited by Admin) & notifikasi dikirim ke penulis.", "success");
      await Promise.all([loadAdminModeration(), loadQuestions(false)]);
    } catch (err) {
      const box = document.getElementById("mod-edit-err");
      box.textContent = err.message;
      box.classList.remove("hidden");
    }
  });
}

async function openSanctionModal(userId) {
  try {
    const res = await apiFetch("/api/admin/users");
    const target = (res.items || []).find((u) => u.user_id === userId);
    if (target) openAdminUserModal(target);
  } catch (err) {
    showToast(err.message, "error");
  }
}

document.addEventListener("DOMContentLoaded", init);
