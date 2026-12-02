const search = document.querySelector("#query");
const appFilter = document.querySelector("#app-filter");
const cards = [...document.querySelectorAll(".scene-card")];
const groups = [...document.querySelectorAll(".app-group")];
const count = document.querySelector("#visible-count");
const params = new URL(location.href).searchParams;
search.value = params.get("q") || "";
appFilter.value = params.get("app") || "";
function filter() {
  const words = search.value.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
  let visible = 0;
  for (const card of cards) {
    const text = card.textContent.toLocaleLowerCase();
    card.hidden = Boolean(appFilter.value && card.dataset.app !== appFilter.value) ||
      words.some(word => !text.includes(word));
    if (!card.hidden) visible++;
  }
  for (const group of groups) {
    group.hidden = !group.querySelector(".scene-card:not([hidden])");
  }
  count.textContent = visible ? `${visible} 个场景` : "没有匹配场景";
}
search.addEventListener("input", filter);
appFilter.addEventListener("change", filter);
filter();
