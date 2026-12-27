// Only call with a validated public media URL. Never use authenticated chat transport.
async function publicMedia(url, types, signal, limit = 4000000) {
  const response = await fetch(url, {
    mode: "cors", credentials: "omit", referrerPolicy: "no-referrer", redirect: "error", signal,
  });
  const type = response.headers.get("Content-Type")?.split(";")[0];
  if (!response.ok || !types.includes(type)) throw Error("Unexpected media response");
  const reader = response.body.getReader(), chunks = [];
  let size = 0;
  for (;;) {
    const {done, value} = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > limit) throw Error("Media too large");
    chunks.push(value);
  }
  return new Blob(chunks, {type});
}

// Treat Commons as a media catalog. Use its metadata rather than scraping a page
// or picking the first file in a category (which could be a map or a sound).
async function commonsPage(title, fields, signal) {
  const titles = decodeURIComponent(title);
  if (/[|\p{Cc}]/u.test(titles)) throw Error("Expected a single file or category");
  const api = new URL("https://commons.wikimedia.org/w/api.php");
  api.search = new URLSearchParams({action: "query", format: "json", formatversion: "2",
    origin: "*", titles, ...fields});
  const data = await publicMedia(api, ["application/json"], signal, 64000);
  return JSON.parse(await data.text()).query.pages[0];
}

function leadingIcon(link) {
  const prefix = link.previousSibling;
  if (prefix?.nodeType === Node.TEXT_NODE && !prefix.previousSibling &&
      /^\s*\p{Extended_Pictographic}\uFE0F?\s*$/u.test(prefix.textContent)) return prefix;
}

// Only server-bound links in the same completed reply can augment the public catalogs.
const observedPhotos = new WeakSet();

// Commons can serve a raster preview from either host. Never embed raw SVG.
function commonsImage(url) {
  return url?.origin === "https://upload.wikimedia.org" ||
    (url?.origin === "https://thumb.wikimedia.org" && url.pathname.startsWith("/wikipedia/commons/thumb/"));
}

function chatPhotoURL(raw) {
  if (!URL.canParse(raw)) return;
  const url = new URL(raw);
  if (url.username || url.password) return;
  if (url.origin === "https://commons.wikimedia.org" &&
      /^\/wiki\/(?:File:[^/]+\.(?:jpe?g|png|webp|svg)|Category:[^/]+)$/i.test(url.pathname) &&
      !/%2f|%5c/i.test(url.pathname)) return {title: url.pathname.slice(6)};
  if (url.hash) return;
  // Commons file pages and stock photo links can include tracking or
  // resizing parameters. Never forward caller-supplied query strings.
  url.search = "";
  const path = url.pathname;
  if (commonsImage(url) && !/%2f|%5c/i.test(path) &&
      /^\/wikipedia\/commons\/(?:thumb\/)?[a-f0-9]\/[a-f0-9]{2}\/[^/]+(?:\/\d+px-[^/]+)?\.(?:jpe?g|png|webp)$/i.test(path)) return url;
  if (url.origin === "https://images.pexels.com" && /^\/photos\/\d+\/[\w-]+\.jpe?g$/.test(path)) {
    url.search = "w=1200";
    return url;
  }
  if (url.origin === "https://images.unsplash.com" && /^\/photo-\d+-[\da-f]+$/.test(path)) {
    url.search = "w=1200&fm=jpg";
    return url;
  }
}

