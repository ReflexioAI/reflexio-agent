/* global setupLanguage, localize */
// The browser retains a non-exportable key. Server sessions live only in the tab.
(() => {
  const encode = bytes => btoa(String.fromCharCode(...new Uint8Array(bytes)))
    .replaceAll("+","-").replaceAll("/","_").replaceAll("=","");
  async function keys() {
    const db = await new Promise((resolve,reject) => {
      const open = indexedDB.open("reflexio-owner",1);
      open.onupgradeneeded = () => open.result.createObjectStore("device");
      open.onerror = () => reject(open.error);
      open.onsuccess = () => resolve(open.result);
    });
    const algorithm = {name:"ECDSA",namedCurve:"P-256"};
    const fresh = await crypto.subtle.generateKey(algorithm,false,["sign","verify"]);
    return new Promise((resolve,reject) => {
      const tx = db.transaction("device","readwrite");
      const store = tx.objectStore("device");
      const query = store.get("key");
      query.onsuccess = () => { if (!query.result) store.add(fresh,"key"); };
      tx.onabort = () => reject(tx.error);
      tx.oncomplete = () => resolve(query.result || fresh);
      db.close();
    });
  }
  class ConnectionError extends Error {}
  async function exchange(path, data) {
    let response;
    try {
      response = await fetch("/owner/"+path, {method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify(data),signal:AbortSignal.timeout(12000),redirect:"error"});
      if (response.ok) return await response.json();
    } catch { throw new ConnectionError(); }
    if (response.status === 403) throw Error("Access unavailable");
    if (response.status >= 500 || response.status === 408) throw new ConnectionError();
    throw Error("Service unavailable");
  }
  let pair;
  async function authorize(mode,ticket) {
    pair ??= keys().catch(error => { pair = null; throw error; });
    const {publicKey,privateKey} = await pair;
    const key = encode(await crypto.subtle.exportKey("raw",publicKey));
    const options = await exchange("begin",{key,mode,ticket});
    let response;
    if (mode === "create") {
      response = await navigator.credentials.create({publicKey:
        PublicKeyCredential.parseCreationOptionsFromJSON(options.publicKey)});
    } else if (mode === "sign") {
      response = await navigator.credentials.get({publicKey:
        PublicKeyCredential.parseRequestOptionsFromJSON(options.publicKey)});
    }
    const nonce = options.nonce;
    const message = new TextEncoder().encode("Reflexio device v1 "+location.origin+" "+nonce);
    const signature = encode(await crypto.subtle.sign({name:"ECDSA",hash:"SHA-256"},privateKey,message));
    const session = await exchange("finish",{response,nonce,signature});
    sessionStorage.access = session.access;
    sessionStorage.reflexioConnection = session.connection;
    sessionStorage.ownerTasks = session.tasks;
    sessionStorage.ownerAlerts = session.alerts;
    sessionStorage.ownerCommands = session.commands;
    sessionStorage.ownerTheme = session.theme;
    document.dispatchEvent(new Event("owner-renewed"));
  }
  // Start a fresh challenge after a network drop. Never repeat a passkey
  // ceremony or reuse a signed response that may have reached the host.
  async function resume() {
    try { await authorize("resume"); }
    catch (error) {
      if (!(error instanceof ConnectionError)) throw error;
      await new Promise(resolve => setTimeout(resolve, 350));
      await authorize("resume");
    }
  }
  let renew;
  window.resumeOwner = () => renew ??= resume().finally(()=>{renew=null;});
  const button = document.getElementById("unlock");
  if (!button) return;
  setupLanguage();
  const ticket = location.hash.slice(1);
  history.replaceState(null,"",location.pathname);
  const notice = document.querySelector('[role="status"]');
  const recovery = !ticket && window.connectionRecovery({
    probe: () => start("resume"),
    changed(message) {
      button.hidden = message === "Waiting for a connection";
      if (message) notice.textContent = localize(message);
    },
    restored() {},
  });
  async function start(mode) {
    button.disabled = true;
    if (mode === "resume") button.textContent = localize("Connecting…");
    if (!recovery.offline) notice.textContent = "";
    try {
      if (mode === "resume") await window.resumeOwner();
      else await authorize(mode,ticket);
      location.replace("/");
      return true;
    } catch (error) {
      const retry = mode !== "create" && (error instanceof ConnectionError ||
        error.message === "Service unavailable" || (mode === "resume" && error.message !== "Access unavailable"));
      if (retry) notice.textContent = localize("Check your connection and try again.");
      else if (mode==="create") notice.textContent = localize("On the computer running Reflexio, open Settings → Devices to start setup again.");
      else if (mode==="sign") notice.textContent = localize("Couldn’t sign in. Try your Reflexio passkey again.") + " " + localize("If verification fails, retry and choose your device passcode if offered. Your device may require biometrics.");
      else notice.textContent = localize("First time? On the computer running Reflexio, go to Settings → Devices → Create passkey. Then connect here.");
      button.disabled = false;
      button.textContent = localize(retry ? "Try again" : "Connect with passkey");
      if (mode === "resume" && error instanceof ConnectionError) {
        button.onclick = recovery.retry;
        recovery.lost();
        return false;
      }
      button.onclick = () => start(retry ? "resume" : "sign");
      return true;
    }
  }
  if (ticket) {
    button.textContent = localize("Create passkey");
    button.disabled = false;
    button.onclick = () => start("create");
  } else void start("resume");
})();
