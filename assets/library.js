const MYTUBE_CONFIG = {
  ...profile, channel: profile.name, tagPrefix: "mytube/v1/",
  githubApiBase: "https://api.github.com",
  siteBaseUrl: profile.site,
  defaultPreviewImage: profile.pages + "preview.svg",
  commentsRepo: profile.owner + "/" + profile.repo
};
const LEGACY_FRAMES = new Map(Object.entries(profile.frames || {}).map(([id, name]) => [Number(id), name]));
const VIDEO_EXTENSIONS = new Set(["mp4", "webm", "mov", "m4v", "ogv", "ogg"]);
const IMAGE_EXTENSIONS = new Set(["jpg", "jpeg", "png", "webp", "gif"]);
const CAPTION_EXTENSIONS = new Set(["vtt"]);
const SECTION_TYPES = {
  videos: "video",
  shorts: "short",
  playlists: "playlist",
  posts: "post"
};
const THEME_SEQUENCE = ["light", "dark", "midnight"];
const THEME_COLORS = {
  light: "#fff",
  dark: "#111112",
  midnight: "#000000"
};
const THEME_STORAGE_KEY = themeKey;
const LIKE_COUNTS_STORAGE_KEY = "mytube-counts:" + MYTUBE_CONFIG.commentsRepo;
const LIKED_COOKIE_NAME = profile.legacyReleases?.length ? "videos_liked_items" : "mytube-liked-"+profile.owner+"-"+profile.repo;
const RELEASES_CACHE_VERSION = 2;
const RELEASES_CACHE_TTL_MS = 10 * 60 * 1000;
const RELEASES_CACHE_MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000;

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function currentTheme() {
  const theme = document.documentElement.dataset.theme;
  return THEME_SEQUENCE.includes(theme) ? theme : "light";
}

function setMetaContent(id, value) {
  const element = document.getElementById(id);
  if (element) element.setAttribute("content", value);
}

function removeDynamicVideoMeta() {
  document.querySelectorAll("meta[data-video-meta]").forEach((element) => element.remove());
}

function addDynamicVideoMeta(property, value) {
  if (!value) return;
  const element = document.createElement("meta");
  element.dataset.videoMeta = "true";
  element.setAttribute("property", property);
  element.setAttribute("content", value);
  document.head.append(element);
}

function absoluteItemUrl(item) {
  const url = new URL(MYTUBE_CONFIG.siteBaseUrl, window.location.href);
  url.search = "";
  url.searchParams.set(queryKeyForType(item.type), item.id);
  return url.href;
}

function shareCardUrl(id) {
  return new URL(`watch/${encodeURIComponent(id)}/`, profile.pages).href;
}

function issueTerm(item) {
  const type = item.type === "post" || item.type === "playlist" ? item.type : "video";
  return `${type}:${item.id}`;
}

function commentsIssueUrl(itemOrId) {
  const term = typeof itemOrId === "string" ? `video:${itemOrId}` : issueTerm(itemOrId);
  const params = new URLSearchParams({
    q: `repo:${MYTUBE_CONFIG.commentsRepo} is:issue "${term}" in:title`
  });
  return `https://github.com/${MYTUBE_CONFIG.commentsRepo}/issues?${params.toString()}`;
}

async function copyText(value) {
  if (navigator.clipboard && window.isSecureContext) {
    await navigator.clipboard.writeText(value);
    return;
  }

  const textArea = document.createElement("textarea");
  textArea.value = value;
  textArea.setAttribute("readonly", "");
  textArea.style.position = "fixed";
  textArea.style.left = "-9999px";
  document.body.append(textArea);
  textArea.select();
  const ok = document.execCommand("copy");
  textArea.remove();
  if (!ok) throw new Error("Clipboard unavailable");
}

function readCookie(name) {
  const prefix = `${name}=`;
  return document.cookie
    .split(";")
    .map((item) => item.trim())
    .find((item) => item.startsWith(prefix))
    ?.slice(prefix.length) || "";
}

function writeCookie(name, value) {
  document.cookie = `${name}=${value}; max-age=31536000; path=/; SameSite=Lax`;
}

