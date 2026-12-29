const $ = selector => document.querySelector(selector);
const h = escapeHtml;
const params = () => new URLSearchParams(location.search);
const channel = h(MYTUBE_CONFIG.channel);
const labels = {home:"Home", videos:"Videos", shorts:"Shorts", playlists:"Playlists", posts:"Posts",
  history:"History", later:"Watch later", liked:"Liked videos"};
const state = {items:[], visible:[], active:null, section:"home", loading:false};
let player = null;
const playable = item => item.type === "video" || item.type === "short";
const byId = id => state.items.find(item => item.id === id);
const sortedByDate = (a,b) => Date.parse(b.createdAt) - Date.parse(a.createdAt);
const pageLink = section => section === "home" ? location.pathname : "?section=" + section;
const storagePrefix = `mytube:${MYTUBE_CONFIG.commentsRepo}:`;
// Import this channel's existing watch positions and drafts on upgrade.
if (profile.legacyReleases?.length) {
  try {
    for (const key of Object.keys(localStorage)) {
      const marker = ":" + MYTUBE_CONFIG.commentsRepo + ":";
      if (!/^[a-z]+tube:/i.test(key) || !key.includes(marker) || key.startsWith(storagePrefix)) continue;
      const next = storagePrefix + key.split(marker)[1];
      if (localStorage.getItem(next) === null) localStorage.setItem(next,localStorage.getItem(key));
    }
  } catch {}
}
function read(key, fallback) {
  try { return JSON.parse(localStorage.getItem(storagePrefix + key)) ?? fallback }
  catch { return fallback }
}
function save(key, value) {
  try { localStorage.setItem(storagePrefix + key, JSON.stringify(value)) }
  catch {
    if (!document.body.classList.contains("embedded")) toast("Browser storage is unavailable. Changes won’t be saved.");
  }
}
function relativeDate(value) {
  const seconds = (Date.now() - Date.parse(value))/1000;
  if (!Number.isFinite(seconds) || seconds < -86400) return formatDate(value);
  for (const [unit, length] of [["year",31536000],["month",2592000],["week",604800],["day",86400],["hour",3600],["minute",60]]) {
    const n = Math.floor(seconds/length);
    if (n >= 1) return `${n} ${unit}${n === 1 ? "" : "s"} ago`;
  }
  return "Just now";
}
let toastId;
function toast(message) {
  const el = $("#toast");
  el.textContent = message;
  el.hidden = false;
  clearTimeout(toastId);
  toastId = setTimeout(() => el.hidden = true, 2800);
}
function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  setMetaContent("themeColor", THEME_COLORS[theme]);
  const next = THEME_SEQUENCE[(THEME_SEQUENCE.indexOf(theme)+1)%3];
  setIcon($("#theme"), theme === "light" ? "sun" : "moon", `Switch to ${next} mode`, theme === "midnight");
  $("#theme").onclick = () => {
    try { localStorage.setItem(THEME_STORAGE_KEY, next) } catch {}
    applyTheme(next);
  };
  $(".utterances-frame")?.contentWindow?.postMessage({type:"set-theme",theme:commentTheme()}, "https://utteranc.es");
}
function drawRail() {
  $("#rail").innerHTML = Object.entries(labels).map(([key,label]) =>
    `${key === "history" ? "<hr><strong>You</strong>" : ""}
    <a ${activity.attributes(key,pageLink(key))} ${state.section === key && !state.active ? 'aria-current="page"' : ""}>
      ${icon(key, key === "home" && state.section === key && !state.active)}${label}
    </a>`).join("") + `<hr>
    <a ${activity.attributes("directory","https://tmt-nexus.github.io/")}>${icon("grid")}The MyTube Nexus</a>
    <a href="https://github.com/FIRECATCHER404/MyTube" target="_blank" rel="noopener noreferrer">${icon("code")}MyTube on GitHub</a>`;
}
function playlistItems(item) {
  return item.playlistItems.map(id => state.visible.find(x => x.id === id && playable(x))).filter(Boolean);
}
function queueLink(item, list) {
  const sort = params().get("sort");
  const order = list === "all" && ["oldest", "longest"].includes(sort) ? "&sort="+sort : "";
  return itemLink(item) + (list ? "&list=" + encodeURIComponent(list) : "") + order;
}
function thumb(item) {
  const list = item.type === "playlist" ? playlistItems(item) : null;
  const media = list ? list[0] : item;
  const track = media && read("history",{})[likeKey(media)];
  const duration = media?.totalDuration || track?.duration;
  const pct = track && duration ? Math.min(100,100*track.time/duration) : 0;
  return `<div class="thumb">
    ${icon(item.type === "playlist" ? "playlists" : "play", true)}
    ${media?.thumbnailUrl ? `<img loading="lazy" alt="" src="${h(media.thumbnailUrl)}">` : ""}
    ${list ? `<b>${icon("playlists")} ${list.length} videos</b>` : duration ? `<b>${formatTime(duration)}</b>` : ""}
    ${pct > 0 ? `<i style="width:${pct}%"></i>` : ""}
  </div>`;
}
function photoGrid(item,preview=false) {
  if (!item.images?.length) return "";
  const pictures = item.images.map((photo,index)=>{
    const label = photo.alt || "Photo "+(index+1)+" of "+item.images.length;
    const image = `<img loading="lazy" alt="${h(label)}" src="${h(photo.url)}">`;
    return preview ? image : `<button data-photo="${index}" aria-label="Expand ${h(label)}">${image}</button>`;
  });
  return `<div class="photos count-${item.images.length}">${pictures.join("")}</div>`;
}
function viewPhoto(index) {
  const photos = state.active?.images;
  if (!photos?.[index]) return;
  const dialog = $("#photoViewer");
  const show = step=>{
    index = (index+photos.length+step)%photos.length;
    const photo = photos[index];
    const image = dialog.querySelector("img");
    image.src = photo.url;
    image.alt = photo.alt || "Post photo "+(index+1);
    dialog.querySelector("p").textContent = (index+1)+" / "+photos.length+(photo.alt?"  "+photo.alt:"");
  };
  for (const button of dialog.querySelectorAll("[data-step]")) {
    button.hidden = photos.length===1;
    button.onclick = ()=>show(Number(button.dataset.step));
  }
  dialog.onkeydown = event=>{
    if (event.key==="ArrowRight" || event.key==="ArrowLeft") {
      event.preventDefault();
      show(event.key==="ArrowRight"?1:-1);
    }
  };
  dialog.onclick = event=>{ if (event.target===dialog || event.target.closest("[data-dismiss]")) dialog.close() };
  dialog.onclose = ()=>dialog.querySelector("img").removeAttribute("src");
  show(0);
  dialog.showModal();
}
function card(item,list = "") {
  const url = h(queueLink(item,list));
  if (item.type === "post") return `<a class="post-card" data-nav href="${url}">
    <div class="row">${channelAvatar()}<strong>${channel}</strong><span>${relativeDate(item.createdAt)}</span></div>
    <h3>${h(item.title)}</h3><p>${h(item.description)}</p>${photoGrid(item,true)}</a>`;
  return `<article class="card ${item.type}">
    <a data-nav href="${url}">${thumb(item)}
      <div class="card-info"><h3>${h(item.title)}</h3>
      <span title="${h(formatDate(item.createdAt))}">${item.type === "short" ? "Short · " : ""}${channel} · ${relativeDate(item.createdAt)}</span></div>
    </a>
    <button class="round more" data-more="${h(item.id)}" aria-label="More actions for ${h(item.title)}">${icon("more")}</button>
  </article>`;
}
function grid(items, list = "") {
  return `<div class="grid ${read("layout",profile.layout) === "list" ? "rows" : ""}">${items.map(item => card(item,list)).join("")}</div>`;
}
function playAll(items, list) {
  const first = items.find(playable);
  return first ? `<a class="primary" data-nav href="${h(queueLink(first,list))}&play=1">${icon("play",true)}Play all</a>` : "";
}
function channelHeader(items) {
  return `<div class="banner"></div><div class="channel row">
    ${channelAvatar()}<div><h1>${channel}</h1><span><strong>@${h(MYTUBE_CONFIG.owner)}</strong> · ${items.length} video${items.length===1?"":"s"}</span>${profile.description ? `<p class="bio">${h(profile.description)}</p>` : ""}</div>
    <div class="row push">${playAll(items,"all")}<button data-share="" aria-label="Share channel">${icon("share")}<span>Share</span></button></div>
  </div>`;
}
function library() {
  applyLibraryMeta();
  const section = state.section;
  const home = section === "home";
  const query = params().get("q")?.trim();
  const sort = params().get("sort") || "latest";
  const watched = read("history",{});
  const later = read("later",[]);
  const liked = readLikedKeys();
  let title = home ? "Videos" : labels[section];
  let items = state.visible.filter(item => {
    if (query) {
      const text = [item.title,item.description,item.id,...item.chapters.map(c=>c.title)].join(" ").toLowerCase();
      return query.toLowerCase().split(/\s+/).every(term => text.includes(term));
    }
    if (home) return playable(item);
    if (section === "later") return later.includes(likeKey(item));
    if (section === "history") return !!watched[likeKey(item)];
    if (section === "liked") return liked.has(likeKey(item));
    return item.type === SECTION_TYPES[section];
  });
  if (query) title = `Results for “${query}”`;
  if (section === "history") items.sort((a,b)=> watched[likeKey(b)].at-watched[likeKey(a)].at);
  else if (section === "later") items.sort((a,b)=> later.indexOf(likeKey(a))-later.indexOf(likeKey(b)));
  else if (sort === "oldest") items.reverse();
  else if (sort === "longest") items.sort((a,b)=> b.totalDuration-a.totalDuration);
  const sorts = {latest:"Latest",oldest:"Oldest"};
  if (items.some(playable)) sorts.longest = "Longest";
  const layout = read("layout",profile.layout);
  const empty = {history:"Videos you play will appear here.",later:"Use the menu on a video to save it here.",liked:"Videos you like will appear here."};
  const posts = state.visible.filter(x => x.type === "post");
  const shelves = home ? ["playlists","posts"].map(key => {
    const group = key === "posts" ? posts : state.visible.filter(i=>i.type === "playlist");
    return group.length ? `<div class="row shelf"><h2>${labels[key]}</h2><a data-nav class="push" href="${pageLink(key)}">View all</a></div>${grid(group.slice(0,3))}` : "";
  }).join("") : "";
  $("#content").innerHTML = `${home ? channelHeader(items) : ""}
    <div class="row heading"><h2>${h(title)}</h2>
      ${!items.length ? "" : `<div class="row sort">
        ${section === "history" ? '<button id="clearHistory">Clear history</button>' : section === "later" ? "" :
          Object.entries(sorts).map(([key,label])=>`<button data-sort="${key}" aria-pressed="${key === sort}">${label}</button>`).join("")}
      </div>
      <div class="row push layout">${["grid","list"].map(mode=>`<button aria-label="${mode} view" aria-pressed="${mode === layout}" class="round" data-layout="${mode}">${icon(mode,mode === "grid")}</button>`).join("")}</div>`}
    </div>
    ${items.length ? grid(items) : `<div class="empty">${query ? "No matches. Try another search." : empty[section] || "No " + h(title.toLowerCase()) + " yet."}</div>`}
    ${shelves}`;
  $("#clearHistory")?.addEventListener("click",()=>{
    if (confirm("Clear watch history and resume positions on this browser?")) {save("history",{}); activity.clear(); library()}
  });
}
function actionButtons(item) {
  const key = h(item.id);
  const liked = readLikedKeys().has(likeKey(item));
  const saved = read("later",[]).includes(likeKey(item));
  const shared = activity.ranked(item);
  const count = shared ? `<span data-votes="${h(videoLikes.path(MYTUBE_CONFIG.commentsRepo,item))}"></span>` : "";
  if (shared) queueMicrotask(()=>activity.updateCount(item));
  return `<button data-like="${key}" aria-pressed="${liked}" title="${shared?"Counts toward Popular channels on Nexus":"Liked videos on this browser"}">${icon("liked", liked)}${liked?"Liked":"Like"}${count}</button>
    <button data-share="${key}">${icon("share")}Share</button>
    ${playable(item) ? `<button data-save="${key}" aria-pressed="${saved}" title="Watch later">${icon(saved?"check":"bookmark")}${saved?"Saved":"Save"}</button>` : ""}`;
}
function actions(item) {
  return `<div class="row actions"><a data-nav href="${h(location.pathname)}" class="row">${channelAvatar()}<strong>${channel}</strong></a>
    <div class="row buttons push">${actionButtons(item)}</div></div>`;
}
function detail(item) {
  const list = item.type === "playlist" ? playlistItems(item) : [];
  $("#content").innerHTML = `<div class="article"><h1>${h(item.title)}</h1>${actions(item)}
    <div class="description"><strong>${formatDate(item.createdAt)}</strong><p>${h(item.description)}</p>${photoGrid(item)}</div>
    ${item.type === "playlist" ? (list.length ? playAll(list,item.id)+grid(list,item.id) : "<p>No public videos in this playlist.</p>") : ""}
    <section id="comments"></section></div>`;
}
function openShare(item) {
  const dialog = $("#shareDialog");
  const canTime = !!player && item === state.active;
  const currentTime = canTime ? Math.floor(player.time()) : 0;
  $("#startLabel").hidden = !canTime;
  $("#startLabel span").textContent = formatTime(currentTime);
  $("#cardLabel").hidden = !item || !playable(item) || !!item.scheduledAt;
  $("#startAt").checked = false;
  $("#shareCard").checked = !$("#cardLabel").hidden;
  const embed = $("#copyEmbed");
  embed.hidden = !item || !playable(item);
  embed.onclick = async()=>{
    const url = new URL(absoluteItemUrl(item));
    url.searchParams.set("embed","1");
    if ($("#startAt").checked) url.searchParams.set("t",currentTime);
    const ratio = item.type==="short" ? "9/16" : "16/9";
    const markup = `<iframe src="${h(url.href)}" title="${h(item.title)}" style="width:100%;aspect-ratio:${ratio};border:0" allow="picture-in-picture" allowfullscreen></iframe>`;
    try { await copyText(markup); dialog.close(); toast("Embed code copied") }
    catch { $("#link").value = markup; $("#link").select() }
  };
  dialog.onchange = event => {
    if (event?.target === $("#startAt")) $("#shareCard").checked = false;
    else $("#startAt").checked = false;
    $("#link").value = $("#shareCard").checked ? shareCardUrl(item.id) :
      (item ? absoluteItemUrl(item) : MYTUBE_CONFIG.siteBaseUrl) + ($("#startAt").checked ? "&t="+currentTime : "");
  };
  dialog.onchange();
  // Scheduled releases and old channels may not have a published static card.
  if ($("#shareCard").checked) {
    const url = $("#link").value;
    fetch(url,{method:"HEAD",cache:"no-cache"}).then(r=>{
      if (r.status===404 && dialog.open && $("#link").value===url) {
        $("#shareCard").checked = false;
        dialog.onchange();
        toast("Share preview is not live yet. Using the channel link.");
      }
    }).catch(()=>{});
  }
  $("#copy").onclick = async () => {
    try { await copyText($("#link").value); dialog.close(); toast("Link copied") }
    catch { $("#link").select() }
  };
  $("#closeShare").onclick = () => dialog.close();
  dialog.showModal();
}
function toggleList(item,like) {
  const key = likeKey(item);
  const keys = like ? readLikedKeys() : new Set(read("later",[]));
  const remove = keys.has(key);
  if (remove) keys.delete(key);
  else keys.add(key);
  if (like) {
    writeLikedKeys(keys);
    activity.like(item,!remove);
  } else save("later",remove ? [...keys] : [key,...read("later",[])]);
  toast((remove ? "Removed from " : "Added to ") + (like ? "Liked videos" : "Watch later"));
  if (item === state.active) $(".buttons").innerHTML = actionButtons(item);
  else if (!state.active && ["later","liked"].includes(state.section)) library();
}
function showOptions(button,item) {
  const menu = document.createElement("div");
  menu.id = "options";
  menu.dataset.openedAtY = String(window.scrollY);
  const saved = read("later",[]).includes(likeKey(item));
  menu.innerHTML = `${playable(item) ? `<button data-save="${h(item.id)}">${icon("later")}${saved?"Remove from Watch later":"Save to Watch later"}</button>` : ""}
    <button data-share="${h(item.id)}">${icon("share")}Share</button>`;
  document.body.append(menu);
  const rect= button.getBoundingClientRect();
  menu.style.left = Math.max(8,rect.right-menu.offsetWidth)+"px";
  menu.style.top = (rect.bottom+menu.offsetHeight > innerHeight ? rect.top-menu.offsetHeight : rect.bottom)+"px";
  menu.querySelector("button").focus({preventScroll:true});
}
function route(play = false) {
  $("#photoViewer")?.close();
  player?.destroy();
  player = null;
  document.body.classList.remove("drawer","theater","searching");
  $("#options")?.remove();
  const p = params();
  const id = p.get("video") || p.get("short") || p.get("post") || p.get("playlist");
  const section = p.get("section");
  $("#searchInput").value = p.get("q") || "";
  state.section = p.get("q")?.trim() ? "search" : Object.hasOwn(labels,section) ? section : "home";
  state.active = id && state.items.find(i => i.id === id && !isFutureDate(i.scheduledAt));
  state.visible = state.items.filter(isVisibleItem);
  document.body.classList.toggle("detail",!!id);
  const embedded = p.get("embed")==="1" && !!state.active && playable(state.active);
  document.body.classList.toggle("embedded",embedded);
  drawRail();
  if (!id) library();
  else if (state.active) {
    const item = state.active;
    applyItemMeta(item);
    if (playable(item)) player = watch(item, play === true);
    else detail(item);
    if (!embedded) renderComments(item);
  } else $("#content").innerHTML = '<div class="empty">This item is unavailable.</div>';
}
function navigate(url, play = false) {
  history.pushState(null,"",url);
  route(play);
  window.scrollTo(0,0);
}
async function load(forceRefresh = false) {
  if (!profile.owner || !profile.repo) {
    $("#status").textContent = "Run setup_channel.py to connect your MyTube repository.";
    return;
  }
  if (state.loading) return;
  state.loading = true;
  $("#refresh").disabled = true;
  $("#status").textContent = "Loading videos…";
  try {
    const {releases,source} = await fetchAllReleases({forceRefresh});
    state.items = groupContentParts(releases.map(releaseToContentPart).filter(Boolean)).sort(sortedByDate);
    $("#status").textContent = source === "stale-cache" ? "Showing saved videos. GitHub is currently unavailable." : "";
    route();
    activity.ready();
  } catch (e) {
    console.error(e);
    $("#status").textContent = "Couldn’t load videos. Use Refresh to try again. " + e.message;
  } finally { state.loading = false; $("#refresh").disabled = false }
}
document.addEventListener("click",event => {
  const target = event.target;
  if (activity.follow(event)) return;
  const a = target.closest("a[data-nav]");
  $("#options")?.remove();
  if (a && !event.ctrlKey && !event.shiftKey && !event.altKey && !event.metaKey) {
    event.preventDefault();
    navigate(a.classList.contains("brand") || a.getAttribute("href") === "./" ? location.pathname : a.href, !!a.closest(".card"));
    return;
  }
  const button = target.closest("button");
  if (!button) return;
  const d = button.dataset;
  if ("photo" in d) viewPhoto(Number(d.photo));
  if ("more" in d) showOptions(button,byId(d.more));
  if ("like" in d) toggleList(byId(d.like),true);
  if ("save" in d) toggleList(byId(d.save),false);
  if ("share" in d) openShare(byId(d.share));
  if ("sort" in d) { const p = params(); p.set("sort",d.sort); history.replaceState(null,"","?"+p); library() }
  if ("layout" in d) { save("layout",d.layout); library() }
  if ("seek" in d) player?.seek(Number(d.seek));
});
function focusSearch() { document.body.classList.add("searching"); $("#searchInput").focus() }
$("#search").onsubmit = e => {
  e.preventDefault();
  const q = $("#searchInput").value.trim();
  $("#searchInput").blur();
  navigate(q ? "?q="+encodeURIComponent(q) : location.pathname);
};
$("#mobileSearch").onclick = focusSearch;
$("#menu").onclick = () => document.body.classList.toggle(
  innerWidth < 1100 || document.body.classList.contains("detail") ? "drawer" : "compact");
$("#scrim").onclick = () => document.body.classList.remove("drawer");
$("#searchInput").addEventListener("blur", () => {
  setTimeout(()=>{ if (!$("#search").contains(document.activeElement)) document.body.classList.remove("searching") },180);
});
$("#refresh").onclick = () => load(true);
document.addEventListener("keydown",e => {
  if (e.key === "Escape") {
    document.body.classList.remove("drawer","searching");
    $("#options")?.remove();
  }
  if (e.ctrlKey || e.altKey || e.metaKey || e.target.closest("input,textarea,select,[contenteditable],dialog") || $("dialog[open]")) return;
  if (e.key === "/") { e.preventDefault(); focusSearch() }
  else if (!document.body.classList.contains("drawer")) player?.key(e);
});
document.addEventListener("error", e => {
  if (e.target.matches?.(".thumb img")) e.target.remove();
},true);
window.addEventListener("scroll",()=>{
  // Scrolling a card into view can deliver its scroll event after the click.
  const menu = $("#options");
  if (menu && window.scrollY !== Number(menu.dataset.openedAtY)) menu.remove();
},{passive:true});
window.addEventListener("popstate",route);
window.addEventListener("pagehide",()=>player?.remember());
applyTheme(currentTheme());
drawRail();
load();
