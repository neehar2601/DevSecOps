// Behaviour tests for the static UI. They load the real index.html and app.js into jsdom
// and talk to an in-memory fake of the API, so no server or browser is needed.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { JSDOM } from 'jsdom';

const staticDir = new URL('../../app/static/', import.meta.url);
const html = readFileSync(new URL('index.html', staticDir), 'utf8');
const js = readFileSync(new URL('app.js', staticDir), 'utf8');

const settle = (ms = 25) => new Promise((resolve) => setTimeout(resolve, ms));

/** Minimal in-memory stand-in for the real API. */
function fakeApi() {
  const users = new Map(); // username -> password
  const tokens = new Map(); // token -> username
  const items = []; // {id, title, description, owner}
  let nextId = 1;
  const calls = [];

  const reply = (status, data) => ({
    ok: status >= 200 && status < 300,
    status,
    json: async () => {
      if (data === undefined) throw new Error('no body');
      return data;
    },
  });

  async function fetch(path, opts = {}) {
    const method = opts.method || 'GET';
    calls.push(`${method} ${path}`);
    const url = new URL(path, 'http://localhost');
    const body = opts.body ? JSON.parse(opts.body) : undefined;
    const auth = (opts.headers || {}).Authorization || '';
    const user = tokens.get(auth.replace('Bearer ', ''));

    if (url.pathname === '/health') return reply(200, { status: 'ok' });
    if (url.pathname === '/ready') return reply(200, { status: 'ready' });

    if (url.pathname === '/auth/register' && method === 'POST') {
      if (users.has(body.username)) return reply(409, { detail: 'Username already taken' });
      users.set(body.username, body.password);
      return reply(201, { username: body.username });
    }
    if (url.pathname === '/auth/login' && method === 'POST') {
      if (users.get(body.username) !== body.password) {
        return reply(401, { detail: 'Invalid username or password' });
      }
      const token = `tok-${tokens.size + 1}`;
      tokens.set(token, body.username);
      return reply(200, { access_token: token, token_type: 'bearer' });
    }

    if (!user) return reply(401, { detail: 'Invalid or missing credentials' });

    if (url.pathname === '/items' && method === 'GET') {
      return reply(200, items.filter((i) => i.owner === user).map(({ owner, ...rest }) => rest));
    }
    if (url.pathname === '/items' && method === 'POST') {
      const item = { id: nextId++, title: body.title, description: body.description || '', owner: user };
      items.push(item);
      const { owner, ...rest } = item;
      return reply(201, rest);
    }
    const match = url.pathname.match(/^\/items\/(\d+)$/);
    if (match) {
      const item = items.find((i) => i.id === Number(match[1]) && i.owner === user);
      if (!item) return reply(404, { detail: 'Item not found' });
      if (method === 'PUT') {
        item.title = body.title;
        item.description = body.description || '';
        const { owner, ...rest } = item;
        return reply(200, rest);
      }
      if (method === 'DELETE') {
        items.splice(items.indexOf(item), 1);
        return reply(204, undefined);
      }
    }
    return reply(404, { detail: 'Not Found' });
  }

  return { fetch, calls, tokens };
}

async function boot() {
  const dom = new JSDOM(html, { url: 'http://localhost/', runScripts: 'outside-only', pretendToBeVisual: true });
  const { window } = dom;
  const api = fakeApi();
  window.fetch = api.fetch;
  window.__xss = false;
  window.alert = () => {
    window.__xss = true;
  };
  window.eval(js);
  await settle();
  const doc = window.document;
  const $ = (id) => doc.getElementById(id);

  const type = (id, value) => {
    $(id).value = value;
  };
  const submit = async (formId) => {
    $(formId).dispatchEvent(new window.Event('submit', { bubbles: true, cancelable: true }));
    await settle();
  };
  const click = async (node) => {
    node.dispatchEvent(new window.MouseEvent('click', { bubbles: true, cancelable: true }));
    await settle();
  };
  const buttonWithText = (root, text) => [...root.querySelectorAll('button')].find((b) => b.textContent === text);

  async function register(username = 'alice', password = 'correct-horse-battery') {
    await click($('tab-register'));
    type('username', username);
    type('password', password);
    await submit('auth-form');
  }

  async function addItem(title, description = '') {
    type('item-title', title);
    type('item-desc', description);
    await submit('item-form');
  }

  return { window, doc, $, api, type, submit, click, buttonWithText, register, addItem };
}

test('starts on the sign-in view with the service status painted', async () => {
  const t = await boot();
  assert.equal(t.$('auth-view').hidden, false);
  assert.equal(t.$('items-view').hidden, true);
  assert.equal(t.$('dot-health').className, 'dot ok');
  assert.equal(t.$('dot-ready').className, 'dot ok');
  assert.match(t.$('txt-ready').textContent, /Database: OK/);
  t.window.close();
});

