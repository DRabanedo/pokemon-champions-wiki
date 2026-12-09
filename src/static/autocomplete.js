/* Shared autocomplete dropdown — requires .ac-dropdown CSS in style.css */
(function (global) {
  var _cache = {};
  var _dd = null;
  var _activeInput = null;
  var _activeIdx = -1;
  var _currentNames = [];
  var _suppressNext = false;

  function _getDD() {
    if (!_dd) {
      _dd = document.createElement('ul');
      _dd.className = 'ac-dropdown';
      _dd.style.display = 'none';
      document.body.appendChild(_dd);
    }
    return _dd;
  }

  function _pos(input) {
    var r = input.getBoundingClientRect();
    var dd = _getDD();
    dd.style.left  = r.left + 'px';
    dd.style.top   = (r.bottom + 2) + 'px';
    dd.style.width = r.width + 'px';
  }

  function _hide() {
    if (_dd) _dd.style.display = 'none';
    _activeIdx = -1; _currentNames = []; _activeInput = null;
  }

  function _setActive(idx) {
    var items = _dd ? _dd.querySelectorAll('li') : [];
    Array.from(items).forEach(function (el) { el.classList.remove('ac-active'); });
    if (idx >= 0 && idx < items.length) {
      items[idx].classList.add('ac-active');
      items[idx].scrollIntoView({ block: 'nearest' });
    }
    _activeIdx = idx;
  }

  function _esc(s) {
    return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }

  function _show(input, names) {
    var dd = _getDD();
    _pos(input);
    _activeInput = input;
    _activeIdx = -1;
    _currentNames = names.map(function (e) { return e.label; });
    dd.innerHTML = '';
    var q = input.value.trim();
    names.forEach(function (entry) {
      var name = entry.label;
      var li = document.createElement('li');
      li.innerHTML = '<strong>' + _esc(name.substring(0, q.length)) + '</strong>' + _esc(name.substring(q.length));
      li.addEventListener('mousedown', function (e) {
        e.preventDefault();
        input.value = name;
        _suppressNext = true;
        _hide();
        input.dispatchEvent(new Event('input',  { bubbles: true }));
        input.dispatchEvent(new Event('change', { bubbles: true }));
      });
      dd.appendChild(li);
    });
    dd.style.display = names.length ? 'block' : 'none';
  }

  function load(cat, cb) {
    cb = cb || function () {};
    if (_cache[cat]) { cb(_cache[cat]); return; }
    fetch('/api/names/' + cat)
      .then(function (r) { return r.json(); })
      .then(function (ns) {
        /* API: [{value: english slug/name, label: localized name}] (older shape: plain strings) */
        _cache[cat] = ns.map(function (e) { return typeof e === 'string' ? { value: e, label: e } : e; });
        cb(_cache[cat]);
      });
  }

  function _filter(cat, q, cb) {
    load(cat, function (names) {
      var ql = q.toLowerCase();
      function fold(t) { return t.toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, ''); }
      var qf = fold(q);
      /* match the localized label (accent-insensitive) or the English value */
      cb(names.filter(function (n) {
        return fold(n.label).startsWith(qf) || n.value.toLowerCase().startsWith(ql);
      }).slice(0, 28));
    });
  }

  /* Attach autocomplete to a single input for the given category */
  function init(input, cat) {
    input.removeAttribute('list');
    input.setAttribute('autocomplete', 'off');
    input.addEventListener('input', function () {
      if (_suppressNext) { _suppressNext = false; return; }
      var q = input.value.trim();
      if (!q) { _hide(); return; }
      _filter(cat, q, function (filtered) { _show(input, filtered); });
    });
    input.addEventListener('keydown', function (e) {
      if (!_dd || _dd.style.display === 'none') return;
      var items = _dd.querySelectorAll('li');
      if (e.key === 'ArrowDown') {
        e.preventDefault(); _setActive(Math.min(_activeIdx + 1, items.length - 1));
      } else if (e.key === 'ArrowUp') {
        e.preventDefault(); _setActive(Math.max(_activeIdx - 1, 0));
      } else if (e.key === 'Enter' && _activeIdx >= 0) {
        e.preventDefault();
        input.value = _currentNames[_activeIdx];
        _suppressNext = true;
        _hide();
        input.dispatchEvent(new Event('input',  { bubbles: true }));
        input.dispatchEvent(new Event('change', { bubbles: true }));
      } else if (e.key === 'Escape') { _hide(); }
    });
    input.addEventListener('blur',  function () { setTimeout(_hide, 150); });
    input.addEventListener('focus', function () {
      var q = input.value.trim();
      if (q) _filter(cat, q, function (f) { if (f.length) _show(input, f); });
    });
  }

  document.addEventListener('click', function (e) {
    if (_dd && !_dd.contains(e.target) && e.target !== _activeInput) _hide();
  });
  document.addEventListener('scroll', _hide, true);

  global.AC = { init: init, load: load };
})(window);
