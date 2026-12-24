// Each tab starts as a working fragment link. Without JS all figures stay visible.
(() => {
  const gallery = document.querySelector(".gallery");
  const menu = gallery.querySelector(".shot-links");
  const tabs = Array.from(menu.querySelectorAll("a"));
  const panels = tabs.map(tab => document.getElementById(tab.hash.slice(1)));
  const controls = gallery.querySelector(".shot-controls");
  const [previous, next] = controls.querySelectorAll("button");
  const count = controls.querySelector("span");
  const locale = document.getElementById("locale");
  let current = 0;

  function select(index, updateHash = true) {
    current = (index + tabs.length) % tabs.length;
    tabs.forEach((tab, i) => {
      tab.tabIndex = i === current ? 0 : -1;
      tab.setAttribute("aria-selected", String(i === current));
      panels[i].hidden = i !== current;
    });
    count.textContent = (current + 1) + " / " + tabs.length;
    if (updateHash) history.replaceState(null, "", tabs[current].hash);
    locale.hash = location.hash;
  }

  function followFragment() {
    const index = tabs.findIndex(tab => tab.hash === location.hash);
    if (index >= 0) select(index, false);
    else locale.hash = location.hash;
  }

  menu.setAttribute("role", "tablist");
  tabs.forEach((tab, i) => {
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-controls", panels[i].id);
    panels[i].setAttribute("role", "tabpanel");
    panels[i].setAttribute("aria-labelledby", tab.id);
    tab.addEventListener("click", event => {
      if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
      event.preventDefault();
      select(i);
    });
    tab.addEventListener("keydown", event => {
      if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
      const positions = { ArrowLeft: i - 1, ArrowRight: i + 1, Home: 0, End: tabs.length - 1, " ": i };
      if (!Object.hasOwn(positions, event.key)) return;
      event.preventDefault();
      select(positions[event.key]);
      tabs[current].focus();
    });
  });
  previous.addEventListener("click", () => select(current - 1));
  next.addEventListener("click", () => select(current + 1));
  window.addEventListener("hashchange", followFragment);
  select(0, false);
  followFragment();
  controls.hidden = false;
})();