test('switching to register changes the labels and autocomplete hints', async () => {
  const t = await boot();
  await t.click(t.$('tab-register'));
  assert.equal(t.$('auth-submit').textContent, 'Create account');
  assert.equal(t.$('password').getAttribute('autocomplete'), 'new-password');
  assert.equal(t.$('auth-hint').hidden, false);
  await t.click(t.$('tab-login'));
  assert.equal(t.$('auth-submit').textContent, 'Sign in');
  assert.equal(t.$('password').getAttribute('autocomplete'), 'current-password');
  t.window.close();
});

test('client-side validation blocks bad input without calling the API', async () => {
  const t = await boot();
  const before = t.api.calls.length;
  t.type('username', 'ab');
  t.type('password', 'long-enough-pw');
  await t.submit('auth-form');
  assert.match(t.$('auth-error').textContent, /Username must be/);
  t.type('username', 'alice');
  t.type('password', 'short');
  await t.submit('auth-form');
  assert.match(t.$('auth-error').textContent, /at least 8/);
  t.type('password', 'é'.repeat(40)); // 80 bytes, over bcrypt's limit
  await t.submit('auth-form');
  assert.match(t.$('auth-error').textContent, /at most 72 bytes/);
  assert.equal(t.api.calls.length, before);
  t.window.close();
});

test('registering signs the user in, and the token is never stored in the browser', async () => {
  const t = await boot();
  await t.register();
  assert.equal(t.$('items-view').hidden, false);
  assert.equal(t.$('auth-view').hidden, true);
  assert.equal(t.$('whoami').textContent, 'alice');
  assert.equal(t.$('password').value, '');
  assert.equal(t.window.localStorage.length, 0);
  assert.equal(t.window.sessionStorage.length, 0);
  assert.equal(t.doc.cookie, '');
  t.window.close();
});

test('wrong credentials show the server message and keep the sign-in view', async () => {
  const t = await boot();
  t.type('username', 'nobody');
  t.type('password', 'whatever-123');
  await t.submit('auth-form');
  assert.equal(t.$('auth-view').hidden, false);
  assert.match(t.$('auth-error').textContent, /Invalid username or password/);
  t.window.close();
});

test('adds, edits and deletes an item', async () => {
  const t = await boot();
  await t.register();
  assert.equal(t.$('empty').hidden, false);

  await t.addItem('First', 'details');
  assert.equal(t.$('items').children.length, 1);
  assert.equal(t.$('count').textContent, '1 item');
  assert.equal(t.$('empty').hidden, true);
  assert.equal(t.$('item-title').value, '');

  await t.click(t.buttonWithText(t.$('items'), 'Edit'));
  const form = t.$('items').querySelector('form[data-edit-form]');
  form.elements.title.value = 'Renamed';
  form.dispatchEvent(new t.window.Event('submit', { bubbles: true, cancelable: true }));
  await settle();
  assert.equal(t.$('items').querySelector('h3').textContent, 'Renamed');

  await t.click(t.buttonWithText(t.$('items'), 'Delete'));
  assert.ok(t.buttonWithText(t.$('items'), 'Confirm delete'), 'asks for confirmation first');
  await t.click(t.buttonWithText(t.$('items'), 'Confirm delete'));
  assert.equal(t.$('items').children.length, 0);
  assert.equal(t.$('count').textContent, '0 items');
  assert.equal(t.$('empty').hidden, false);
  t.window.close();
});

test('item content from the server is rendered as text, never as HTML (XSS)', async () => {
  const t = await boot();
  await t.register();
  const payload = '<img src=x onerror="alert(1)"><script>alert(2)</script>';
  await t.addItem(payload, '<b onmouseover="alert(3)">bold</b>');
  const list = t.$('items');
  assert.equal(list.querySelector('h3').textContent, payload);
  assert.equal(list.querySelectorAll('img, script, b').length, 0, 'no elements were created from the text');
  assert.equal(t.window.__xss, false);
  // still safe after switching to edit mode, which fills inputs from the same data
  await t.click(t.buttonWithText(list, 'Edit'));
  assert.equal(list.querySelector('input[name="title"]').value, payload);
  assert.equal(list.querySelectorAll('img, script, b').length, 0);
  t.window.close();
});

test('an expired session returns to sign-in with a message and clears the list', async () => {
  const t = await boot();
  await t.register();
  await t.addItem('keep me');
  t.api.tokens.clear(); // the server forgets the token
  await t.addItem('second');
  assert.equal(t.$('auth-view').hidden, false);
  assert.equal(t.$('items').children.length, 0);
  assert.match(t.$('toast').textContent, /session has expired/i);
  t.window.close();
});

test('signing out clears the items and the user name', async () => {
  const t = await boot();
  await t.register();
  await t.addItem('private');
  await t.click(t.$('logout'));
  assert.equal(t.$('auth-view').hidden, false);
  assert.equal(t.$('items').children.length, 0);
  assert.equal(t.$('user-box').hidden, true);
  t.window.close();
});
