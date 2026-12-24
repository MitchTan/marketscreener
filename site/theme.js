"use strict";
/* Day or night colours. Loaded in the head so the page never flashes the wrong ones.
   Auto follows this device's clock: night from 7pm to 7am. */
const THEMES = ["auto", "day", "night"];
const ICONS = {
  day: "M12 7a5 5 0 1 0 0 10a5 5 0 0 0 0-10M12 1v3M12 20v3M1 12h3M20 12h3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1",
  night: "M20.5 14.5A9 9 0 0 1 9.5 3.5A9 9 0 1 0 20.5 14.5Z",
};
function themeChoice() {
  const saved = localStorage.getItem("theme");
  return THEMES.includes(saved) ? saved : "auto";
}
function applyTheme() {
  const choice = themeChoice(), hour = new Date().getHours();
  const shown = choice === "auto" ? (hour >= 19 || hour < 7 ? "night" : "day") : choice;
  document.documentElement.dataset.theme = shown;
  document.querySelector('meta[name="theme-color"]').content = shown === "night" ? "#141617" : "#ffffff";
  const button = document.getElementById("theme");
  if (!button) return;
  button.querySelector("path").setAttribute("d", ICONS[shown]);
  button.querySelector("span").textContent = choice[0].toUpperCase() + choice.slice(1);
  button.setAttribute("aria-label", `Colours: ${choice}. Tap to change.`);
}
applyTheme();
document.addEventListener("DOMContentLoaded", () => {
  applyTheme();
  document.getElementById("theme").addEventListener("click", () => {
    localStorage.setItem("theme", THEMES[(THEMES.indexOf(themeChoice()) + 1) % THEMES.length]);
    applyTheme();
  });
});
document.addEventListener("visibilitychange", applyTheme);
setInterval(applyTheme, 60000);
