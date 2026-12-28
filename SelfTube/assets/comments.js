// Reading runs entirely against the public Issues API. Sign-in and posting stay
// on GitHub or in the existing Utterances iframe, never in this site's storage.
const commentTheme = () => currentTheme() === "light" ? "github-light" : "github-dark";
const threadNumbers = new Map();
async function findThread(title) {
  if (threadNumbers.has(title)) return threadNumbers.get(title);
  const base = SELFTUBE_CONFIG.githubApiBase;
  const repo = SELFTUBE_CONFIG.commentsRepo;
  // Reuse the issue index for this session. Only an exact title from the
  // channel owner may bind the comment box to a particular issue number.
  const matches = issue => !issue.pull_request && issue.user?.login?.toLowerCase() === SELFTUBE_CONFIG.owner.toLowerCase();
  const issues = await githubFetch(`${base}/repos/${repo}/issues?state=all&per_page=100`);
  for (const issue of issues.filter(matches)) threadNumbers.set(issue.title,issue.number);
  if (threadNumbers.has(title)) return threadNumbers.get(title);
  if (issues.length === 100) {
    const q = encodeURIComponent(`repo:${repo} is:issue "${title}" in:title`);
    const result = await githubFetch(`${base}/search/issues?q=${q}&per_page=100`);
    const match = result.items.find(issue=>issue.title === title && matches(issue));
    if (match) threadNumbers.set(title,match.number);
  }
  return threadNumbers.get(title);
}
function renderComments(item) {
  const panel = $("#comments");
  const repo = SELFTUBE_CONFIG.commentsRepo;
  const term = issueTerm(item);
  let url = commentsIssueUrl(item);
  let number, comments = [], page = 1, busy = false;
  const draftKey = "draft:"+term;
  panel.innerHTML = `<div class="row comment-heading">
    <h2>Comments</h2>
    <select id="commentOrder" aria-label="Sort comments">
      <option value="top">Top comments</option><option value="new">Newest first</option><option value="old">Oldest first</option>
    </select>
    <button class="round push" id="reloadComments" aria-label="Refresh comments" title="Refresh comments">${icon("refresh")}</button>
  </div>
  <div class="row compose">
    <button id="write">Add a comment…</button>
    <button class="text-btn" id="writeDraft" hidden>Draft</button>
    <a id="thread" href="${h(url)}" target="_blank" rel="noopener">GitHub ${icon("external")}</a>
  </div>
  <div id="editor" hidden></div>
  <div id="commentStatus" class="muted" role="status"></div>
  <div id="discussion"></div>
  <button id="moreComments" hidden>Load more comments</button>`;
  const editor = $("#editor"), status = $("#commentStatus"), order = $("#commentOrder");
  const more = $("#moreComments"), discussion = $("#discussion"), write = $("#write");
  function closeEditor() {
    editor.replaceChildren();
    editor.hidden = true;
    write.parentElement.hidden = false;
    discussion.hidden = false;
    $("#writeDraft").textContent = read(draftKey,"") ? "Resume draft" : "Draft";
    write.focus({preventScroll:true});
  }
  function embed() {
    editor.hidden = false;
    write.parentElement.hidden = true;
    discussion.hidden = true;
    editor.innerHTML = `<div class="row"><button id="backToThread">Back to comments</button>
      <a class="text-btn push" href="${h(url)}" target="_blank" rel="noopener">Open on GitHub ↗</a></div>
      <p class="muted">Sign in with GitHub to post. Return to the comments to refresh the discussion.</p>`;
    $("#backToThread").onclick = () => {closeEditor(); loadPage(1)};
    const script = document.createElement("script");
    script.src = "https://utteranc.es/client.js";
    script.async = true;
    script.crossOrigin = "anonymous";
    script.setAttribute("repo",repo);
    script.setAttribute(number ? "issue-number":"issue-term", number || term);
    script.setAttribute("theme",commentTheme());
    script.onerror = () => { if (editor.isConnected) status.textContent = "The embedded editor is unavailable. Use the GitHub link above." };
    editor.append(script);
  }
  function draft(reply = null) {
    const key = draftKey + (reply ? ":"+reply.id : "");
    editor.hidden = false;
    write.parentElement.hidden = true;
    editor.innerHTML = `<textarea rows="3" id="draft" maxlength="12000" aria-label="Comment" placeholder="${reply ? "Reply to @"+h(reply.user.login) : "Add a comment…"}"></textarea>
      <div class="row composer-actions">
        ${player?`<button class="text-btn" id="stamp">${icon("later")}Timestamp</button>`:""}
        <button class="push" id="cancelDraft">Cancel</button>
        <button class="primary" id="sendDraft">Copy &amp; continue</button>
      </div>
      <p class="muted">Paste into the GitHub editor on the next step and click Comment to publish. Drafts stay in this browser.</p>
      <div class="row"><button class="text-btn" id="externalDraft">Copy &amp; open GitHub</button><button id="discard" class="text-btn push">Discard draft</button></div>`;
    const input = $("#draft");
    const send = $("#sendDraft");
    input.value = read(key,"");
    input.oninput = () => {
      $("#externalDraft").disabled = send.disabled = !input.value.trim() || !number;
      save(key,input.value);
    };
    input.oninput();
    input.focus();
    $("#cancelDraft").onclick = closeEditor;
    $("#discard").onclick = () => { save(key,""); closeEditor() };
    $("#stamp")?.addEventListener("click",()=>{
      input.setRangeText(formatTime(player.time())+" ",input.selectionStart,input.selectionEnd,"end");
      input.oninput();
      input.focus();
    });
    send.onclick = $("#externalDraft").onclick = async event => {
      const external = event.currentTarget !== send;
      const prefix = reply ? `[@${reply.user.login}](${url}#issuecomment-${reply.id})\n\n` : "";
      try {
        await copyText(prefix+input.value.trim());
        if (external) window.open(url+"#new_comment_field","_blank","noopener");
        else embed();
        toast("Copied. Paste into GitHub to post.");
      } catch { input.select(); toast("Clipboard blocked. Copy your text and open the thread.") }
    };
  }
  function commentRow(c, replies = []) {
    const login = c.user?.login || "ghost";
    const owner = login.toLowerCase()===SELFTUBE_CONFIG.owner.toLowerCase();
    const href = url+"#issuecomment-"+c.id;
    const reactions = c.reactions?.total_count || 0;
    return `<article class="comment" id="comment-${Number(c.id)}">
      <img loading="lazy" class="avatar" src="https://github.com/${encodeURIComponent(login)}.png?size=72" alt="">
      <div><div class="row"><strong>@${h(login)}</strong>${owner?"<small>Creator</small>":""}
        <a href="${h(href)}" target="_blank" rel="noopener"><time title="${formatDate(c.created_at)}">${relativeDate(c.created_at)}</time></a></div>
        <p>${timestampText(c.text,item.totalDuration)}</p>
        <div class="row">${reactions?`<a href="${h(href)}" rel="noopener" target="_blank">${reactions} reaction${reactions===1?"":"s"}</a>`:""}
          ${c.user?`<button class="text-btn" data-reply="${Number(c.id)}">Reply</button>`:""}
          <button class="text-btn" data-permalink="${h(href)}">Copy link</button></div>
        ${replies.length ? `<details open><summary>${replies.length} repl${replies.length===1?"y":"ies"}</summary>${replies.map(r=>commentRow(r)).join("")}</details>`:""}
      </div></article>`;
  }
  function draw() {
    const roots = new Map(), parents = new Map();
    for (const c of comments) {
      const body = String(c.body || "");
      const reply = body.match(/^\[@[\w-]+\]\((https:\/\/github\.com\/[^)]+)#issuecomment-(\d+)\)\s*/);
      const root = reply && reply[1] === url && parents.get(Number(reply[2]));
      if (root) {
        roots.get(root).push({...c,text:body.slice(reply[0].length)});
        parents.set(c.id,root);
      } else {
        const entry = {...c,text:body};
        roots.set(entry,[]);
        parents.set(c.id,entry);
      }
    }
    const rows = [...roots.keys()];
    if (order.value==="new") rows.reverse();
    if (order.value==="top") rows.sort((a,b)=>(b.reactions?.total_count||0)-(a.reactions?.total_count||0) || roots.get(b).length-roots.get(a).length);
    panel.querySelector("h2").textContent = `${comments.length}${more.hidden?"":"+"} Comment${comments.length===1?"":"s"}`;
    discussion.innerHTML = rows.map(c=>commentRow(c,roots.get(c))).join("");
  }
  async function loadPage(n) {
    if (busy) return;
    busy = more.disabled = $("#reloadComments").disabled = true;
    status.textContent = "Loading comments…";
    try {
      number = await findThread(term);
      if (!panel.isConnected) return;
      if (!number) {
        status.textContent = "No discussion yet. Start one with GitHub.";
        write.onclick = embed;
        return;
      }
      url = `https://github.com/${repo}/issues/${number}`;
      $("#thread").href = url;
      const batch = await githubFetch(`${SELFTUBE_CONFIG.githubApiBase}/repos/${repo}/issues/${number}/comments?per_page=100&page=${n}`);
      if (!panel.isConnected) return;
      comments = n===1 ? batch : comments.concat(batch);
      page = n;
      more.hidden = batch.length<100;
      status.textContent = comments.length ? "" : "Be the first to comment.";
      $("#writeDraft").hidden = false;
      $("#writeDraft").textContent = read(draftKey,"") ? "Resume draft" : "Draft";
      $("#writeDraft").onclick = () => draft();
      draw();
    } catch {
      if (panel.isConnected) status.textContent = "Couldn’t refresh comments. Try again or open the discussion on GitHub.";
    } finally {
      busy = more.disabled = panel.querySelector("#reloadComments").disabled = false;
    }
  }
  write.onclick = embed;
  panel.querySelector("#reloadComments").onclick = () => loadPage(1);
  more.onclick = () => loadPage(page+1);
  order.onchange = draw;
  discussion.onclick = async e => {
    const {reply,permalink} = e.target.dataset;
    if (reply) draft(comments.find(c=>c.id===Number(reply)));
    if (permalink) {
      try { await copyText(permalink); toast("Comment link copied") }
      catch { toast("Open the comment date to get its link.") }
    }
  };
  loadPage(1);
}