function likeKey(item) {
  return `${item.type || "video"}:${item.id}`;
}

function readLikedKeys() {
  try {
    const raw = localStorage.getItem(LIKED_COOKIE_NAME) ?? readCookie(LIKED_COOKIE_NAME);
    const parsed = raw ? JSON.parse(decodeURIComponent(raw)) : [];
    return new Set(Array.isArray(parsed) ? parsed.map(String) : []);
  } catch {
    return new Set();
  }
}

function writeLikedKeys(keys) {
  try {
    const data = encodeURIComponent(JSON.stringify([...keys]));
    localStorage.setItem(LIKED_COOKIE_NAME, data);
    if (data.length < 3900) writeCookie(LIKED_COOKIE_NAME, data);
  } catch { /* Storage may be blocked. */ }
}

function readLikeCounts() {
  try {
    const parsed = JSON.parse(localStorage.getItem(LIKE_COUNTS_STORAGE_KEY) || "{}");
    return parsed && typeof parsed === "object" ? parsed : {};
  } catch {
    return {};
  }
}

function writeLikeCounts(counts) {
  try {
    localStorage.setItem(LIKE_COUNTS_STORAGE_KEY, JSON.stringify(counts));
  } catch {
    // The button still changes visually even if storage is unavailable.
  }
}

function localLikeState(item) {
  const key = likeKey(item);
  const likedKeys = readLikedKeys();
  const liked = likedKeys.has(key);
  const counts = readLikeCounts();
  const savedCount = Math.max(0, Number(counts[key]) || 0);
  return { key, liked, count: liked ? Math.max(1, savedCount) : savedCount };
}

function applyLibraryMeta() {
  removeDynamicVideoMeta();
  document.title = profile.title;
  setMetaContent("metaDescription", profile.description || `Watch videos from ${MYTUBE_CONFIG.channel}.`);
  setMetaContent("ogTitle", profile.title);
  setMetaContent("ogDescription", profile.description || `Watch videos from ${MYTUBE_CONFIG.channel}.`);
  setMetaContent("ogType", "website");
  setMetaContent("ogUrl", MYTUBE_CONFIG.siteBaseUrl);
  setMetaContent("ogImage", MYTUBE_CONFIG.defaultPreviewImage);
  setMetaContent("twitterTitle", profile.title);
  setMetaContent("twitterDescription", profile.description || `Watch videos from ${MYTUBE_CONFIG.channel}.`);
  setMetaContent("twitterImage", MYTUBE_CONFIG.defaultPreviewImage);
}

function applyItemMeta(item) {
  const title = `${item.title} - ${profile.title}`;
  const description = item.description || `Open ${item.title} from ${MYTUBE_CONFIG.channel}.`;
  const image = item.thumbnailUrl || MYTUBE_CONFIG.defaultPreviewImage;
  removeDynamicVideoMeta();
  document.title = title;
  setMetaContent("metaDescription", description);
  setMetaContent("ogTitle", title);
  setMetaContent("ogDescription", description);
  setMetaContent("ogType", item.videoUrl ? "video.other" : "article");
  setMetaContent("ogUrl", absoluteItemUrl(item));
  setMetaContent("ogImage", new URL(image, location.href).href);
  setMetaContent("twitterTitle", title);
  setMetaContent("twitterDescription", description);
  setMetaContent("twitterImage", new URL(image, location.href).href);
  addDynamicVideoMeta("og:video", item.videoUrl);
  addDynamicVideoMeta("og:video:secure_url", item.videoUrl);
}

