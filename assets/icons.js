const paths = {
  menu:"M3 5h18M3 12h18M3 19h18",
  search:"M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0ZM16 16l5 5",
  refresh:"M20 5v6h-6M20 11a8 8 0 1 0-.9 5",
  sun:"M17 12a5 5 0 1 1-10 0 5 5 0 0 1 10 0ZM12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.4 1.4m11.2 11.2L19 19M5 19l1.4-1.4M17.6 6.4 19 5",
  moon:"M21 14a9.2 9.2 0 0 1-11-11 9.2 9.2 0 1 0 11 11Z",
  home:"M3 10 12 3l9 7v11h-6v-7H9v7H3Z",
  videos:"M3 5h18v14H3zM10 9l5 3-5 3z",
  shorts:"M5 11a4 4 0 0 1 0-6l9-4a4 4 0 0 1 4 7l-3 1.5 4 2a4 4 0 0 1 0 7l-9 4a4 4 0 0 1-4-7l3-1.5ZM10.7 10l4 2-4 2z",
  playlists:"M3 5h16M3 10h16M3 15h8m4-2 6 4-6 4Z",
  posts:"M3 4h18v13H8l-5 4zM7 9h10M7 13h6",
  history:"M3 5v6h6M3 11a9 9 0 1 1 1.5 6M12 7v5l4 2",
  later:"M21.5 12a9.5 9.5 0 1 1-19 0 9.5 9.5 0 0 1 19 0ZM12 6v6l4 2",
  liked:"M7 10 12 3c1-1.8 4 0 3 3l-1 4h5q3 0 2 3l-2 6q-.5 2-3 2H7zM3 10h4v11H3z",
  play:"M6 3.5 20 12 6 20.5Z",pause:"M6 4h4v16H6zM14 4h4v16h-4z",
  share:"M3 19c1-9 6-11 11-11V3l8 8-8 8v-5c-5 0-8 1-11 5Z",
  code:"m7 7-5 5 5 5M17 7l5 5-5 5M14 4l-4 16",
  grid:"M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  list:"M3 4h6v6H3zM3 14h6v6H3zM13 5h8m-8 4h6m-6 6h8m-8 4h6",
  more:"M12 5v.1M12 12v.1M12 19v.1",close:"M5 5l14 14M19 5 5 19",
  download:"M12 3v12m-5-5 5 5 5-5M4 17v4h16v-4",
  full:"M4 9V4h5m6 0h5v5M4 15v5h5m6 0h5v-5",
  theater:"M2 5h20v14H2Z",volume:"M3 9h4l5-4v14l-5-4H3zm13 0q3 3 0 6m3-9q6 6 0 12",
  mute:"M3 9h4l5-4v14l-5-4H3zm13 1 5 5m0-5-5 5",
  next:"M5 5l11 7-11 7zM19 5v14",check:"M4 12l5 5L20 6",
  external:"M13 4h7v7m0-7L10 14M9 5H4v15h15v-5",
  bookmark:"M6 3h12v18l-6-4-6 4z"
};
function icon(name, fill = false) {
  return `<svg class="icon" aria-hidden="true" viewBox="0 0 24 24" fill="${fill ? 'currentColor' : 'none'}" stroke="currentColor" stroke-width="${name === 'more' ? 3.4 : 1.8}" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name]}"/></svg>`;
}
function setIcon(button, name, label, fill) {
  button.innerHTML = icon(name,fill);
  button.title = label;
  button.setAttribute("aria-label", label);
}
document.querySelectorAll("[data-icon]").forEach(el => el.innerHTML = icon(el.dataset.icon));
