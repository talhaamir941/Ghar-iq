function showToast(message, type) {
  const box = document.getElementById("toastContainer");
  const el = document.createElement("div");
  el.className = "toast align-items-center border-0 text-bg-" + (type || "success");
  el.setAttribute("role", "alert");
  el.innerHTML = '<div class="d-flex"><div class="toast-body"></div><button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast"></button></div>';
  el.querySelector(".toast-body").textContent = message;
  box.appendChild(el);
  new bootstrap.Toast(el, { delay: 4000 }).show();
}

// GharIQ front-end helpers (no secrets here).
document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll(".server-toast").forEach(el => new bootstrap.Toast(el, { delay: 5000 }).show());
});

// Ads: photo preview + count check, reject modal
document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("adForm");
  if (form) {
    const input = document.getElementById("images"), preview = document.getElementById("preview");
    const max = parseInt(form.dataset.maxImages, 10), existing = parseInt(form.dataset.existing, 10);
    const removed = () => document.querySelectorAll(".remove-check:checked").length;
    input.addEventListener("change", () => {
      preview.innerHTML = "";
      if (existing - removed() + input.files.length > max) {
        showToast("You can have at most " + max + " photos in total.", "danger");
        input.value = ""; return;
      }
      Array.from(input.files).forEach(f => {
        const col = document.createElement("div"); col.className = "col-4";
        const img = document.createElement("img"); img.className = "preview-img"; img.src = URL.createObjectURL(f);
        col.appendChild(img); preview.appendChild(col);
      });
    });
  }
  const rm = document.getElementById("rejectModal");
  if (rm) rm.addEventListener("show.bs.modal", e => {
    document.getElementById("rejectForm").action = e.relatedTarget.dataset.rejectUrl;
    document.getElementById("rejectTitle").textContent = e.relatedTarget.dataset.rejectTitle;
  });
});

// Listings: re-sort as soon as the sort box changes
document.addEventListener("DOMContentLoaded", () => {
  const sort = document.getElementById("sort");
  if (sort) sort.addEventListener("change", () => sort.form.submit());
});

// Matching: example phrases, WhatsApp message editing
document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll(".example-chip").forEach(a => a.addEventListener("click", e => {
    e.preventDefault(); const q = document.getElementById("q"); q.value = a.dataset.example; q.focus();
  }));
  const text = document.getElementById("waText"), link = document.getElementById("waLink");
  if (text && link) {
    text.addEventListener("input", () => { link.href = text.dataset.base + encodeURIComponent(text.value); });
    document.getElementById("waCopy").addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(text.value); } catch (err) { text.select(); document.execCommand("copy"); }
      showToast("Message copied.", "success");
    });
  }
});

// Buttons: copy page link, show/hide password
document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll("[data-copy-link]").forEach(btn => btn.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(window.location.href); showToast("Link copied.", "success"); }
    catch (err) { showToast("Could not copy. Copy the address from the browser bar.", "danger"); }
  }));
  document.querySelectorAll('input[type="password"]').forEach(input => {
    const wrap = document.createElement("div"); wrap.className = "pw-wrap";
    if (input.classList.contains("is-invalid")) wrap.classList.add("is-invalid");   // keeps the red error text visible
    input.parentNode.insertBefore(wrap, input); wrap.appendChild(input);
    const btn = document.createElement("button");
    btn.type = "button"; btn.className = "pw-toggle"; btn.setAttribute("aria-label", "Show password");
    btn.innerHTML = '<i class="bi bi-eye"></i>';
    btn.addEventListener("click", () => {
      const show = input.type === "password";
      input.type = show ? "text" : "password";
      btn.innerHTML = '<i class="bi bi-eye' + (show ? "-slash" : "") + '"></i>';
      btn.setAttribute("aria-label", show ? "Hide password" : "Show password");
    });
    wrap.appendChild(btn);
  });
});
