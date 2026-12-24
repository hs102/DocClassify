"use strict";
// Loaded before the page is drawn, so the chosen theme does not flash. Without a choice it is the blue one.
try {
  const theme = localStorage.getItem("theme");
  if (["light", "dark", "system"].includes(theme)) document.documentElement.dataset.theme = theme;
} catch { /* storage is blocked */ }
