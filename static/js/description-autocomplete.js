/* PH2.7A: one optional autocomplete for manual, recurring and receipt editors. */
(() => {
    'use strict';
    const selector = '[data-description-autocomplete]';
    const endpoint = '/api/finance/transactions/description-suggestions';
    let active = null, serial = 0;
    const attached = new WeakMap();
    function visible(input) {
        return input.isConnected && !input.disabled && !input.readOnly && input.getClientRects().length > 0;
    }
    function clear(state) {
        if (!state) return;
        state.generation++;
        clearTimeout(state.timer);
        state.timer = null;
        if (state.controller) state.controller.abort();
        state.controller = null;
        state.options = [];
        state.index = -1;
        state.list.replaceChildren();
        state.list.hidden = true;
        state.status.textContent = '';
        state.input.setAttribute('aria-expanded', 'false');
        state.input.removeAttribute('aria-activedescendant');
        state.input.removeAttribute('aria-busy');
    }
    function close() { if (active) active.composing = false; clear(active); active = null; }
    function attach(input) {
        let state = attached.get(input);
        if (state) return state;
        const list = document.createElement('div');
        list.id = `ds-desc-options-${++serial}`;
        list.className = 'ds-desc-options';
        list.setAttribute('role', 'listbox');
        list.setAttribute('aria-label', 'Previous transaction descriptions');
        list.hidden = true;
        const status = document.createElement('div');
        status.className = 'ds-desc-status';
        status.setAttribute('role', 'status');
        status.setAttribute('aria-live', 'polite');
        input.setAttribute('role', 'combobox');
        input.setAttribute('aria-autocomplete', 'list');
        input.setAttribute('aria-controls', list.id);
        input.setAttribute('aria-expanded', 'false');
        input.setAttribute('autocomplete', 'off');
        input.after(list, status);
        state = {input, list, status, generation: 0, timer: null, controller: null, options: [], index: -1, composing: false};
        attached.set(input, state);
        return state;
    }
    function highlight(state, i) {
        state.index = i;
        [...state.list.children].forEach((node, n) => node.setAttribute('aria-selected', String(n === i)));
        const node = state.list.children[i];
        if (node) {
            state.input.setAttribute('aria-activedescendant', node.id);
            node.scrollIntoView({block: 'nearest'});
        } else state.input.removeAttribute('aria-activedescendant');
    }
    function choose(state, index) {
        if (active !== state || !visible(state.input) || !state.options[index]) return;
        // No input/change/submit event: existing save handlers read the value on explicit submit.
        state.input.value = state.options[index];
        close();
    }
    function show(state, values) {
        state.options = values;
        state.index = -1;
        state.list.replaceChildren();
        values.forEach((value, i) => {
            const node = document.createElement('div');
            node.id = `${state.list.id}-${i}`;
            node.className = 'ds-desc-option';
            node.setAttribute('role', 'option');
            node.setAttribute('aria-selected', 'false');
            node.textContent = value; // Never interpret user history as HTML.
            node.addEventListener('pointerdown', e => {
                // Retain combobox focus while clicking. Touch panning is still handled by CSS.
                if (e.isPrimary !== false && e.button === 0) e.preventDefault();
            });
            node.addEventListener('click', () => choose(state, i));
            state.list.append(node);
        });
        state.list.hidden = values.length === 0;
        state.input.setAttribute('aria-expanded', String(values.length > 0));
        state.status.textContent = values.length ? `${values.length} suggestion${values.length === 1 ? '' : 's'}. Use arrow keys to select.` : 'No matching descriptions. Enter your own.';
    }
    function schedule(input, immediate = false) {
        if (!visible(input) || document.activeElement !== input) return;
        const state = attach(input);
        if (active !== state) close();
        active = state;
        clear(state);
        const raw = input.value;
        const q = raw.trim();
        const length = Array.from(q).length;
        if (state.composing || length === 1 || length > 255 || q.includes('\0')) return;
        const generation = state.generation;
        const valid = () => active === state && state.generation === generation &&
            state.input.value === raw && document.activeElement === input && visible(input);
        state.timer = setTimeout(async () => {
            state.timer = null;
            if (!valid()) return;
            const controller = new AbortController();
            state.controller = controller;
            state.status.textContent = 'Looking up descriptions…';
            input.setAttribute('aria-busy', 'true');
            const timeout = setTimeout(() => controller.abort(), 10000);
            try {
                const request = () => fetch(endpoint, {
                    method: 'POST', credentials: 'same-origin', cache: 'no-store', redirect: 'error',
                    headers: {'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest'},
                    body: JSON.stringify({query: q, limit: q ? 10 : 8}), signal: controller.signal
                });
                let response = await request();
                // Reuse the existing shared refresh flow, not API.req (which replaces the abort signal).
                if (response.status === 401 && valid() && !controller.signal.aborted &&
                    typeof API !== 'undefined' && await API.refreshSession() && valid() && !controller.signal.aborted) {
                    response = await request();
                }
                if (!response.ok) throw new Error('Suggestion request failed');
                const data = await response.json();
                if (!valid() || controller.signal.aborted) return;
                if (!Array.isArray(data.suggestions)) throw new Error('Invalid suggestion response');
                const values = data.suggestions.filter(v => typeof v === 'string' && v.trim() && Array.from(v).length <= 255).slice(0, q ? 10 : 8);
                show(state, values);
            } catch (_) {
                if (valid()) state.status.textContent = 'Suggestions unavailable. You can still enter your own description.';
            } finally {
                clearTimeout(timeout);
                if (valid()) {
                    state.controller = null;
                    input.removeAttribute('aria-busy');
                    if (controller.signal.aborted) state.status.textContent = 'Suggestions unavailable. You can still enter your own description.';
                }
            }
        }, immediate ? 0 : 250);
    }
    function editor(target) { return target && target.matches && target.matches(selector); }
    document.addEventListener('focusin', e => {
        if (editor(e.target)) schedule(e.target, true);
        else if (active && !active.list.contains(e.target)) close();
    });
    document.addEventListener('focusout', e => { if (active && active.input === e.target) close(); });
    document.addEventListener('input', e => { if (editor(e.target) && !e.isComposing) schedule(e.target); });
    document.addEventListener('compositionstart', e => {
        if (editor(e.target)) { const state = attach(e.target); state.composing = true; clear(state); }
    });
    document.addEventListener('compositionend', e => {
        if (editor(e.target)) { attach(e.target).composing = false; schedule(e.target); }
    });
    document.addEventListener('keydown', e => {
        const state = active;
        if (!state || e.target !== state.input || e.isComposing || state.composing) return;
        if (e.key === 'Escape' && (state.options.length || state.status.textContent || state.controller || state.timer !== null)) {
            e.preventDefault(); e.stopPropagation(); close(); return;
        }
        if (e.key === 'Tab') { close(); return; }
        if (!state.options.length) return;
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
            e.preventDefault();
            const n = state.options.length;
            highlight(state, state.index < 0 ? (e.key === 'ArrowDown' ? 0 : n - 1) : (state.index + (e.key === 'ArrowDown' ? 1 : -1) + n) % n);
        } else if (e.key === 'Enter' && state.index >= 0) {
            e.preventDefault(); e.stopPropagation(); choose(state, state.index);
        }
    }, true);
    document.addEventListener('pointerdown', e => {
        if (active && e.target !== active.input && !active.list.contains(e.target)) close();
    }, true);
    // Explicit lifecycle calls cover modal resets and staged receipt replacement.
    function initialize(root = document) { root.querySelectorAll(selector).forEach(attach); }
    window.DhanSutraDescriptionAutocomplete = {close, initialize};
    initialize();
})();
