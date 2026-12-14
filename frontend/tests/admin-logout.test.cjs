const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../js/admin-logout.js'), 'utf8');
const html = fs.readFileSync(path.join(__dirname, '../stripeadmin.html'), 'utf8');

function loadLogout(fetchImpl) {
  const window = { fetch: fetchImpl };
  vm.runInNewContext(source, { window, Error });
  return {
    logout: window.requestAdminLogout,
    showMessage: window.showAdminLogoutMessage,
  };
}

test('logout redirects only after the server confirms success', async () => {
  const calls = [];
  const messages = [];
  const navigations = [];
  const { logout } = loadLogout(async (url, options) => {
    calls.push({ url, options });
    return calls.length === 1
      ? { ok: true, json: async () => ({ token: 'csrf-token' }) }
      : { ok: true, status: 204 };
  });

  const result = await logout({
    apiUrl: 'https://bff.example',
    setMessage: (...args) => messages.push(args),
    navigate: (url) => navigations.push(url),
  });

  assert.equal(result, true);
  assert.equal(calls[1].options.method, 'POST');
  assert.equal(calls[1].options.headers['X-CSRF-Token'], 'csrf-token');
  assert.deepEqual(navigations, ['https://bff.example/auth/login']);
  assert.equal(messages.at(-1)[1], false);
});

test('logout stays on the page and reports an HTTP failure', async () => {
  let callCount = 0;
  const { logout, showMessage } = loadLogout(async () => {
    callCount += 1;
    return callCount === 1
      ? { ok: true, json: async () => ({ token: 'csrf-token' }) }
      : { ok: false, status: 503 };
  });
  const navigations = [];
  const status = { hidden: true, textContent: '', dataset: {} };

  const result = await logout({
    apiUrl: 'https://bff.example',
    setMessage: (message, failed) => showMessage(status, message, failed),
    navigate: (url) => navigations.push(url),
  });

  assert.equal(result, false);
  assert.deepEqual(navigations, []);
  assert.equal(status.hidden, false);
  assert.equal(status.dataset.error, 'true');
  assert.match(status.textContent, /HTTP 503/);
});

test('logout reports network errors without claiming success', async () => {
  const { logout, showMessage } = loadLogout(async () => {
    throw new Error('network down');
  });
  const navigations = [];
  const status = { hidden: true, textContent: '', dataset: {} };

  const result = await logout({
    apiUrl: 'https://bff.example',
    setMessage: (message, failed) => showMessage(status, message, failed),
    navigate: (url) => navigations.push(url),
  });

  assert.equal(result, false);
  assert.deepEqual(navigations, []);
  assert.equal(status.hidden, false);
  assert.equal(status.dataset.error, 'true');
  assert.match(status.textContent, /network down/);
});

test('logout status target is visible and announced to assistive technology', () => {
  assert.match(html, /id="logout-status"[^>]*role="status"[^>]*aria-live="polite"[^>]*hidden/);
  assert.match(source, /element\.hidden = false/);
  assert.match(source, /element\.textContent = message/);
});
