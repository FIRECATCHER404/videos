// A creator only exchanges its own public video activity with the Nexus window.
// File previews, blocked popups and sites without Nexus keep their local library.
const activity = (() => {
  const nexus = "https://tmt-nexus.github.io";
  const slug = profile.owner+"/"+profile.repo;
  const hosted = !!profile.owner && [profile.site,profile.pages].some(url=>
    url && new URL(url).origin===location.origin && location.protocol==="https:");
  let peer, initialized = false;
  const isVideo = item => playable(item) && isVisibleItem(item);
  const ranked = item => hosted && profile.listed && isVideo(item) && videoLikes.eligible(slug,item);

  function attributes(key,href) {
    if (!hosted || !["directory","history","liked"].includes(key)) {
      return `${key==="directory" ? 'target="_top"' : 'data-nav'} href="${h(href)}"`;
    }
    const url = key==="directory" ? nexus+"/" : nexus+"/library/?view="+key;
    return `data-nexus="${key}" href="${url}" target="_top"`;
  }

  function send(items = state.visible,full = false) {
    if (!peer || peer.closed || !initialized) return;
    const history = read("history",{}), updates = read("likeUpdates",{}), likes = readLikedKeys();
    const rows = [];
    for (const item of items) {
      if (!isVideo(item)) continue;
      const key = likeKey(item), track = history[key];
      const liked = updates[key] || (likes.has(key) ? 1 : 0);
      if (!liked && !track) continue;
      rows.push({
        type:item.type,id:item.id,title:item.title,liked,watched:track?.at || 0,
        proof:liked>0 && ranked(item) ? videoLikes.proof(slug,item) : null,
        time:track?.time || 0,duration:track?.duration || item.totalDuration || 0,
        thumbnail:item.frame ? `https://raw.githubusercontent.com/${slug}/HEAD/assets/${item.frame}.jpg` :
          item.thumbnailUrl?.startsWith("https://") ? item.thumbnailUrl : ""
      });
    }
    peer.postMessage({kind:"mytube:activity",slug,rows,full,sharedLikes:true,
      cleared:read("historyCleared",0)},nexus);
  }

  function restore(data) {
    const likes = readLikedKeys(), history = read("history",{}), updates = read("likeUpdates",{});
    const cleared = Math.max(read("historyCleared",0), data.cleared);
    for (const [key,track] of Object.entries(history)) if (track.at <= cleared) delete history[key];
    for (const row of data.rows) {
      const key = likeKey(row);
      if (profile.listed) videoLikes.accept(slug,row,row.liked,row.proof);
      if (Math.abs(row.liked)>Math.abs(updates[key] || 0)) {
        updates[key] = row.liked;
        if (row.liked>0) likes.add(key);
        else likes.delete(key);
      }
      if (row.watched > Math.max(cleared,history[key]?.at || 0)) {
        history[key] = {at:row.watched,time:row.time,duration:row.duration};
      }
    }
    writeLikedKeys(likes);
    save("likeUpdates",updates);
    save("historyCleared",cleared);
    save("history",history);
    if (state.active && $(".buttons")) $(".buttons").innerHTML = actionButtons(state.active);
    else if (initialized && !state.active) library();
  }

  window.addEventListener("message",event=>{
    if (!hosted || event.origin!==nexus || !event.source) return;
    const data = event.data;
    if (data?.kind==="mytube:connect" && (event.source===peer ||
        (parent!==window && event.source===parent))) {
      peer = event.source;
      send(undefined,true);
    } else if (data?.kind==="mytube:restore" && event.source===peer && data.slug===slug) {
      restore(data);
    }
  });

  function follow(event) {
    const link = event.target.closest("[data-nexus]");
    if (!link || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return false;
    event.preventDefault();
    player?.remember();
    const view = link.dataset.nexus;
    if (peer && peer===parent && window!==parent) {
      send();
      peer.postMessage({kind:"mytube:open",slug,view},nexus);
    } else {
      // An explicit click opens a first-party page even when third-party
      // storage is partitioned. No watch data goes into a URL or request.
      const tab = window.open(link.href,"_blank");
      if (tab) peer = tab;
      else if (view==="directory") location.assign(link.href);
      else {
        navigate(pageLink(view));
        toast("Allow the Nexus tab to see all channels. Showing this channel only.");
      }
    }
    return true;
  }

  function ready() {
    initialized = true;
    if (hosted && window!==parent && !document.body.classList.contains("embedded")) {
      parent.postMessage({kind:"mytube:ready",slug},nexus);
    }
    send(undefined,true);
  }
  let counterRequest=0;
  function updateCount(item) {
    if (!item || !ranked(item)) return;
    const request=++counterRequest;
    const key = videoLikes.path(slug,item);
    videoLikes.count(slug,item).then(value=>{
      const count = document.querySelector("[data-votes]");
      if (request===counterRequest && count && count.dataset.votes===key && (value===null || Number.isSafeInteger(value))) {
        count.textContent = (value || 0).toLocaleString();
      }
    }).catch(()=>{});
  }
  document.addEventListener("visibilitychange",()=>{ if (!document.hidden) updateCount(state.active) });
  window.addEventListener("votesynced",event=>{
    const item=state.visible.find(i=>isVideo(i) && videoLikes.path(slug,i)===event.detail);
    if (item) {
      send([item]);
      if (state.active===item) updateCount(item);
    }
  });
  window.addEventListener("votepending",()=>toast("Saved here. Will retry syncing your like when online."));
  return {
    attributes,follow,ready,ranked,updateCount,
    record(item) { send([item]) },
    like(item,liked) {
      if (!isVideo(item)) return;
      const updates = read("likeUpdates",{});
      updates[likeKey(item)] = liked ? Date.now() : -Date.now();
      save("likeUpdates",updates);
      if (ranked(item)) videoLikes.vote(slug,item,updates[likeKey(item)]);
      send([item]);
    },
    clear() { save("historyCleared",Date.now()); send() }
  };
})();
