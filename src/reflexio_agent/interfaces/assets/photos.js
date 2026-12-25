// Only completed Markdown replies can opt into previews. Public raster paths
// are deliberately narrower than the ordinary links a reader can open.
window.chatPhotos = function(viewer, imageDimensions) {
  const image = viewer.querySelector("img"), nav = viewer.querySelector(".photo-navigation");
  const [previous, next] = nav.querySelectorAll("button");
  let current = null, start;

  function previewURL(raw) {
    if (!URL.canParse(raw)) return;
    const url = new URL(raw);
    if (url.username || url.password || url.hash) return;
    // Commons file pages and stock photo links can include tracking or
    // resizing parameters. Never forward caller-supplied query strings.
    url.search = "";
    const path = url.pathname;
    if (url.origin === "https://upload.wikimedia.org" &&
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

  async function download(url) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 12000);
    try {
      const response = await fetch(url, {
        mode: "cors", credentials: "omit", referrerPolicy: "no-referrer",
        redirect: "error", signal: controller.signal,
      });
      const type = response.headers.get("Content-Type")?.split(";")[0];
      if (!response.ok || !["image/jpeg", "image/png", "image/webp"].includes(type)) return;
      const reader = response.body.getReader(), chunks = [];
      let size = 0;
      for (;;) {
        const {done, value} = await reader.read();
        if (done) break;
        size += value.byteLength;
        if (size > 4000000) return;
        chunks.push(value);
      }
      const blob = new Blob(chunks, {type});
      const [width, height] = imageDimensions(await blob.arrayBuffer());
      if (width && height && width * height <= 16000000) return blob;
    } catch {
      // A failed request or malformed file stays an ordinary source link.
    } finally {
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
    const blob = await (item.download ?? download(item.url));
    if (current !== item) return;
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
      if (item.caption.textContent.trim()) figure.append(item.caption);
      grid.append(figure);
    }
    // Keep credits beyond the preview limit accessible without fetching more images.
    for (const item of items.slice(4)) {
      if (!item.caption.textContent.trim()) continue;
      const row = document.createElement("div");
      row.append(item.link, " ", ...item.caption.childNodes);
      grid.append(row);
    }
    grid.loadPhotos = () => {
      delete grid.loadPhotos;
      grid.querySelectorAll("figure > button").forEach(async (tile, index) => {
        const item = items[index];
        const blob = await (item.download = download(item.url));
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
        if (!tile.dataset.more) tile.replaceWith(item.link);
      });
    };
    return grid;
  }

  function photosIn(block) {
    if (!block.matches("p, ul, ol")) return;
    const items = [];
    // Only photo-led paragraphs and flat list items. Never move an image
    // out of running prose, or discard a citation while grouping photos.
    for (const row of block.matches("p") ? [block] : block.children) {
      const content = row.querySelector(":scope > p:only-child") || row;
      let item;
      for (const part of content.childNodes) {
        if (part.nodeType === Node.TEXT_NODE && !part.textContent.trim() && !item) continue;
        const link = part.matches?.("strong, em") ? part.querySelector(":scope > a:only-child") : part;
        if (link?.matches?.("a[data-photo], a:has(> [data-photo])")) {
          // Text between images can be part of one sentence comparing them.
          if (item?.caption.textContent.trim()) return;
          const photo = link.hasAttribute("data-photo") ? link : link.querySelector(":scope > [data-photo]:only-child");
          const url = photo && previewURL(photo.dataset.photo);
          if (!url || part.textContent.trim() !== photo.textContent.trim()) return;
          item = {url, link, label: photo.textContent, caption: document.createElement("figcaption")};
          items.push(item);
        } else {
          if (!item || part.matches?.("ul, ol, p") || part.querySelector?.("[data-photo]")) return;
          item.caption.append(part.cloneNode(true));
        }
      }
    }
    if (!items.length) return;
    for (const item of items) {
      const caption = item.caption.textContent.trim();
      // A bare continuation can depend on the image label as its subject.
      // Classify the caption once, so later formatting doesn't split it.
      const first = Array.from(item.caption.childNodes).find(
        node => node.nodeType === Node.TEXT_NODE && node.textContent.trim()
      );
      if (first && !/^\s*[·—–|]/.test(first.textContent)) {
        if (!/[·—–|]\s*$/.test(first.textContent) || !first.nextSibling?.matches?.("a")) return;
        item.keepLabel = true;
      }
      item.description = caption && caption !== item.label ? item.label + " · " + caption : item.label;
    }
    return items;
  }

  function enhance(article) {
    observer.disconnect();
    for (const reply of article.querySelectorAll(':scope > .markdown[data-kind="assistant"]:has([data-photo])')) {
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
