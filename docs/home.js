// raf 不触发的内嵌预览环境：跳过入场动画与过渡，避免卡在初始帧。
(function () {
  let alive = false;
  requestAnimationFrame(function () { alive = true; });
  setTimeout(function () { if (!alive) document.documentElement.classList.add('no-motion'); }, 300);
})();

// 标记 JS 可用，theme.css 仅在该标志下启用滚动显现的初始隐藏。
document.documentElement.classList.add('has-js');

// English links in the README use the original off/rule/on values.
// The two radio groups show the same choice at different points in the story.
const comparison = document.getElementById('comparison');
const modes = document.querySelectorAll('.modes');
const publicStates = { none: 'off', rule: 'rule', full: 'on' };

function syncDecision(mode) {
  for (const group of modes) {
    group.querySelector(`input[value="${mode}"]`).checked = true;
  }
  for (const result of document.querySelectorAll('[data-mode]')) {
    result.hidden = result.dataset.mode !== mode;
  }
}

for (const group of modes) {
  group.addEventListener('change', event => {
    const mode = event.target.value;
    syncDecision(mode);
    if (comparison && /^https?:$/.test(location.protocol)) {
      const url = new URL(location.href);
      url.searchParams.set('state', publicStates[mode]);
      history.replaceState(history.state, '', url);
    }
  });
}

window.addEventListener('pageshow', () => {
  const requested = new URLSearchParams(location.search).get('state');
  const linkedMode = comparison && Object.keys(publicStates).find(mode => publicStates[mode] === requested);
  syncDecision(linkedMode || document.querySelector('input[name="memory"]:checked').value);
});

// 每段只在首次进入视口时播放一次，快速滚动和锚点跳转都不等待动画。
if (/[?&]calm=1(?:&|$)/.test(location.search)) {
  document.documentElement.classList.add('calm');
  document.querySelectorAll('.reveal').forEach(el => { el.classList.add('arrived'); el.style.transition = 'none'; });
} else if ('IntersectionObserver' in window) {
  const observer = new IntersectionObserver(entries => {
    for (const entry of entries) {
      if (entry.isIntersecting) {
        entry.target.classList.add('arrived');
        observer.unobserve(entry.target);
      }
    }
  }, { threshold: 0.15 });
  for (const section of document.querySelectorAll('.reveal')) {
    observer.observe(section);
  }
  // 安全网：观察者极端情况下未触发，确保内容不被隐藏。
  window.addEventListener('load', () => {
    setTimeout(() => {
      document.querySelectorAll('.reveal:not(.arrived)').forEach(el => { el.classList.add('arrived'); el.style.transition = 'none'; });
    }, 1200);
  });
} else {
  document.querySelectorAll('.reveal').forEach(el => { el.classList.add('arrived'); el.style.transition = 'none'; });
}