// Only completed Markdown replies can opt into previews. Public raster paths
// are deliberately narrower than the ordinary links a reader can open.
window.chatPhotos = function(viewer, imageDimensions) {
  const image = viewer.querySelector("img"), nav = viewer.querySelector(".photo-navigation");
  const [previous, next] = nav.querySelectorAll("button");
  const downloads = new Map();
  let current = null, start;

  async function download(item) {
    if (!item.grid.isConnected) return;
    const controller = new AbortController();
    downloads.set(controller, item.grid);
    const timer = setTimeout(() => controller.abort(), 12000);
    try {
      let url = item.url;
      if (url.title) {
        const page = await commonsPage(url.title, {prop: "pageimages", pithumbsize: "960"}, controller.signal);
        url = chatPhotoURL(page.thumbnail?.source);
        if (!commonsImage(url) || !page.pageimage) return;
        item.source = "https://commons.wikimedia.org/wiki/File:" + encodeURIComponent(page.pageimage);
      }
      const blob = await publicMedia(url, ["image/jpeg", "image/png", "image/webp"], controller.signal);
      const [width, height] = imageDimensions(await blob.arrayBuffer());
      if (width && height && width * height <= 16000000) return blob;
    } catch {
      // A failed request or malformed file stays an ordinary source link.
    } finally {
      downloads.delete(controller);
      clearTimeout(timer);
      controller.abort();
    }
  }

  function clearImage() {
    if (image.src) URL.revokeObjectURL(image.src);
    image.onerror = null;
    image.removeAttribute("src");
  }

  viewer.querySelector("button").onclick = () => viewer.close();
  viewer.onclick = event => { if (event.target === viewer) viewer.close(); };
  viewer.onclose = () => {
    current = start = previous.onclick = next.onclick = null;
    clearImage();
    nav.hidden = true;
    nav.querySelector("a").removeAttribute("href");
  };

  async function show(items, index) {
    const item = items[index];
    if (!item.grid.isConnected) return;
    current = item;
    clearImage();
    viewer.setAttribute("aria-label", localize("Image gallery"));
    image.alt = item.label;
    image.hidden = true;
    nav.hidden = false;
    previous.hidden = next.hidden = items.length === 1;
    previous.onclick = () => show(items, (index + items.length - 1) % items.length);
    next.onclick = () => show(items, (index + 1) % items.length);
    nav.querySelector("a").href = item.link.href;
    nav.querySelector("small").textContent = items.length === 1 ? "" : (index + 1) + " / " + items.length;
    const caption = nav.querySelector("span");
    caption.textContent = localize("Loading…");
    if (!viewer.open) viewer.showModal();
    const blob = await (item.download ?? download(item));
    if (current !== item || !item.grid.isConnected) return;
    if (blob && item.source) nav.querySelector("a").href = item.source;
    caption.textContent = blob ? item.description : localize("Image unavailable.");
    if (blob) {
      image.onerror = () => {
        image.hidden = true;
        caption.textContent = localize("Image unavailable.");
      };
      image.hidden = false;
      image.src = URL.createObjectURL(blob);
    }
  }

  viewer.onkeydown = event => {
    if (!current || next.hidden) return;
    if (event.key === "ArrowLeft") previous.click();
    if (event.key === "ArrowRight") next.click();
  };
  viewer.addEventListener("touchstart", event => {
    start = event.touches.length === 1 && event.touches[0];
  }, {passive: true});
  viewer.addEventListener("touchend", event => {
    if (!current || next.hidden || !start) return;
    const end = event.changedTouches[0], dx = end.clientX - start.clientX;
    if (Math.abs(dx) > Math.max(48, 2 * Math.abs(end.clientY - start.clientY))) {
      (dx < 0 ? next : previous).click();
    }
  });

  const observer = new IntersectionObserver(entries => {
    for (const {target, isIntersecting} of entries) {
      if (!isIntersecting || !target.isConnected) continue;
      observer.unobserve(target);
      target.loadPhotos();
    }
  });

  function gallery(items) {
    const grid = document.createElement("div");
    grid.className = "photo-grid";
    for (const item of items) item.grid = grid;
    // Read aloud must work before any download, including for offscreen items.
    grid.dataset.descriptions = items.map(item => item.description).join("\n");
    grid.setAttribute("role", "group");
    grid.setAttribute("aria-label", localize("Image gallery") + " · " + items.length);
    for (const [index, item] of items.slice(0, 4).entries()) {
      const tile = document.createElement("button");
      tile.type = "button";
      tile.setAttribute("aria-haspopup", "dialog");
      tile.setAttribute("aria-label", item.label + " · " + (index + 1) + " / " + items.length);
      tile.onclick = () => {
        // WebKit doesn't focus a tapped button. Give the dialog a return target.
        tile.focus({preventScroll: true});
        show(items, index);
      };
      if (index === 3 && items.length > 4) tile.dataset.more = "+" + (items.length - 4);
      const figure = document.createElement("figure");
      figure.append(tile);
      if (item.url.title && !item.caption.textContent.trim()) item.caption.append(item.link);
      if (item.caption.textContent.trim()) figure.append(item.caption);
      grid.append(figure);
    }
    // Keep credits beyond the preview limit accessible without fetching more images.
    for (const item of items.slice(4)) {
      if (!item.url.title && !item.caption.textContent.trim()) continue;
      const row = document.createElement("div");
      row.append(item.link, " ", ...item.caption.childNodes);
      grid.append(row);
    }
    grid.loadPhotos = () => {
      delete grid.loadPhotos;
      grid.querySelectorAll("figure > button").forEach(async (tile, index) => {
        const item = items[index];
        const blob = await (item.download = download(item));
        const thumb = new Image();
        thumb.alt = item.label;
        if (blob) {
          thumb.src = URL.createObjectURL(blob);
          try {
            await thumb.decode();
            if (item.keepLabel) item.caption.prepend(item.label);
            tile.append(thumb);
            return;
          } catch {
            // Keep the link if the browser rejects a damaged image.
          } finally {
            URL.revokeObjectURL(thumb.src);
          }
        }
        // Keep the route to the rest of a large gallery even if all visible images fail.
        if (!tile.dataset.more) {
          if (item.caption.contains(item.link)) item.caption.remove();
          tile.replaceWith(item.link);
        }
      });
    };
    return grid;
  }

  function photosIn(block) {
    if (!block.matches("p, ul, ol") || block.querySelector("a[data-source-only]")) return;
    const items = [];
    // Only photo-led paragraphs and flat list items. Never move an image
    // out of running prose, or discard a citation while grouping photos.
    for (const row of block.matches("p") ? [block] : block.children) {
      const content = row.querySelector(":scope > p:only-child") || row;
      // A standalone Commons page is itself a media result. Leave citations
      // in prose and bare download URLs alone unless marked as a preview.
      const single = content.querySelector(":scope > a:only-child");
      const icon = single && leadingIcon(single);
      if (single && !single.matches("[data-photo], :has([data-photo])") &&
          !single.nextSibling?.textContent.trim() && (!single.previousSibling || icon)) {
        const url = chatPhotoURL(single.href);
        if (url && (url.title || icon)) {
          const label = content.textContent.trim();
          items.push({url, link: single, label, parts: []});
          continue;
        }
      }
      let item;
      for (const part of content.childNodes) {
        if (part.nodeType === Node.TEXT_NODE && !part.textContent.trim() && !item) continue;
        const link = part.matches?.("strong, em") ? part.querySelector(":scope > a:only-child") : part;
        if (link?.matches?.("a[data-photo], a:has(> [data-photo])")) {
          // Text between images can be part of one sentence comparing them.
          if (item?.parts.some(node => node.textContent.trim())) return;
          const photo = link.hasAttribute("data-photo") ? link : link.querySelector(":scope > [data-photo]:only-child");
          const url = photo && (chatPhotoURL(photo.dataset.photo) ||
            (observedPhotos.has(link) && new URL(photo.dataset.photo)));
          if (!url || part.textContent.trim() !== photo.textContent.trim()) return;
          item = {url, link, label: photo.textContent, parts: []};
          items.push(item);
        } else {
          if (!item || part.matches?.("ul, ol, p") || part.querySelector?.("[data-photo]")) return;
          item.parts.push(part);
        }
      }
    }
    if (!items.length) return;
    for (const item of items) {
      const caption = item.parts.map(node => node.textContent).join("").trim();
      // A bare continuation can depend on the image label as its subject.
      // Classify the caption once, so later formatting doesn't split it.
      const first = item.parts.find(
        node => node.nodeType === Node.TEXT_NODE && node.textContent.trim()
      );
      if (first && !/^\s*[·—–|]/.test(first.textContent)) {
        if (!/[·—–|]\s*$/.test(first.textContent) || !first.nextSibling?.matches?.("a")) return;
        item.keepLabel = true;
      }
      item.description = caption && caption !== item.label ? item.label + " · " + caption : item.label;
    }
    // Move the original controls only after the entire block qualifies.
    // Cloning a caption would discard its audio player's event handlers.
    for (const item of items) {
      item.caption = document.createElement("figcaption");
      const [separator, player] = item.parts;
      if (player?.matches?.(".audio-clip") && separator.nodeType === Node.TEXT_NODE &&
          /^[·—–|]$/.test(separator.textContent.trim())) item.parts.shift();
      item.caption.append(...item.parts);
    }
    return items;
  }

  // Completed sections survive transcript refreshes. Classify their links just once.
  const prepared = new WeakSet();
  function enhance(article) {
    observer.disconnect();
    // The modal lives outside the transcript. Its permissions belong to the source grid.
    if (current && !current.grid.isConnected) viewer.close();
    for (const [controller, grid] of downloads) if (!grid.isConnected) controller.abort();
    for (const reply of article.querySelectorAll(':scope > .markdown[data-kind="assistant"]:has(a[href])')) {
      if (prepared.has(reply)) continue;
      prepared.add(reply);
      let blocks = [], items = [];
      function flush() {
        if (!blocks.length) return;
        blocks[0].before(gallery(items));
        for (const block of blocks) block.remove();
        blocks = [];
        items = [];
      }
      for (const block of Array.from(reply.children)) {
        const found = photosIn(block);
        if (!found) flush();
        else {
          blocks.push(block);
          items.push(...found);
        }
      }
      flush();
    }
    for (const grid of article.querySelectorAll(".photo-grid")) {
      if (grid.loadPhotos) observer.observe(grid);
    }
  }

  function attachment(blob) {
    viewer.setAttribute("aria-label", localize("Attached image viewer"));
    image.alt = localize("Full-size attachment");
    image.hidden = false;
    image.src = URL.createObjectURL(blob);
    viewer.showModal();
  }
  return {enhance, attachment};
};

