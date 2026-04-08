/* ============================================================
   Global utilities
   ============================================================ */

function showToast(message, duration) {
  const toast = document.getElementById('toast');
  if (!toast) return;
  toast.textContent = message;
  toast.classList.add('show');
  clearTimeout(toast._timer);
  toast._timer = setTimeout(() => toast.classList.remove('show'), duration || 2500);
}

/* ============================================================
   Add Application Modal
   ============================================================ */

function openAddModal() {
  const overlay = document.getElementById('addModalOverlay');
  if (!overlay) return;
  overlay.classList.add('open');

  // Pre-fill today's date
  const dateField = document.getElementById('addDateApplied');
  if (dateField && !dateField.value) {
    dateField.value = new Date().toISOString().slice(0, 10);
  }

  // Close on backdrop click
  overlay.addEventListener('click', function handler(e) {
    if (e.target === overlay) {
      closeAddModal();
      overlay.removeEventListener('click', handler);
    }
  });

  // Close on Escape
  document.addEventListener('keydown', function escHandler(e) {
    if (e.key === 'Escape') {
      closeAddModal();
      document.removeEventListener('keydown', escHandler);
    }
  });
}

function closeAddModal() {
  const overlay = document.getElementById('addModalOverlay');
  if (overlay) overlay.classList.remove('open');
}

function submitAddForm(event) {
  event.preventDefault();
  const form = event.target;
  const btn  = document.getElementById('addSubmitBtn');

  const data = {
    company:      form.company.value.trim(),
    role:         form.role.value.trim(),
    job_url:      form.job_url ? form.job_url.value.trim() : '',
    date_applied: form.date_applied.value,
    status:       form.status.value,
    notes:        form.notes ? form.notes.value.trim() : '',
  };

  if (!data.company || !data.role || !data.date_applied || !data.status) {
    showToast('Please fill in all required fields');
    return;
  }

  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span> Adding…';

  fetch('/api/applications', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  })
  .then(r => r.json())
  .then(result => {
    btn.disabled = false;
    btn.textContent = 'Add Application';

    if (result.error) {
      showToast(result.error);
      return;
    }

    closeAddModal();
    showToast('Application added!');
    form.reset();

    // Reload the page to reflect new data
    setTimeout(() => location.reload(), 600);
  })
  .catch(() => {
    btn.disabled = false;
    btn.textContent = 'Add Application';
    showToast('Error adding application');
  });
}

/* ============================================================
   Delete application (used on dashboard + applications page)
   ============================================================ */

function deleteApp(id) {
  if (!confirm('Delete this application? This cannot be undone.')) return;

  fetch(`/api/applications/${id}`, { method: 'DELETE' })
  .then(r => r.json())
  .then(d => {
    if (d.error) { showToast(d.error); return; }
    // Remove row from table if on applications page
    const row = document.getElementById('row-' + id);
    if (row) {
      row.style.transition = 'opacity 0.2s';
      row.style.opacity = '0';
      setTimeout(() => row.remove(), 200);
    } else {
      // Dashboard: just reload
      location.reload();
    }
    showToast('Application deleted');
  })
  .catch(() => showToast('Error deleting application'));
}
