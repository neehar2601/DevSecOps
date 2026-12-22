/*
 * UI for the Secure API. Security rules this file follows (checked by tests):
 *  - no innerHTML / outerHTML / insertAdjacentHTML / document.write / eval:
 *    everything from the server is written with textContent or text nodes
 *  - no inline event handlers (the CSP forbids them): listeners are added here
 *  - the access token lives in a variable only: never in localStorage, sessionStorage or cookies
 */
(() => {
  'use strict';

  const USERNAME_RE = /^[A-Za-z0-9_.-]{3,50}$/;
  const state = {
    token: null,
    username: null,
    mode: 'login', // 'login' | 'register'
    items: [],
    editingId: null,
    confirmDeleteId: null,
  };

  const $ = (id) => document.getElementById(id);
  const ui = {
    authView: $('auth-view'),
    itemsView: $('items-view'),
    authTitle: $('auth-title'),
    authSub: $('auth-sub'),
    authForm: $('auth-form'),
    authError: $('auth-error'),
    authHint: $('auth-hint'),
    authSubmit: $('auth-submit'),
    tabLogin: $('tab-login'),
    tabRegister: $('tab-register'),
    username: $('username'),
    password: $('password'),
    userBox: $('user-box'),
    whoami: $('whoami'),
    logout: $('logout'),
    toast: $('toast'),
    itemForm: $('item-form'),
    itemTitle: $('item-title'),
    itemDesc: $('item-desc'),
    itemError: $('item-error'),
    itemSubmit: $('item-submit'),
    list: $('items'),
    empty: $('empty'),
    count: $('count'),
    itemsHeading: $('items-title'),
  };

  // ---------- helpers ----------

  /** Build an element. Text always goes in as text, never as markup. */
  function el(tag, attrs = {}, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (key === 'class') node.className = value;
      else if (key === 'text') node.textContent = value;
      else if (value === true) node.setAttribute(key, '');
      else if (value !== false && value != null) node.setAttribute(key, String(value));
    }
    for (const child of children) node.append(child);
    return node;
  }

  class ApiError extends Error {
    constructor(status, message) {
      super(message);
      this.status = status;
    }
  }

  function messageFrom(data, status) {
    const detail = data && data.detail;
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail) && detail.length) {
      return detail
        .map((d) => {
          const field = Array.isArray(d.loc) ? d.loc[d.loc.length - 1] : '';
          return field ? `${field}: ${d.msg}` : d.msg;
        })
        .join('; ');
    }
    return `Request failed (${status}).`;
  }

  async function api(path, { method = 'GET', body } = {}) {
    const headers = { Accept: 'application/json' };
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    if (state.token) headers.Authorization = `Bearer ${state.token}`;
    let res;
    try {
      res = await fetch(path, {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
        credentials: 'same-origin',
        cache: 'no-store',
      });
    } catch {
      throw new ApiError(0, 'Cannot reach the server. Check your connection and try again.');
    }
    if (res.status === 204) return null;
    let data = null;
    try {
      data = await res.json();
    } catch {
      /* non-JSON body */
    }
    if (!res.ok) {
      if (res.status === 401 && state.token) {
        signOut('Your session has expired. Please sign in again.', 'error');
      }
      throw new ApiError(res.status, messageFrom(data, res.status));
    }
    return data;
  }

  let toastTimer = null;
  function toast(message, kind = 'info') {
    ui.toast.textContent = message;
    ui.toast.className = kind === 'error' ? 'toast error' : 'toast';
    ui.toast.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      ui.toast.hidden = true;
    }, 4500);
  }

  function showError(node, message) {
    node.textContent = message;
    node.hidden = !message;
  }

  function setBusy(button, busy, busyLabel) {
    if (busy) {
      button.dataset.label = button.textContent;
      if (busyLabel) button.textContent = busyLabel;
    } else if (button.dataset.label) {
      button.textContent = button.dataset.label;
    }
    button.disabled = busy;
  }

  // ---------- views ----------

  function showAuth() {
    ui.itemsView.hidden = true;
    ui.userBox.hidden = true;
    ui.authView.hidden = false;
    ui.authTitle.focus();
  }

  function showItems() {
    ui.authView.hidden = true;
    ui.itemsView.hidden = false;
    ui.userBox.hidden = false;
    ui.whoami.textContent = state.username;
    ui.itemsHeading.focus();
  }

  function setMode(mode) {
    state.mode = mode;
    const register = mode === 'register';
    ui.tabLogin.classList.toggle('active', !register);
    ui.tabRegister.classList.toggle('active', register);
    ui.tabLogin.setAttribute('aria-pressed', String(!register));
    ui.tabRegister.setAttribute('aria-pressed', String(register));
    ui.authTitle.textContent = register ? 'Create your account' : 'Welcome back';
    ui.authSub.textContent = register
      ? 'Pick a username and a strong password.'
      : 'Sign in to manage your items.';
    ui.authSubmit.textContent = register ? 'Create account' : 'Sign in';
    ui.password.setAttribute('autocomplete', register ? 'new-password' : 'current-password');
    ui.authHint.hidden = !register;
    showError(ui.authError, '');
  }

  function signOut(message, kind = 'info') {
    state.token = null;
    state.username = null;
    state.items = [];
    state.editingId = null;
    state.confirmDeleteId = null;
    ui.list.replaceChildren();
    ui.password.value = '';
    showAuth();
    if (message) toast(message, kind);
  }

  // ---------- items ----------

  function plural(n) {
    return `${n} ${n === 1 ? 'item' : 'items'}`;
  }

  function itemCard(item) {
    if (state.editingId === item.id) {
      const title = el('input', {
        id: `edit-title-${item.id}`,
        name: 'title',
        type: 'text',
        required: true,
        maxlength: 100,
        autocomplete: 'off',
      });
      title.value = item.title;
      const desc = el('textarea', {
        id: `edit-desc-${item.id}`,
        name: 'description',
        rows: 3,
        maxlength: 500,
      });
      desc.value = item.description || '';
      return el(
        'li',
        { class: 'item' },
        el(
          'form',
          { 'data-edit-form': item.id, novalidate: true },
          el('label', { for: title.id, text: 'Title' }),
          title,
          el('label', { for: desc.id, text: 'Description' }),
          desc,
          el('p', { class: 'error', role: 'alert', hidden: true, 'data-edit-error': item.id }),
          el(
            'div',
            { class: 'actions' },
            el('button', { type: 'submit', class: 'btn primary small', text: 'Save' }),
            el('button', {
              type: 'button',
              class: 'btn small',
              'data-action': 'cancel-edit',
              'data-id': item.id,
              text: 'Cancel',
            }),
          ),
        ),
      );
    }

    const confirming = state.confirmDeleteId === item.id;
    const actions = el('div', { class: 'actions' });
    if (confirming) {
      actions.append(
        el('button', {
          type: 'button',
          class: 'btn danger small',
          'data-action': 'confirm-delete',
          'data-id': item.id,
          text: 'Confirm delete',
        }),
        el('button', {
          type: 'button',
          class: 'btn small',
          'data-action': 'cancel-delete',
          'data-id': item.id,
          text: 'Keep it',
        }),
      );
    } else {
      actions.append(
        el('button', {
          type: 'button',
          class: 'btn small',
          'data-action': 'edit',
          'data-id': item.id,
          text: 'Edit',
        }),
        el('button', {
          type: 'button',
          class: 'btn small',
          'data-action': 'delete',
          'data-id': item.id,
          text: 'Delete',
        }),
      );
    }
    const card = el('li', { class: 'item' }, el('h3', { text: item.title }));
    if (item.description) card.append(el('p', { text: item.description }));
    card.append(actions);
    return card;
  }

  function renderItems() {
    const sorted = [...state.items].sort((a, b) => b.id - a.id);
    ui.list.replaceChildren(...sorted.map(itemCard));
    ui.count.textContent = plural(sorted.length);
    ui.empty.hidden = sorted.length > 0;
  }

  async function loadItems() {
    try {
      state.items = (await api('/items?limit=100')) || [];
      renderItems();
    } catch (err) {
      if (err.status !== 401) toast(err.message, 'error');
    }
  }

  // ---------- event handlers ----------

  async function onAuthSubmit(event) {
    event.preventDefault();
    const username = ui.username.value.trim();
    const password = ui.password.value;
    showError(ui.authError, '');

    if (!USERNAME_RE.test(username)) {
      showError(ui.authError, 'Username must be 3 to 50 letters, digits, dots, dashes or underscores.');
      return;
    }
    if (password.length < 8) {
      showError(ui.authError, 'Password must be at least 8 characters.');
      return;
    }
    if (new TextEncoder().encode(password).length > 72) {
      showError(ui.authError, 'Password must be at most 72 bytes.');
      return;
    }

    setBusy(ui.authSubmit, true, state.mode === 'register' ? 'Creating account...' : 'Signing in...');
    try {
      if (state.mode === 'register') {
        await api('/auth/register', { method: 'POST', body: { username, password } });
      }
      const token = await api('/auth/login', { method: 'POST', body: { username, password } });
      state.token = token.access_token;
      state.username = username;
      ui.password.value = '';
      showItems();
      await loadItems();
      toast(state.mode === 'register' ? 'Account created. You are signed in.' : 'Signed in.');
    } catch (err) {
      showError(ui.authError, err.message);
    } finally {
      setBusy(ui.authSubmit, false);
    }
  }

  async function onItemSubmit(event) {
    event.preventDefault();
    showError(ui.itemError, '');
    const title = ui.itemTitle.value.trim();
    const description = ui.itemDesc.value.trim();
    if (!title) {
      showError(ui.itemError, 'Please enter a title.');
      return;
    }
    setBusy(ui.itemSubmit, true, 'Adding...');
    try {
      const created = await api('/items', { method: 'POST', body: { title, description } });
      state.items.push(created);
      ui.itemTitle.value = '';
      ui.itemDesc.value = '';
      renderItems();
      toast('Item added.');
      ui.itemTitle.focus();
    } catch (err) {
      showError(ui.itemError, err.message);
    } finally {
      setBusy(ui.itemSubmit, false);
    }
  }

  async function onListClick(event) {
    const button = event.target.closest('button[data-action]');
    if (!button) return;
    const id = Number(button.dataset.id);
    switch (button.dataset.action) {
      case 'edit':
        state.editingId = id;
        state.confirmDeleteId = null;
        renderItems();
        document.getElementById(`edit-title-${id}`)?.focus();
        break;
      case 'cancel-edit':
        state.editingId = null;
        renderItems();
        break;
      case 'delete':
        state.confirmDeleteId = id;
        state.editingId = null;
        renderItems();
        break;
      case 'cancel-delete':
        state.confirmDeleteId = null;
        renderItems();
        break;
      case 'confirm-delete':
        setBusy(button, true, 'Deleting...');
        try {
          await api(`/items/${id}`, { method: 'DELETE' });
          state.items = state.items.filter((i) => i.id !== id);
          state.confirmDeleteId = null;
          renderItems();
          toast('Item deleted.');
        } catch (err) {
          setBusy(button, false);
          if (err.status !== 401) toast(err.message, 'error');
        }
        break;
      default:
    }
  }

  async function onListSubmit(event) {
    const form = event.target.closest('form[data-edit-form]');
    if (!form) return;
    event.preventDefault();
    const id = Number(form.dataset.editForm);
    const errorNode = form.querySelector('[data-edit-error]');
    const title = form.elements.title.value.trim();
    const description = form.elements.description.value.trim();
    showError(errorNode, '');
    if (!title) {
      showError(errorNode, 'Please enter a title.');
      return;
    }
    const submit = form.querySelector('button[type="submit"]');
    setBusy(submit, true, 'Saving...');
    try {
      const updated = await api(`/items/${id}`, { method: 'PUT', body: { title, description } });
      state.items = state.items.map((i) => (i.id === id ? updated : i));
      state.editingId = null;
      renderItems();
      toast('Item updated.');
    } catch (err) {
      setBusy(submit, false);
      showError(errorNode, err.message);
    }
  }

  // ---------- service status ----------

  async function probe(path) {
    try {
      const res = await fetch(path, { cache: 'no-store', credentials: 'same-origin' });
      return res.ok;
    } catch {
      return false;
    }
  }

  function paint(dotId, textId, ok, label) {
    $(dotId).className = ok ? 'dot ok' : 'dot bad';
    $(textId).textContent = `${label}: ${ok ? 'OK' : 'down'}`;
  }

  async function checkStatus() {
    const [health, ready] = await Promise.all([probe('/health'), probe('/ready')]);
    paint('dot-health', 'txt-health', health, 'API');
    paint('dot-ready', 'txt-ready', ready, 'Database');
  }

  // ---------- start ----------

  function init() {
    ui.tabLogin.addEventListener('click', () => setMode('login'));
    ui.tabRegister.addEventListener('click', () => setMode('register'));
    ui.authForm.addEventListener('submit', onAuthSubmit);
    ui.itemForm.addEventListener('submit', onItemSubmit);
    ui.list.addEventListener('click', onListClick);
    ui.list.addEventListener('submit', onListSubmit);
    ui.logout.addEventListener('click', () => signOut('Signed out.'));
    setMode('login');
    checkStatus();
    setInterval(checkStatus, 30000);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
