"use strict";
// The web key identifies this public Firebase app. Database rules authorize each change.
// Use a separate anonymous session per creator. Only a single video's undo receipt
// can cross between that creator and the viewer's own Nexus library.
const videoLikes = (() => {
  const database = "https://tmt-nexus-likes-default-rtdb.firebaseio.com";
  const webKey = "AIzaSyDQ7pyinPrpbZp-dpOe1bg1keoV1f8XlTw";
  const prefix = "mytube:vote:1:";
  const pending = new Map(), sessions = new Map(), memory = new Map();
  const channelKey = slug => slug.toLowerCase().replaceAll(".","~").replace("/","!");
  const eligible = (slug,item) => /^[a-z0-9-]{1,39}\/[a-z0-9_.-]{1,100}$/i.test(slug) &&
    ["video","short"].includes(item?.type) && /^[a-z0-9_-]{1,100}$/.test(item.id);
  const path = (slug,item) => channelKey(slug)+"/"+item.type+":"+item.id;
  const receipt = value => /^[a-zA-Z0-9_-]{1,128}$/.test(value?.uid||"") &&
    /^[0-9a-f]{32}$/.test(value?.key||"") ? {uid:value.uid,key:value.key} : null;
  function read(key) {
    try { return JSON.parse(localStorage.getItem(prefix+key)) || memory.get(key) || {} }
    catch { return memory.get(key) || {} }
  }
  function save(key,value) {
    memory.set(key,value);
    try { localStorage.setItem(prefix+key,JSON.stringify(value)) } catch {}
  }
  async function api(url, options={}) {
    const response = await fetch(url,{cache:"no-store",credentials:"omit",referrerPolicy:"no-referrer",
      signal:AbortSignal.timeout(12000),...options});
    if (!response.ok) throw new Error("Like service returned "+response.status);
    return response.status===204 ? null : response.json();
  }
  async function session(channel) {
    const key = "session:"+channel;
    const old = read(key);
    if (old.expires>Date.now()+90000) return old;
    if (sessions.has(channel)) return sessions.get(channel);
    const task = (async()=>{
      const data = old.refresh ? await api("https://securetoken.googleapis.com/v1/token?key="+webKey,
        {method:"POST",body:new URLSearchParams({grant_type:"refresh_token",refresh_token:old.refresh})}) :
        await api("https://identitytoolkit.googleapis.com/v1/accounts:signUp?key="+webKey,
        {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({returnSecureToken:true})});
      const user = {uid:data.localId || data.user_id, token:data.idToken || data.id_token,
        refresh:data.refreshToken || data.refresh_token,expires:Date.now()+1000*Number(data.expiresIn || data.expires_in)};
      if (!user.uid || !user.token || !user.refresh) throw Error("Anonymous login failed");
      save(key,user);
      return user;
    })();
    sessions.set(channel,task);
    try { return await task } finally { sessions.delete(channel) }
  }
  async function submit(key,value) {
    if (!!value.proof===value.on && !value.attempt) return value.proof;
    const user = await session(key.split("/")[0]);
    const auth = "?auth="+encodeURIComponent(user.token);
    const ledger = "ledger/"+key+"/";
    const existing = await api(database+"/"+ledger+"by/"+user.uid+".json"+auth);
    if (value.on && existing) return {uid:user.uid,key:existing};
    const proof = value.on ? {uid:user.uid,key:crypto.randomUUID().replaceAll("-","")} :
      value.proof || (existing ? {uid:user.uid,key:existing} : null);
    if (!proof || (!value.on && proof.uid===user.uid && !existing)) return null;
    await api(database+"/.json"+auth+"&print=silent",{
      method:"PATCH", keepalive:true,headers:{"Content-Type":"application/json"},
      body:JSON.stringify({
        ["counts/"+key]:{".sv":{increment:value.on?1:-1}},
        [ledger+"last"]:proof,
        [ledger+"by/"+proof.uid]:value.on?proof.key:null
      })
    });
    return value.on ? proof : null;
  }
  // Coalesce rapid toggles while retaining the final intent across offline reloads.
  function flush(key) {
    if (pending.has(key)) return pending.get(key);
    const task = (async()=>{
      while (read(key).dirty) {
        const value=read(key);
        save(key,{...value,attempt:true});
        const proof=await submit(key,value);
        const next=read(key);
        save(key,{...next,proof,attempt:false,dirty:next.on!==!!proof});
        window.dispatchEvent(new CustomEvent("votesynced",{detail:key}));
      }
    })();
    pending.set(key,task);
    task.catch(()=>window.dispatchEvent(new Event("votepending"))).finally(()=>pending.delete(key));
    return task;
  }
  function vote(slug,item,liked) {
    if (!eligible(slug,item)) return;
    const key=path(slug,item), old=read(key);
    if (Math.abs(old.liked||0)>Math.abs(liked)) return;
    save(key,{...old,liked,on:liked>0,dirty:true});
    flush(key);
  }
  function accept(slug,item,liked,proof) {
    if (!eligible(slug,item) || !liked || (liked>0 && !receipt(proof))) return;
    const key=path(slug,item), old=read(key);
    if (old.dirty && liked<0 && Math.abs(liked)>Math.abs(old.liked||0)) {
      vote(slug,item,liked);
      return;
    }
    if (!old.dirty && Math.abs(liked)>=Math.abs(old.liked||0))
      save(key,{liked,on:liked>0,proof:receipt(proof)});
  }
  function retry() {
    try {
      for (const k of Object.keys(localStorage)) {
        if (!k.startsWith(prefix)) continue;
        const key=k.slice(prefix.length);
        if (read(key).dirty) flush(key);
      }
    } catch {}
  }
  window.addEventListener("online",retry);
  retry();
  return {vote,accept,channelKey,eligible,path,
    proof:(slug,item)=>receipt(read(path(slug,item)).proof),
    totals:()=>api(database+"/counts.json"),
    count:(slug,item)=>api(database+"/counts/"+path(slug,item)+".json")};
})();
