// The standalone page keeps its own defaults. Pages can update just the
// adjacent picture file without replacing the player or re-uploading media.
const channelIcon = document.querySelector('link[rel="icon"]');
const defaultAvatar = channelIcon.href;
function channelAvatar() {
  return `<img class="avatar" data-channel src="${escapeHtml(channelIcon.href)}" alt="">`;
}

function applyChannelArt(config) {
  if (config?.version !== 1 || !config.images) return;
  const root = document.documentElement;
  const percent = n => Number.isFinite(n) ? Math.max(0, Math.min(100, n)) : 50;
  for (const key of ["banner","avatar","home","watch"]) {
    const picture = config.images[key];
    const src = picture?.src;
    const valid = typeof src === "string" && /^data:image\/webp;base64,[a-zA-Z0-9+/]+=*$/.test(src);
    const position = `--${key}-position`, image = `--${key}-image`;
    if (valid) {
      root.style.setProperty(position, `${percent(picture.x)}% ${percent(picture.y)}%`);
      if (key !== "avatar") root.style.setProperty(image, `url("${src}")`);
    } else {
      root.style.removeProperty(position);
      root.style.removeProperty(image);
    }
    if (key === "avatar") {
      channelIcon.href = valid ? src : defaultAvatar;
      document.querySelectorAll("img[data-channel]").forEach(img => img.src = channelIcon.href);
    } else root.classList.toggle("has-"+key, valid);
  }
}

applyChannelArt(JSON.parse(document.getElementById("local-art").textContent));
if (location.protocol === "https:" || location.protocol === "http:") {
  const pictures = location.origin === new URL(profile.site, location.href).origin &&
    profile.site !== profile.pages ? profile.pages+"channel-art.json" : "./channel-art.json";
  fetch(pictures, {cache:"no-cache"})
    .then(response => response.ok ? response.json() : null)
    .then(applyChannelArt)
    .catch(() => {}); // The bundled version still works offline.
}
