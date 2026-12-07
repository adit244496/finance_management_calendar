// Applies the saved theme (light / dark / dim) before the first paint (external file: CSP forbids inline scripts).
// Dim = data-theme="dark" + data-tone="dim". Anything else (nothing saved, or the old "system") is Light.
(function () {
  try {
    var t = localStorage.getItem('fm_theme')
    var root = document.documentElement
    root.dataset.theme = t === 'dark' || t === 'dim' ? 'dark' : 'light'
    if (t === 'dim') root.dataset.tone = 'dim'
  } catch (e) { document.documentElement.dataset.theme = 'light' }
})()
