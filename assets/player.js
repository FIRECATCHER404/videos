function timestampText(text, duration) {
  if (!duration) return h(text);
  return h(text).replace(/\b(?:(\d+):)?(\d{1,3}):([0-5]\d)\b/g,(match,hours,minutes,seconds) => {
    const t = Number(hours||0)*3600 + Number(minutes)*60 + Number(seconds);
    return t < duration ? `<button class="timestamp" data-seek="${t}">${match}</button>` : match;
  });
}

function captionsForPart(vtt, offset, duration) {
  if (!offset) return vtt;
  const toSeconds = value => value.split(":").reduce((n,v)=>n*60+Number(v),0);
  const stamp = seconds => new Date(Math.max(0,Math.round(seconds*1000))).toISOString().slice(11,23);
  // Cue times in an uploaded WebVTT file refer to the complete video.
  return vtt.split(/\r?\n\r?\n/).map(block => {
    const cue = block.match(/^([\d:.]+)\s+-->\s+([\d:.]+)/m);
    if (!cue) return block;
    const start = toSeconds(cue[1])-offset;
    const end = toSeconds(cue[2])-offset;
    if (end<=0 || (duration && start>=duration)) return "";
    return block.replace(cue[0],stamp(start)+" --> "+stamp(end));
  }).filter(Boolean).join("\n\n");
}

