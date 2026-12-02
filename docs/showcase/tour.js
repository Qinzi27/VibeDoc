const panels = [...document.querySelectorAll('article[id]')];
const choices = [...document.querySelectorAll('nav a')];
function selectScene() {
  const panel = panels.find(item => '#' + item.id === location.hash) || panels[0];
  for (const item of panels) item.hidden = item !== panel;
  for (const choice of choices) {
    if (choice.hash === '#' + panel.id) choice.setAttribute('aria-current', 'step');
    else choice.removeAttribute('aria-current');
  }
}
selectScene();
for (const choice of choices) {
  choice.addEventListener('click', event => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (location.hash !== choice.hash) history.pushState(null, '', choice.hash);
    selectScene();
  });
}
window.addEventListener('hashchange', selectScene);
window.addEventListener('popstate', selectScene);
