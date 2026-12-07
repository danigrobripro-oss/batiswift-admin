const API_URL = (window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1')
      ? 'http://localhost:8000'
      : 'https://agent-btp.onrender.com';
    const SECRET_KEY = 'batiswift_admin_secret';

    const $ = (id) => document.getElementById(id);
    let adminSecret = sessionStorage.getItem(SECRET_KEY) || '';

    function adminHeaders() {
      return { 'X-Admin-Secret': adminSecret, 'Accept': 'application/json' };
    }

    async function adminFetch(path, timeoutMs = 60000) {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), timeoutMs);
      let response;
      try {
        response = await fetch(`${API_URL}${path}`, {
          headers: adminHeaders(), cache: 'no-store', signal: controller.signal
        });
      } catch (err) {
        if (err.name === 'AbortError') {
          throw new Error('Le serveur ne répond pas (60s). Le backend Render est peut-être endormi.');
        }
        throw new Error('Serveur inaccessible.');
      } finally {
        clearTimeout(timer);
      }
      let data = null;
      try { data = await response.json(); } catch (_) {}
      if (!response.ok) {
        throw new Error((data && data.error) || `Erreur HTTP ${response.status}`);
      }
      return data;
    }

    function fmtEuro(n) {
      if (n === null || n === undefined) return '—';
      return Number(n).toLocaleString('fr-FR', { style: 'currency', currency: 'EUR', maximumFractionDigits: 2 });
    }

    function fmtDate(v) {
      if (!v) return '—';
      const d = new Date(v);
      if (Number.isNaN(d.getTime())) return '—';
      return d.toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' });
    }

    function escapeHtml(v) {
      return String(v ?? '').replace(/[&<>'"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#039;','"':'&quot;'}[c]));
    }

    function statusBadge(paymentStatus) {
      const s = String(paymentStatus || '').toLowerCase();
      if (s === 'succeeded') return '<span class="badge-admin success">Réussi</span>';
      if (s === 'processing' || s === 'requires_capture') return '<span class="badge-admin warning">En cours</span>';
      if (s === 'canceled' || s === 'requires_payment_method') return '<span class="badge-admin danger">Échoué</span>';
      return `<span class="badge-admin gold">${escapeHtml(paymentStatus || '—')}</span>`;
    }

    function subBadge(subStatus, cancelAtEnd) {
      const s = String(subStatus || '').toLowerCase();
      let label = s;
      let cls = 'gold';
      if (s === 'active') { label = 'Actif'; cls = 'success'; }
      else if (s === 'trialing') { label = 'Essai'; cls = 'success'; }
      else if (s === 'past_due') { label = 'Impayé'; cls = 'danger'; }
      else if (s === 'canceled') { label = 'Annulé'; cls = 'danger'; }
      else if (s === 'unpaid') { label = 'Impayé'; cls = 'danger'; }
      const suffix = cancelAtEnd ? ' (résiliation)' : '';
      return `<span class="badge-admin ${cls}">${label}${suffix}</span>`;
    }

    function renderChart(daily) {
      const el = $('chart-bars');
      const now = new Date();
      const days = [];
      for (let i = 29; i >= 0; i--) {
        const d = new Date(now); d.setDate(now.getDate() - i);
        const key = d.toISOString().slice(0, 10);
        const found = (daily || []).find(x => x.date === key);
        days.push({ date: key, amount: found ? found.amount_eur : 0, label: d.getDate() });
      }
      const max = Math.max(1, ...days.map(d => d.amount));
      el.innerHTML = days.map(d => `
        <div class="bar-day" title="${d.date} : ${fmtEuro(d.amount)}">
          <div class="bar" style="height:${Math.max(4, (d.amount / max) * 160)}px;"></div>
          <div class="bar-label">${d.label}</div>
        </div>
      `).join('');
    }

    function renderPayments(payments) {
      const el = $('payments-table');
      if (!payments || !payments.length) {
        el.innerHTML = '<div class="empty-state">Aucun paiement enregistré.</div>';
        return;
      }
      const rows = payments.map(p => `
        <tr>
          <td><code style="font-size:.7rem;color:var(--gris);">${escapeHtml(p.id.slice(0, 20))}…</code></td>
          <td>${escapeHtml(p.description || '—')}</td>
          <td>${fmtEuro(p.amount_eur)}</td>
          <td>${statusBadge(p.status)}</td>
          <td>${fmtDate(p.created)}</td>
        </tr>
      `).join('');
      el.innerHTML = `
        <table class="admin-table">
          <thead><tr><th>ID</th><th>Description</th><th>Montant</th><th>Statut</th><th>Date</th></tr></thead>
          <tbody>${rows}</tbody>
        </table>`;
    }

    function renderSubscriptions(subs) {
      const el = $('subscriptions-table');
      if (!subs || !subs.length) {
        el.innerHTML = '<div class="empty-state">Aucun abonnement enregistré.</div>';
        return;
      }
      const rows = subs.map(s => `
        <tr>
          <td><code style="font-size:.7rem;color:var(--gris);">${escapeHtml(s.id.slice(0, 20))}…</code></td>
          <td>${escapeHtml(s.customer || '—')}</td>
          <td>${fmtEuro(s.amount_eur)}</td>
          <td>${subBadge(s.status, s.cancel_at_period_end)}</td>
          <td>${fmtDate(s.current_period_end)}</td>
        </tr>
      `).join('');
      el.innerHTML = `
        <table class="admin-table">
          <thead><tr><th>ID</th><th>Client</th><th>Montant</th><th>Statut</th><th>Prochaine échéance</th></tr></thead>
          <tbody>${rows}</tbody>
        </table>`;
    }

    async function loadFinance() {
      $('refresh-btn').disabled = true;
      $('refresh-btn').classList.add('loading');

      try {
        const [overview, payments, subs] = await Promise.all([
          adminFetch('/api/admin/stripe/overview'),
          adminFetch('/api/admin/stripe/payments?limit=20'),
          adminFetch('/api/admin/stripe/subscriptions'),
        ]);

        // KPI
        const r = overview.revenue || {};
        $('kpi-ca-total').textContent = fmtEuro(r.ca_total_eur);
        $('kpi-ca-30d').textContent = fmtEuro(r.ca_30d_eur);
        $('kpi-mrr').textContent = fmtEuro(r.mrr_eur);
        $('kpi-transactions').textContent = Number(r.nb_transactions || 0).toLocaleString('fr-FR');

        // Solde
        const b = overview.balance || {};
        $('kpi-balance-available').textContent = fmtEuro(b.available_eur);
        $('kpi-balance-pending').textContent = fmtEuro(b.pending_eur);
        $('kpi-subs').textContent = Number(r.nb_subscriptions_actives || 0).toLocaleString('fr-FR');
        $('kpi-mode-value').textContent = overview.mode === 'live' ? 'Live' : 'Test';

        // Badge mode
        const badge = $('mode-badge');
        badge.textContent = overview.mode === 'live' ? 'Live' : 'Test';
        badge.className = 'mode-badge ' + (overview.mode === 'live' ? 'live' : 'test');
        badge.style.display = 'inline-block';

        renderChart(overview.daily_30d || []);
        renderPayments(payments.payments || []);
        renderSubscriptions(subs.subscriptions || []);

        $('last-update').textContent = new Date().toLocaleString('fr-FR', {
          dateStyle: 'short', timeStyle: 'short'
        });
      } catch (err) {
        console.error(err);
        if (/403|refus|incorrect/i.test(err.message)) {
          sessionStorage.removeItem(SECRET_KEY);
          adminSecret = '';
          showLogin(err.message);
        } else {
          $('payments-table').innerHTML = `<div class="error-state">Impossible de charger les paiements : ${escapeHtml(err.message)}</div>`;
          $('subscriptions-table').innerHTML = `<div class="error-state">Impossible de charger les abonnements : ${escapeHtml(err.message)}</div>`;
          $('chart-bars').innerHTML = `<div class="error-state">${escapeHtml(err.message)}</div>`;
        }
      } finally {
        $('refresh-btn').disabled = false;
        $('refresh-btn').classList.remove('loading');
      }
    }

    function showLogin(message) {
      $('admin-overlay').classList.add('open');
      $('login-error').style.display = message ? 'block' : 'none';
      $('login-error').textContent = message || 'Clé incorrecte ou serveur indisponible.';
      $('admin-secret-input').focus();
    }

    async function validateSecret(secret) {
      adminSecret = secret;
      try {
        await adminFetch('/api/admin/stripe/overview');
        sessionStorage.setItem(SECRET_KEY, secret);
        $('admin-overlay').classList.remove('open');
        $('login-error').style.display = 'none';
        await loadFinance();
        return null;
      } catch (e) {
        adminSecret = '';
        return e.message || 'Erreur inconnue.';
      }
    }

    $('admin-login-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const secret = $('admin-secret-input').value.trim();
      if (!secret) return;

      const btn = $('admin-login-submit');
      btn.disabled = true;
      btn.textContent = 'Connexion…';
      $('login-error').style.display = 'block';
      $('login-error').style.color = 'var(--gris)';
      $('login-error').textContent = 'Connexion au serveur…';

      const err = await validateSecret(secret);
      btn.disabled = false;
      btn.textContent = 'Accéder aux finances';

      if (err) {
        $('login-error').style.color = 'var(--danger)';
        $('login-error').textContent = err;
      }
    });

    $('refresh-btn').addEventListener('click', loadFinance);
    $('logout-btn').addEventListener('click', () => {
      sessionStorage.removeItem(SECRET_KEY);
      adminSecret = '';
      $('admin-secret-input').value = '';
      showLogin();
    });

    if (adminSecret) {
      $('admin-overlay').classList.remove('open');
      loadFinance();
    } else {
      showLogin();
    }