// Public clips stay ordinary links in saved Markdown, notes, code and partial replies.
// A file page is a source, never a URL to feed to the decoder.
window.chatMedia = function(stopReading, api) {
  let current;
  const audioTypes = ["audio/mpeg", "audio/ogg", "application/ogg", "audio/wav", "audio/x-wav", "audio/flac", "audio/mp4"];
  function upload(url) {
    return url.origin === "https://upload.wikimedia.org" &&
      /^\/wikipedia\/commons\/(?:[a-f0-9]\/[a-f0-9]{2}\/[^/]+\.(?:ogg|oga|wav|flac|mp3|m4a)|transcoded\/[a-f0-9]\/[a-f0-9]{2}\/[^/]+\/[^/]+\.mp3)$/i.test(url.pathname);
  }

  function recording(link) {
    if (link.protocol !== "https:") return;
    const url = new URL(link.href);
    if (url.username || url.password || /%2f|%5c/i.test(url.pathname)) return;
    url.search = url.hash = "";
    if (upload(url) || (url.origin === "https://cdn.freesound.org" &&
        /^\/previews\/\d+\/\d+_\d+-(?:hq|lq)\.mp3$/.test(url.pathname))) return {url};
    if (url.origin !== "https://commons.wikimedia.org") return;
    const match = /^\/wiki\/(?:File:|Special:(?:FilePath|Redirect\/file)\/)([^/]+\.(?:ogg|oga|wav|flac|mp3|m4a))$/i.exec(url.pathname);
    if (match) return {file: match[1]};
  }

  async function resolve(file, signal) {
    const page = await commonsPage("File:" + file, {prop: "videoinfo", viprop: "url|derivatives"}, signal);
    const [info] = page.videoinfo;
    // Prefer the site's MP3 rendition for browsers without an Ogg decoder.
    const mp3 = info.derivatives?.find(item => item.type === "audio/mpeg");
    const url = new URL(mp3?.src || info.url);
    url.search = url.hash = "";
    if (!upload(url) || url.username || url.password) throw Error("Unexpected clip source");
    return url;
  }

  function stop(error = false) {
    const clip = current;
    if (!clip) return;
    current = null;
    clip.controller.abort();
    if (clip.video) {
      clip.video.pause();
      URL.revokeObjectURL(clip.video.src);
      clip.video.remove();
      clip.button.hidden = false;
      clip.show("play", error ? localize("Video playback failed") : "");
      return;
    }
    void clip.context?.close();
    clip.show("play", error ? localize("Audio playback failed") : "");
  }

  async function toggle(button, show, target) {
    if (current?.button === button) {
      if (!current.source) return stop();
      const clip = current;
      const resume = button.dataset.state === "resume";
      show(resume ? "pause" : "resume");
      try {
        if (resume) await clip.context.resume();
        else await clip.context.suspend();
      } catch {
        if (current === clip) stop(true);
      }
      return;
    }
    stopReading();
    const controller = new AbortController();
    const clip = current = {button, show, controller};
    show("cancel", localize("Loading…"));
    const timeout = setTimeout(() => { if (current === clip) stop(true); }, 15000);
    try {
      if (target.kind === "video") {
        const video = clip.video = document.createElement("video");
        video.playsInline = video.controls = true;
        video.setAttribute("aria-label", button.textContent);
        const blob = await publicMedia(target.url, ["video/mp4", "video/webm"], controller.signal, 12000000);
        if (current !== clip) return;
        video.src = URL.createObjectURL(blob);
        video.onended = () => { if (current === clip) stop(); };
        video.onerror = () => { if (current === clip) stop(true); };
        button.before(video);
        button.hidden = true;
        show("play", "");
        await video.play();
        return;
      }
      // Start audio inside the tap, before any network awaits (iPhone).
      const context = clip.context = new AudioContext();
      await context.resume();
      let blob;
      if (target.clip) {
        const response = await api(target.clip, {signal: controller.signal});
        if (!response.ok) throw Error("Recording unavailable");
        blob = await response.blob();
      } else {
        const url = target.url || await resolve(target.file, controller.signal);
        blob = await publicMedia(url, audioTypes, controller.signal);
      }
      const buffer = await context.decodeAudioData(await blob.arrayBuffer());
      if (current !== clip) return;
      const source = clip.source = context.createBufferSource();
      source.buffer = buffer;
      source.connect(context.destination);
      source.onended = () => { if (current === clip) stop(); };
      button.style.setProperty("--duration", buffer.duration + "s");
      source.start();
      const seconds = Math.ceil(buffer.duration);
      show("pause", Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0"));
    } catch {
      if (current === clip) stop(true);
    } finally {
      clearTimeout(timeout);
    }
  }

  // CommonMark keeps a bare URL after a soft break in the preceding paragraph.
  // Split only whole media lines. Never linkify arbitrary text, code or citations.
  function mediaLines(paragraph) {
    while (paragraph.lastChild?.nodeType === Node.TEXT_NODE) {
      const text = paragraph.lastChild;
      const offset = text.data.lastIndexOf("\n") + 1;
      const raw = text.data.slice(offset).trim();
      if (!raw.startsWith("https://") || /\s/.test(raw) || !URL.canParse(raw) ||
          (!offset && text.previousSibling)) break;
      const link = document.createElement("a");
      link.href = raw;
      const photo = chatPhotoURL(raw);
      if (!photo && !recording(link)) break;
      if (photo) link.dataset.photo = raw;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      try {
        link.textContent = decodeURIComponent(link.pathname.split("/").pop())
          .replace(/^(Category|File):/i, "").replaceAll("_", " ");
      } catch { break; }
      if (!offset) {
        text.replaceWith(link);
        break;
      }
      text.deleteData(offset - 1, text.length);
      const row = document.createElement("p");
      row.append(link);
      paragraph.after(row);
      if (!text.data && text.previousSibling?.nodeName === "BR") text.previousSibling.remove();
    }
  }

  function enhance(section, media = []) {
    for (const p of section.querySelectorAll(":scope > p")) mediaLines(p);
    for (const link of section.querySelectorAll(":scope > p a[href], :scope > :is(ul,ol) li a[href]")) {
      const item = media.find(row => row.url === link.getAttribute("href"));
      if (item?.kind === "link") {
        link.dataset.sourceOnly = "";
        continue;
      }
      if (link.querySelector("[data-photo]")) continue;
      if (item?.kind === "image" && link.dataset.photo === item.url) observedPhotos.add(link);
      if (item?.kind === "document") {
        const inline = link.closest("p, li").textContent.trim() !== link.textContent.trim();
        link.classList.add("file-preview");
        if (inline) link.dataset.inline = "";
        const format = link.pathname.match(/\.([a-z0-9]{1,5})$/i)?.[1];
        link.dataset.source = (format ? format.toUpperCase() + " · " : "") + link.hostname;
        if (!inline && item.label && !item.label.includes(link.textContent.trim())) {
          const description = document.createElement("small");
          description.textContent = item.label;
          link.append(description);
        }
      }
      const target = item ? (["video", "audio"].includes(item.kind) && item) : recording(link);
      // Keep a standalone link's final punctuation in its label. A full-width
      // player would orphan it on the next line, or a gallery could miss it.
      const suffix = link.nextSibling;
      if (suffix?.nodeType === Node.TEXT_NODE && !suffix.nextSibling &&
          /^[.。?!？！]$/u.test(suffix.textContent.trim()) && (!link.previousSibling || leadingIcon(link)) &&
          (target || chatPhotoURL(link.href)?.title)) link.append(suffix);
      if (!target) continue;
      const player = document.querySelector("#audioClip").content.firstElementChild.cloneNode(true);
      const button = player.querySelector("button"), status = player.querySelector("small");
      // Keep a leading pictograph with its label on narrow screens.
      const icon = leadingIcon(link);
      const title = (icon ? icon.textContent.trim() + " " : "") + (link.textContent.trim() || link.hostname);
      icon?.remove();
      function show(state, message) {
        const action = {play: target.kind === "video" ? "Play video" : "Play recording", pause: "Pause", resume: "Resume", cancel: "Cancel"}[state];
        button.dataset.state = state;
        button.setAttribute("aria-label", localize(action) + " · " + title);
        if (message !== undefined) status.textContent = message;
        if (state === "play") button.style.removeProperty("--duration");
      }
      if (target.kind === "video") player.classList.add("video-clip");
      show("play");
      button.querySelector("span").textContent = title;
      button.onclick = () => toggle(button, show, target);
      link.replaceWith(player);
      link.setAttribute("aria-label", localize("Source") + " · " + title);
      link.title = localize("Source") + " · " + link.hostname;
      link.replaceChildren(player.lastElementChild);
      player.append(link);
    }
  }
  return {enhance, stop, check() { if (current && !current.button.isConnected) stop(); }};
};