function watch(item, playOnOpen) {
  const requested = params().get("list");
  const playlist = state.visible.find(i=>i.type==="playlist" && i.id===requested);
  const list = playlist ? playlistItems(playlist) : state.visible.filter(playable);
  if (!playlist && requested === "all") {
    if (params().get("sort")==="oldest") list.reverse();
    if (params().get("sort")==="longest") list.sort((a,b)=>b.totalDuration-a.totalDuration);
  }
  const index = list.findIndex(i=>i.id===item.id);
  const upcoming = index < 0 ? list : list.slice(index+1);
  const listMode = !!playlist || requested === "all";
  const recommendations = document.body.classList.contains("embedded") ? [] :
    listMode ? upcoming : upcoming.concat(list.slice(0,Math.max(0,index)));
  const next = recommendations[0];
  const autoKey = listMode ? "autoplayList" : "autoplay";
  const chapters = item.chapters.map(c=>`<button data-seek="${c.start}"><span>${formatTime(c.start)}</span> ${h(c.title)}</button>`).join("");
  const download = s => `<a class="pill" href="${h(s.originalUrl)}" download>${icon("download")}${item.segments.length>1?"Part "+s.segmentIndex:"Download original"}</a>`;
  $("#content").innerHTML = `<section class="watch ${item.type === "short" ? "vertical" : ""}">
    <div class="stage">
      <video id="videoPlayer" playsinline preload="metadata" ${item.thumbnailUrl ? `poster="${h(item.thumbnailUrl)}"`:""}></video>
      <button class="big-play" aria-label="Play video">${icon("play", true)}</button>
      <div id="playerError" hidden>Playback failed. <button id="retry">Retry</button> <a id="original" class="pill">Open original</a></div>
      <div class="controls">
        <input type="range" id="playerTimeline" min="0" step=".01" max="${item.totalDuration || 1}" value="0" aria-label="Video timeline">
        <div class="row">
          <button id="playerPlayButton" class="round"></button>
          ${next?'<button class="round" id="next"></button>':""}
          <button class="round" id="mute"></button>
          <input type="range" aria-label="Volume" id="volume" min="0" max="1" step=".02">
          <span class="clock"><span id="position">0:00</span> / <span id="duration">${formatTime(item.totalDuration)}</span></span>
          <select class="push" id="speed" aria-label="Playback speed">
            ${[.25,.5,.75,1,1.25,1.5,1.75,2].map(speed=>`<option value="${speed}">${speed}×</option>`).join("")}
          </select>
          ${item.captions.length ? '<button class="round" id="cc" aria-label="Captions" aria-pressed="false">CC</button>' : ""}
          <button class="round" id="theater"></button>
          <button class="round" id="full"></button>
        </div>
      </div>
    </div>
    <div class="details">
      <h1>${h(item.title)}</h1>${actions(item)}
      <div class="description">
        <strong>${formatDate(item.createdAt)}${item.hidden?" · Unlisted":""}</strong>
        ${item.description ? `<p>${timestampText(item.description,item.totalDuration)}</p>` : ""}
        ${chapters?`<div class="chapters">${chapters}</div>`:""}
        <div class="downloads">${item.segments.map(download).join("")}</div>
      </div>
    </div>
    <aside>
      <div class="row"><h2>${playlist ? h(playlist.title) : "Up next"}</h2>
        ${next?`<label class="push">Autoplay <input type="checkbox" role="switch" id="autoplay" ${read(autoKey,listMode)?"checked":""}></label>`:""}
      </div>
      <div class="side-list">${recommendations.map(i=>card(i,listMode?requested:"")).join("") || '<p class="muted">End of queue</p>'}</div>
    </aside>
    <section id="comments"></section>
  </section>`;
  if (next) {
    $("#autoplay").onchange = e => save(autoKey,e.target.checked);
    setIcon($("#next"),"next","Next video",true);
    $("#next").onclick = () => navigate(queueLink(next,listMode?requested:"")+"&play=1");
  }
  const stage = $(".stage"), video = $("#videoPlayer"), timeline = $("#playerTimeline");
  const segments = item.segments;
  const historyKey = likeKey(item);
  let total = item.totalDuration, idx = 0, source = 0;
  let pending = null, wantsPlay = false, started = false, disposed = false, finished = false;
  let lastSave = 0, timer;
  const time = () => pending ?? (segments[idx].offset + video.currentTime);
  function remember() {
    if (!started || item.hidden || pending !== null) return;
    const history = read("history",{});
    history[historyKey] = {time:finished ? total : time(), duration:total, at:Date.now()};
    save("history",history);
    activity.record(item);
    lastSave = Date.now();
  }
  function display(t = time()) {
    $("#position").textContent = formatTime(t);
    $("#duration").textContent = formatTime(total);
    timeline.max = total || 1;
    timeline.value = t;
    timeline.style.setProperty("--played",100*t/(total||1)+"%");
    timeline.setAttribute("aria-valuetext",formatTime(t));
  }
  function start() {
    wantsPlay = true;
    const src = video.src;
    video.play().catch(error=>{
      if (disposed || video.src!==src || error.name!=="NotAllowedError") return;
      wantsPlay = false;
      controls();
    });
  }
  function setSource(n) {
    source = n;
    $("#playerError").hidden = true;
    const track = video.querySelector("track");
    const caption = item.captions[0];
    if (track && caption.inline) {
      const vtt = captionsForPart(caption.inline,segments[idx].offset,segments[idx].segmentDuration);
      track.src = "data:text/vtt;charset=utf-8," + encodeURIComponent(vtt);
    }
    video.src = segments[idx].videoSources[n];
    video.load();
    if (wantsPlay) start();
  }
  function seek(t,play = !video.paused || wantsPlay,force = false) {
    const target = Math.max(0,Math.min(Number.isFinite(t)?t:0,total||Infinity));
    const part = Math.max(0,segments.findLastIndex(s=>s.offset<=target));
    finished = false;
    wantsPlay = play;
    pending = target;
    display(target);
    if (idx!==part || !video.hasAttribute("src") || force) {
      idx = part;
      setSource(0);
    } else if (video.readyState>=1) ready();
  }
  function ready() {
    if (disposed) return;
    if (!total && Number.isFinite(video.duration)) total = video.duration;
    if (pending!==null) {
      const local = pending-segments[idx].offset;
      if (local || video.currentTime) video.currentTime = Math.min(Math.max(0,local),video.duration||local);
      pending = null;
    }
    video.playbackRate = Number($("#speed").value);
    display();
    if (wantsPlay && video.paused) start();
  }
  function toggle() {
    if (finished) seek(0,true);
    else if (video.paused) start();
    else { wantsPlay = false; video.pause() }
  }
  function controls() {
    setIcon($("#playerPlayButton"),video.paused?"play":"pause",video.paused?"Play (K)":"Pause (K)",true);
    $(".big-play").hidden = !video.paused || !$("#playerError").hidden;
    stage.classList.remove("idle");
    clearTimeout(timer);
    if (!video.paused) timer = setTimeout(()=>stage.classList.add("idle"),2600);
  }
  function volume() {
    setIcon($("#mute"),video.muted || !video.volume?"mute":"volume",video.muted?"Unmute (M)":"Mute (M)");
    $("#volume").value = video.muted?0:video.volume;
  }
  function fullscreen() {
    if (document.fullscreenElement) document.exitFullscreen();
    else if (stage.requestFullscreen) stage.requestFullscreen().catch(()=>toast("Fullscreen is unavailable"));
    else video.webkitEnterFullscreen?.();
  }
  setIcon($("#full"),"full","Fullscreen (F)");
  setIcon($("#theater"),"theater","Theater mode (T)");
  $("#full").onclick = fullscreen;
  $("#theater").onclick = () => document.body.classList.toggle("theater");
  $("#playerPlayButton").onclick = $(".big-play").onclick = video.onclick = toggle;
  video.ondblclick = fullscreen;
  stage.onpointermove = controls;
  stage.onfocusin = controls;
  $("#mute").onclick = () => { video.muted = !video.muted; if (!video.volume) video.volume = .5 };
  $("#volume").oninput = e => { video.muted = false; video.volume = Number(e.target.value); save("volume",video.volume) };
  video.volume = read("volume",1);
  video.onvolumechange = volume;
  volume();
  $("#speed").value = read("speed",1);
  $("#speed").onchange = e => { video.playbackRate = Number(e.target.value); save("speed",video.playbackRate) };
  if ($("#cc")) {
    const caption = item.captions[0];
    const track = document.createElement("track");
    track.kind = "captions";
    track.label = caption.label;
    track.srclang = caption.lang;
    if (!caption.inline) track.src = caption.url;
    track.onerror = () => toast("Captions could not be loaded for this upload.");
    video.append(track);
    $("#cc").onclick = e => {
      const on = track.track.mode !== "showing";
      track.track.mode = on ? "showing" : "disabled";
      e.currentTarget.setAttribute("aria-pressed",String(on));
    };
  }
  timeline.oninput = () => display(Number(timeline.value));
  timeline.onchange = () => seek(Number(timeline.value));
  video.onloadedmetadata = ready;
  video.ontimeupdate = () => {
    if (disposed || timeline.matches(":active")) return;
    display();
    if (Date.now()-lastSave>4000) remember();
  };
  video.onplay = () => { if (!disposed) { wantsPlay = true; controls() } };
  video.onplaying = () => { if (!disposed) { started = true; remember() } };
  video.onpause = () => { if (!disposed) { if (!video.error && pending===null) wantsPlay = false; controls(); remember() } };
  video.onended = () => {
    if (disposed) return;
    if (segments[idx+1]) seek(segments[idx+1].offset,true);
    else {
      finished = true;
      remember();
      if ($("#autoplay")?.checked) $("#next").click();
    }
  };
  video.onerror = () => {
    if (disposed) return;
    pending = time();
    if (segments[idx].videoSources[source+1]) setSource(source+1);
    else {
      $("#original").href = segments[idx].originalUrl;
      $("#playerError").hidden = false;
      controls();
    }
  };
  $("#retry").onclick = () => seek(time(),true,true);
  const resume = read("history",{})[historyKey];
  const initial = params().has("t") ? Number(params().get("t")) :
    resume?.time>3 && resume.time<resume.duration-2 ? resume.time : 0;
  controls();
  seek(initial,playOnOpen || params().get("play")==="1");
  return {
    seek,time,remember,
    key(e) {
      const k = e.key.toLowerCase();
      if (k===" " && e.target.closest("button,a")) return;
      if (k==="k" || k===" ") toggle();
      else if (["j","l","arrowleft","arrowright"].includes(k)) seek(time()+({j:-10,l:10,arrowleft:-5,arrowright:5})[k]);
      else if (k==="m") $("#mute").click();
      else if (k==="t") $("#theater").click();
      else if (k==="f") fullscreen();
      else if (k==="c") $("#cc")?.click();
      else if (/^\d$/.test(k)) seek(total*Number(k)/10);
      else return;
      e.preventDefault();
      controls();
    },
    destroy() {
      remember();
      disposed = true;
      clearTimeout(timer);
      video.pause();
      video.removeAttribute("src");
      video.load();
    }
  };
}
