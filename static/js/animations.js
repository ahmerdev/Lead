/* LeadRadar AI: shared page animations (see static/css/animations.css).
   Order of events, so nothing flickers:
     1. while the page loader is still covering the screen, the blocks are put in their hidden start state,
     2. when the loader is gone, the blocks that are on screen fade up one after another,
     3. blocks further down fade up when you scroll to them.
   Safe by design: a timer shows everything if anything goes wrong, and nothing runs when the visitor prefers reduced motion. */
(function () {
    'use strict';
    var doc = document, html = doc.documentElement;
    try { if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) { return; } } catch (e) {}
    if (html.getAttribute('data-an') === '1') { return; }
    html.setAttribute('data-an', '1');

    var hasIO = 'IntersectionObserver' in window;
    var blocks = [];     // hidden blocks
    var bars = [];       // progress bars waiting to fill
    var counters = [];   // numbers waiting to count up
    var rowsEls = [];    // table rows waiting for their slide in
    var live = false;    // true once the loader is gone and the show may start
    var io = null, barIO = null, numIO = null;

    function kids(node) {
        var out = [], i, c;
        if (!node) { return out; }
        for (i = 0; i < node.children.length; i++) {
            c = node.children[i];
            if (/^(SCRIPT|STYLE|TEMPLATE|LINK|NOSCRIPT)$/.test(c.tagName)) { continue; }
            if (c.hasAttribute('hidden') || c.id === 'lr-loader' || c.id === 'lr-progress') { continue; }
            out.push(c);
        }
        return out;
    }

    /* The page content: step into single wrapper divs until we reach the real sections. */
    function contentRoot() {
        var node = doc.getElementById('app-main') || doc.querySelector('main') || doc.body, i, k;
        for (i = 0; i < 3; i++) {
            k = kids(node);
            if (k.length === 1 && k[0].tagName === 'DIV') { node = k[0]; } else { break; }
        }
        return node;
    }

    function collectTargets(root) {
        var targets = [], sections = kids(root).slice(0, 16);
        sections.forEach(function (s) {
            var cls = (s.getAttribute('class') || ''), c = kids(s);
            if (s.hasAttribute('data-stagger') || (/\bgrid\b/.test(cls) && c.length > 1 && c.length <= 24)) {
                c.forEach(function (x) { targets.push(x); });
            } else {
                targets.push(s);
            }
        });
        return targets;
    }

    /* ---- blocks ---- */
    function cleanup(el) {
        var finished = false;
        function done(ev) {
            if (finished || (ev && ev.target !== el)) { return; }
            finished = true;
            el.classList.remove('an-pre', 'an-in', 'an-flat');
            el.style.removeProperty('--an-d');
            el.removeEventListener('transitionend', done);
        }
        el.addEventListener('transitionend', done);
        setTimeout(done, 1800);
    }

    function revealBatch(entries, observer) {
        var shown = 0;
        entries.forEach(function (en) {
            if (!en.isIntersecting) { return; }
            var el = en.target;
            observer.unobserve(el);
            el.style.setProperty('--an-d', Math.min(shown, 7) * 70 + 'ms');
            shown++;
            // two frames so the browser registers the hidden state first
            requestAnimationFrame(function () { requestAnimationFrame(function () { el.classList.add('an-in'); cleanup(el); }); });
        });
    }

    function hideBlocks(targets) {
        var vh = window.innerHeight || 800;
        targets.forEach(function (el) {
            el.classList.add('an-pre');
            if (el.offsetHeight > vh * 1.2) { el.classList.add('an-flat'); }
            blocks.push(el);
        });
    }

    /* ---- table rows ---- */
    function prepareRows(root) {
        var rows = root.querySelectorAll('tbody tr'), n = Math.min(rows.length, 12), i;
        for (i = 0; i < n; i++) { rowsEls.push(rows[i]); }
    }
    function playRows() {
        rowsEls.forEach(function (r, i) {
            r.style.setProperty('--an-d', (180 + i * 30) + 'ms');
            r.classList.add('an-row');
            setTimeout(function () { r.classList.remove('an-row'); r.style.removeProperty('--an-d'); }, 1200);
        });
        rowsEls = [];
    }

    /* ---- count-up numbers: only the big stat numbers, never table cells ---- */
    var NUM = /^(\D{0,3})(\d[\d,]*)(\.\d+)?(\D{0,8})$/;
    var BIG = /\btext-(2xl|3xl|4xl|5xl|6xl)\b/;
    function prepareCounters(root) {
        var els = root.querySelectorAll('.tabular-nums, [data-count]'), i, el, txt, m, val, cls;
        for (i = 0; i < els.length && counters.length < 30; i++) {
            el = els[i];
            cls = el.getAttribute('class') || '';
            if (el.children.length || el.getAttribute('data-an-count') || el.closest('table')) { continue; }
            if (!el.hasAttribute('data-count') && !BIG.test(cls)) { continue; }
            txt = (el.textContent || '').trim();
            if (!txt || txt.length > 16) { continue; }
            m = NUM.exec(txt);
            if (!m) { continue; }
            val = parseFloat((m[2] + (m[3] || '')).replace(/,/g, ''));
            if (!isFinite(val) || val <= 0 || val > 1e9) { continue; }
            if (!m[1] && !m[4] && m[2].indexOf(',') < 0 && !m[3] && val >= 1990 && val <= 2100) { continue; }   // looks like a year
            el.setAttribute('data-an-count', '1');
            el._an = { pre: m[1], suf: m[4], val: val, comma: m[2].indexOf(',') > -1, dec: m[3] ? m[3].length - 1 : 0, text: txt, done: false };
            el.textContent = fmt(el._an, 0);       // starts at 0 while still hidden, so there is no visible jump
            counters.push(el);
        }
    }
    function fmt(c, v) {
        var s = c.dec ? v.toFixed(c.dec) : String(Math.round(v));
        if (c.comma) { s = s.replace(/\B(?=(\d{3})+(?!\d))/g, ','); }
        return c.pre + s + c.suf;
    }
    function count(el) {
        var c = el._an, start = null, dur = 900;
        if (!c || c.done) { return; }
        c.done = true;
        function step(ts) {
            if (start === null) { start = ts; }
            var p = Math.min((ts - start) / dur, 1), e = 1 - Math.pow(1 - p, 3);
            el.textContent = p < 1 ? fmt(c, c.val * e) : c.text;
            if (p < 1) { requestAnimationFrame(step); }
        }
        requestAnimationFrame(step);
    }

    /* ---- progress bars fill from 0 ---- */
    function prepareBars(root) {
        var els = root.querySelectorAll('[style*="width"]'), i, el, w, parent;
        for (i = 0; i < els.length && bars.length < 40; i++) {
            el = els[i];
            w = el.style.width;
            parent = el.parentElement;
            if (!w || w.charAt(w.length - 1) !== '%' || !parent) { continue; }
            if (!/rounded-full|overflow-hidden/.test(parent.getAttribute('class') || '')) { continue; }
            if (el.children.length > 2) { continue; }
            bars.push({ el: el, target: w });
            el.style.width = '0%';
        }
    }
    function fillBar(el) {
        bars = bars.filter(function (b) {
            if (b.el !== el) { return true; }
            el.style.transition = 'width 1s cubic-bezier(.22,.8,.24,1)';
            requestAnimationFrame(function () { requestAnimationFrame(function () { el.style.width = b.target; }); });
            return false;
        });
    }

    /* ---- sidebar entrance, once per browser session ---- */
    function setupSidebar() {
        var items = doc.querySelectorAll('#app-sidebar .sb-item'), i, seen = false;
        try { seen = sessionStorage.getItem('an_sidebar') === '1'; sessionStorage.setItem('an_sidebar', '1'); } catch (e) {}
        if (seen) { return; }
        for (i = 0; i < items.length && i < 24; i++) {
            items[i].classList.add('an-nav');
            items[i].style.setProperty('--an-d', (80 + i * 30) + 'ms');
            (function (el) { setTimeout(function () { el.classList.remove('an-nav'); el.style.removeProperty('--an-d'); }, 1800); })(items[i]);
        }
    }

    /* ---- show everything right now (safety net, or no IntersectionObserver) ---- */
    function revealAll() {
        live = true;
        blocks.forEach(function (el) { el.classList.add('an-in'); cleanup(el); });
        blocks = [];
        bars.forEach(function (b) { b.el.style.transition = 'none'; b.el.style.width = b.target; });
        bars = [];
        counters.forEach(function (el) { if (el._an && !el._an.done) { el._an.done = true; el.textContent = el._an.text; } });
        counters = [];
        rowsEls = [];
    }

    /* ---- the show starts once the loader is gone ---- */
    function play() {
        if (live) { return; }
        live = true;
        if (!hasIO) { revealAll(); return; }
        io = new IntersectionObserver(revealBatch, { threshold: 0, rootMargin: '0px 0px -4% 0px' });
        blocks.forEach(function (el) { io.observe(el); });
        numIO = new IntersectionObserver(function (entries, ob) {
            entries.forEach(function (en) { if (en.isIntersecting) { ob.unobserve(en.target); setTimeout(function () { count(en.target); }, 150); } });
        }, { threshold: 0.3 });
        counters.forEach(function (el) { numIO.observe(el); });
        barIO = new IntersectionObserver(function (entries, ob) {
            entries.forEach(function (en) { if (en.isIntersecting) { ob.unobserve(en.target); setTimeout(function () { fillBar(en.target); }, 200); } });
        }, { threshold: 0.3 });
        bars.forEach(function (b) { barIO.observe(b.el); });
        playRows();
    }

    function whenLoaderGone(fn) {
        if (!html.classList.contains('lr-booting')) { setTimeout(fn, 30); return; }
        var fired = false, mo;
        function go() { if (fired) { return; } fired = true; try { mo.disconnect(); } catch (e) {} setTimeout(fn, 60); }
        mo = new MutationObserver(function () { if (!html.classList.contains('lr-booting')) { go(); } });
        mo.observe(html, { attributes: true, attributeFilter: ['class'] });
        setTimeout(go, 6000);
    }

    function init() {
        html.classList.add('an-on');
        var root = contentRoot();
        try { setupSidebar(); } catch (e) {}
        try { hideBlocks(collectTargets(root)); } catch (e) { revealAll(); return; }
        try { prepareRows(root); } catch (e) {}
        try { prepareCounters(root); } catch (e) {}
        try { prepareBars(root); } catch (e) {}
        whenLoaderGone(play);
        setTimeout(revealAll, 9000);   // safety net: never leave anything hidden
    }

    if (doc.readyState === 'loading') { doc.addEventListener('DOMContentLoaded', init); } else { init(); }
})();
