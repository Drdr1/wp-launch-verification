/* Lead Bridge form: saves partial entries as the visitor types, then the final one. */
(function () {
  'use strict';
  if (!window.LeadBridge) { return; }
  var root = window.LeadBridge.root.replace(/\/$/, '');

  function post(path, body) {
    return fetch(root + path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {}),
      credentials: 'omit',
      keepalive: true
    }).then(function (r) {
      return r.json().then(function (data) { return { status: r.status, data: data }; });
    });
  }

  document.querySelectorAll('form.lead-bridge-form').forEach(function (form) {
    var name = form.getAttribute('data-form');
    var status = form.querySelector('.lb-status');
    var token = null;      // promise of {token, issued, sig}
    var timer = null;
    var done = false;

    function getToken() {
      if (!token) {
        token = post('/start').then(function (r) {
          if (r.status !== 200) { token = null; throw new Error(r.data.error || 'start failed'); }
          return r.data;
        });
      }
      return token;
    }

    function values() {
      var out = { fields: {} };
      Array.prototype.forEach.call(form.elements, function (el) {
        if (!el.name) { return; }
        if (el.name === 'website_url') { out.website_url = el.value; return; }
        out.fields[el.name] = el.value;
      });
      return out;
    }

    function send(complete) {
      return getToken().then(function (t) {
        var v = values();
        return post('/entry', {
          token: t.token, issued: t.issued, sig: t.sig,
          form: name, complete: complete, page: window.location.href,
          fields: v.fields, website_url: v.website_url || ''
        });
      });
    }

    // Partial save: a moment after the visitor leaves a field.
    form.addEventListener('change', function () {
      if (done) { return; }
      clearTimeout(timer);
      timer = setTimeout(function () { send(false).catch(function () {}); }, 800);
    });
    form.addEventListener('focusin', function () { getToken().catch(function () {}); }, { once: true });

    form.addEventListener('submit', function (e) {
      e.preventDefault();
      if (done) { return; }
      clearTimeout(timer);
      form.querySelectorAll('.lb-error').forEach(function (n) { n.textContent = ''; });
      var button = form.querySelector('button[type=submit]');
      button.disabled = true;
      status.textContent = 'Sending…';
      send(true).then(function (r) {
        if (r.status === 200 && r.data.redirect) {
          done = true;
          window.location.assign(r.data.redirect);
          return;
        }
        button.disabled = false;
        status.textContent = r.data.error || 'Something went wrong. Please try again.';
        Object.keys(r.data.fields || {}).forEach(function (field) {
          var el = form.querySelector('#lb-' + name + '-' + field + '-error');
          if (el) { el.textContent = r.data.fields[field]; }
        });
      }).catch(function () {
        button.disabled = false;
        status.textContent = 'We could not reach the server. Please try again.';
      });
    });
  });
})();
