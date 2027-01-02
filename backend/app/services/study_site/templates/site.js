(function () {
  'use strict';

  function renderMath() {
    var nodes = document.querySelectorAll('[data-math-tex]');
    if (!window.katex) return;
    for (var i = 0; i < nodes.length; i += 1) {
      var node = nodes[i];
      if (node.getAttribute('data-rendered') === '1') continue;
      var tex = node.getAttribute('data-math-tex') || '';
      if (!tex) continue;
      try {
        window.katex.render(tex, node, {
          displayMode: node.getAttribute('data-display') === '1',
          throwOnError: false,
          strict: 'ignore',
          trust: false,
        });
        node.setAttribute('data-rendered', '1');
      } catch (error) {
        node.classList.add('math-failed');
      }
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', renderMath);
  } else {
    renderMath();
  }
})();