function formatDate(value) {
  if (!value) return "Unknown date";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Unknown date";
  return date.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

function formatTime(seconds) {
  const safeSeconds = Math.max(0, Number(seconds) || 0);
  const whole = Math.floor(safeSeconds);
  const hours = Math.floor(whole / 3600);
  const minutes = Math.floor((whole % 3600) / 60);
  const secs = whole % 60;
  if (hours) {
    return `${hours}:${String(minutes).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  }
  return `${minutes}:${String(secs).padStart(2, "0")}`;
}

function asNumber(value, fallback = 0) {
  const number = Number(value);
  return Number.isFinite(number) ? number : fallback;
}

function extensionFromName(name) {
  const match = String(name || "").toLowerCase().match(/\.([a-z0-9]+)$/);
  return match ? match[1] : "";
}

function parseMyTubeTag(tagName, releaseId) {
  if (!tagName) return null;
  // Only explicitly migrated releases can use the previous v1 namespace.
  const prefix = MYTUBE_CONFIG.tagPrefix;
  const legacy = profile.legacyReleases?.includes(releaseId) && tagName.includes("/v1/");
  if (!tagName.startsWith(prefix) && !legacy) return null;
  const rest = tagName.slice(tagName.indexOf("/v1/") + 4);
  const parts = rest.split("/");
  if (![2, 3].includes(parts.length)) return null;
  const id = parts[0].trim();
  const visibility = parts[1].trim().toLowerCase();
  if (!id || !["public", "hidden"].includes(visibility)) return null;
  let segmentIndex = 1;
  let segmentCount = 1;
  if (parts.length === 3) {
    const match = parts[2].match(/^part-(\d+)-of-(\d+)$/);
    if (!match) return null;
    segmentIndex = Number(match[1]);
    segmentCount = Number(match[2]);
    if (!segmentIndex || !segmentCount || segmentIndex > segmentCount) return null;
  }
  return {
    id,
    hidden: visibility === "hidden",
    segmentIndex,
    segmentCount
  };
}

function parseEmbeddedMetadata(body) {
  if (!body) return {};
  const match = body.match(/<!--\s*[a-z]+tube:\s*(\{[\s\S]*?\})\s*-->/i);
  if (!match) return {};
  try {
    const parsed = JSON.parse(match[1]);
    return parsed && typeof parsed === "object" ? parsed : {};
  } catch {
    return {};
  }
}

function visibleDescription(body) {
  return String(body || "")
    .replace(/<!--\s*[a-z]+tube:\s*\{[\s\S]*?\}\s*-->/i, "")
    .trim();
}

function pickAssets(assets) {
  const allAssets = Array.isArray(assets) ? assets : [];
  const videos = allAssets.filter((asset) => {
    const ext = extensionFromName(asset.name);
    const type = String(asset.content_type || "").toLowerCase();
    return VIDEO_EXTENSIONS.has(ext) || type.startsWith("video/");
  });
  const thumbnails = allAssets.filter((asset) => IMAGE_EXTENSIONS.has(extensionFromName(asset.name)));
  const captions = allAssets.filter((asset) => CAPTION_EXTENSIONS.has(extensionFromName(asset.name)));
  return {
    video: videos[0] || null,
    thumbnail: thumbnails[0] || null,
    pictures: thumbnails,
    captions
  };
}

function normalizeChapters(chapters) {
  if (!Array.isArray(chapters)) return [];
  return chapters
    .map((chapter) => ({
      start: asNumber(chapter.start, -1),
      title: String(chapter.title || "").trim()
    }))
    .filter((chapter) => chapter.start >= 0 && chapter.title)
    .sort((a, b) => a.start - b.start);
}

function normalizePlaylistItems(items) {
  if (!Array.isArray(items)) return [];
  return items.map((item) => String(item).trim()).filter(Boolean);
}

function captionsForAssets(metadata, assets) {
  const metadataCaptions = Array.isArray(metadata.captions) ? metadata.captions : [];
  return assets.captions.map((asset, index) => {
    const match = metadataCaptions.find((caption) => caption.assetName === asset.name) || metadataCaptions[index] || {};
    return {
      url: asset.browser_download_url,
      inline: typeof match.vtt === "string" ? match.vtt : "",
      label: String(match.label || asset.name || "Captions"),
      lang: String(match.lang || "en")
    };
  });
}

function pagesMediaUrlForPart(id, segmentIndex, segmentCount) {
  const suffix = segmentCount > 1 ? `-part-${String(segmentIndex).padStart(3, "0")}` : "";
  return new URL(`media/${encodeURIComponent(`${id}${suffix}.mp4`)}`, profile.pages).href;
}

function releaseToContentPart(release) {
  const tagData = parseMyTubeTag(release.tag_name, release.id);
  if (!tagData || release.draft) return null;
  const metadata = parseEmbeddedMetadata(release.body);
  const assets = pickAssets(release.assets);

  const description = metadata.description || visibleDescription(release.body);
  const title = metadata.title || release.name || tagData.id;
  const type = String(metadata.type || (assets.video ? "video" : "post")).toLowerCase();
  if (!["video", "short", "playlist", "post"].includes(type)) return null;
  if ((type === "video" || type === "short") && !assets.video) return null;
  const segmentIndex = tagData.segmentIndex;
  const segmentCount = tagData.segmentCount;
  const releaseVideoUrl = assets.video ? assets.video.browser_download_url : "";
  const pagesVideoUrl = releaseVideoUrl ? pagesMediaUrlForPart(tagData.id, segmentIndex, segmentCount) : "";
  const legacyPagesVideoUrl = releaseVideoUrl && segmentCount > 1 && segmentIndex === 1
    ? pagesMediaUrlForPart(tagData.id, 1, 1)
    : "";
  // Release assets also cover scheduled uploads and missing or delayed Pages copies.
  const direct = metadata.originalFirst || profile.releasePlayback?.includes(release.id);
  const sources = direct ? [releaseVideoUrl] : [pagesVideoUrl, legacyPagesVideoUrl, releaseVideoUrl];
  const videoSources = [...new Set(sources.filter(Boolean))];
  const legacy = LEGACY_FRAMES.get(release.id);
  const poster = legacy ? `assets/${legacy}.jpg` : "";

  return {
    id: tagData.id,
    type,
    hidden: tagData.hidden || metadata.hidden === true,
    title,
    description,
    releaseUrl: release.html_url,
    createdAt: release.published_at || release.created_at,
    updatedAt: release.updated_at,
    scheduledAt: metadata.scheduledAt || "",
    videoUrl: videoSources[0] || "",
    videoSources,
    originalUrl: releaseVideoUrl,
    videoName: assets.video ? assets.video.name : "",
    videoSize: assets.video ? assets.video.size : 0,
    images: type==="post" ? (Array.isArray(metadata.images) ? metadata.images :
      assets.pictures.map(image=>({assetName:image.name}))).slice(0,6).flatMap(pic=>{
        const url = assets.pictures.find(asset=>asset.name===pic?.assetName)?.browser_download_url;
        if (typeof url!=="string" || !/^https:\/\//i.test(url)) return [];
        return [{url,alt:typeof pic?.alt==="string" ? pic.alt.slice(0,300) : ""}];
      }) : [],
    frame: assets.thumbnail ? "" : legacy,
    thumbnailUrl: assets.thumbnail ? assets.thumbnail.browser_download_url : poster,
    captions: captionsForAssets(metadata, assets),
    chapters: normalizeChapters(metadata.chapters),
    playlistItems: normalizePlaylistItems(metadata.items || metadata.playlistItems),
    tagName: release.tag_name,
    segmentIndex,
    segmentCount,
    segmentStart: asNumber(metadata.segmentStart, (tagData.segmentIndex - 1) * 1200),
    segmentDuration: asNumber(metadata.segmentDuration, 0),
    originalDuration: asNumber(metadata.originalDuration) || (legacy === "2026-04-28-12-00-11" ? 71.534 : 0)
  };
}

function groupContentParts(parts) {
  const groups = new Map();
  for (const part of parts) {
    if (!groups.has(part.id)) groups.set(part.id, []);
    groups.get(part.id).push(part);
  }

  return [...groups.values()].map((segments) => {
    segments.sort((a, b) => a.segmentIndex - b.segmentIndex);
    const first = segments[0];
    const totalDuration = first.originalDuration || segments.reduce((sum, segment) => sum + (segment.segmentDuration || 0), 0);
    return {
      ...first,
      hidden: segments.some(part => part.hidden),
      scheduledAt: segments.find(part => isFutureDate(part.scheduledAt))?.scheduledAt || first.scheduledAt,
      segmentCount: Math.max(first.segmentCount || 1, segments.length),
      totalDuration,
      segments: segments.map((segment, index) => ({
        ...segment,
        offset: segment.segmentStart || segments.slice(0, index).reduce((sum, item) => sum + (item.segmentDuration || 0), 0)
      }))
    };
  });
}

function releasesCacheKey() {
  return [
    "videos-releases-cache",
    RELEASES_CACHE_VERSION,
    MYTUBE_CONFIG.owner,
    MYTUBE_CONFIG.repo,
    MYTUBE_CONFIG.tagPrefix
  ].join(":");
}

function compactAssetForCache(asset) {
  return {
    name: asset.name,
    content_type: asset.content_type,
    browser_download_url: asset.browser_download_url,
    size: asset.size
  };
}

function compactReleaseForCache(release) {
  return {
    id: release.id,
    draft: release.draft,
    tag_name: release.tag_name,
    name: release.name,
    body: release.body,
    html_url: release.html_url,
    created_at: release.created_at,
    published_at: release.published_at,
    assets: Array.isArray(release.assets) ? release.assets.map(compactAssetForCache) : []
  };
}

function readReleasesCache(allowStale = false) {
  try {
    const raw = localStorage.getItem(releasesCacheKey());
    if (!raw) return null;
    const cached = JSON.parse(raw);
    if (!cached || cached.version !== RELEASES_CACHE_VERSION || !Array.isArray(cached.releases)) return null;
    const age = Date.now() - Number(cached.savedAt || 0);
    if (age < 0 || age > RELEASES_CACHE_MAX_AGE_MS) return null;
    if (!allowStale && age > RELEASES_CACHE_TTL_MS) return null;
    return {
      releases: cached.releases,
      age,
      stale: age > RELEASES_CACHE_TTL_MS
    };
  } catch {
    return null;
  }
}

function writeReleasesCache(releases) {
  try {
    localStorage.setItem(releasesCacheKey(), JSON.stringify({
      version: RELEASES_CACHE_VERSION,
      savedAt: Date.now(),
      releases: releases.map(compactReleaseForCache)
    }));
  } catch {
    // If browser storage is full or disabled, the site can still use the network.
  }
}

async function githubFetch(url) {
  const response = await fetch(url, {
    headers: {
      "Accept": "application/vnd.github+json"
    }
  });

  if (!response.ok) {
    let message = `GitHub returned ${response.status}`;
    try {
      const data = await response.json();
      if (data && data.message) message += `: ${data.message}`;
    } catch {
      message += `: ${response.statusText}`;
    }
    throw new Error(message);
  }

  return response.json();
}

async function fetchAllReleasesFromGitHub() {
  const releases = [];
  for (let page = 1; page <= 20; page += 1) {
    const url = `${MYTUBE_CONFIG.githubApiBase}/repos/${encodeURIComponent(MYTUBE_CONFIG.owner)}/${encodeURIComponent(MYTUBE_CONFIG.repo)}/releases?per_page=100&page=${page}`;
    const batch = await githubFetch(url);
    releases.push(...batch);
    if (batch.length < 100) break;
  }
  return releases;
}

async function fetchAllReleases(options = {}) {
  if (!options.forceRefresh) {
    const cached = readReleasesCache(false);
    if (cached) {
      return { releases: cached.releases, source: "cache" };
    }
  }

  try {
    const releases = await fetchAllReleasesFromGitHub();
    writeReleasesCache(releases);
    return { releases, source: "network" };
  } catch (error) {
    const cached = readReleasesCache(true);
    if (cached) {
      return {
        releases: cached.releases,
        source: "stale-cache",
        error
      };
    }
    throw error;
  }
}

function queryKeyForType(type) {
  if (type === "post") return "post";
  if (type === "playlist") return "playlist";
  if (type === "short") return "short";
  return "video";
}

function itemLink(item) {
  const url = new URL(window.location.href);
  url.search = "";
  url.searchParams.set(queryKeyForType(item.type), item.id);
  return url.pathname + url.search;
}

function isFutureDate(value) {
  if (!value) return false;
  const date = new Date(value);
  return !Number.isNaN(date.getTime()) && date.getTime() > Date.now();
}

function isVisibleItem(item) {
  return !item.hidden && !isFutureDate(item.scheduledAt);
}
