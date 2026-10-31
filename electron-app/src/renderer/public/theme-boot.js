// Runs before the first paint in every window, so a saved pair never flashes the
// default. It only applies what lib/themeStore.js saved; all the maths lives there.
try {
  var saved = JSON.parse(localStorage.getItem('ui_theme_pair'))
  if (saved && saved.vars) {
    var root = document.documentElement
    Object.keys(saved.vars).forEach(function (name) {
      root.style.setProperty(name, saved.vars[name])
    })
    root.dataset.scheme = saved.scheme
  }
} catch {
  // Storage can be unavailable or hold junk. theme.css has the default pair.
}
