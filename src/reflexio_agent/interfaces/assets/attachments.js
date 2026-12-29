/* exported createAttachments */
// Paste, drop, and the file picker share one preview and outgoing attachment.
function createAttachments() {
  const chat = document.querySelector("#chat"), input = document.querySelector("#attach");
  const chip = document.querySelector("#attachment");
  const preview = document.querySelector("#attachmentPreview");
  const remove = document.querySelector("#removeAttachment");
  const status = document.querySelector("#attachmentStatus");
  const info = document.querySelector("#attachmentInfo"), doc = document.querySelector("#attachmentDocument");
  let staged = null, previewUrl = null;

  const uploadLimit = 1000000, documentLimit = 10000000;
  let preparing = null, lastPreparation = Promise.resolve();

  // Inspect encoded dimensions before asking the browser to allocate decoded pixels.
  function imageDimensions(buffer) {
    const bytes = new DataView(buffer);
    const u8 = n => bytes.getUint8(n), u16 = n => bytes.getUint16(n);
    const tag = n => String.fromCharCode(...new Uint8Array(buffer, n, 4));
    if (bytes.getUint32(0) === 0x89504e47 && bytes.getUint32(4) === 0x0d0a1a0a &&
        tag(12) === "IHDR") return [bytes.getUint32(16), bytes.getUint32(20)];
    if (tag(0) === "RIFF" && tag(8) === "WEBP") {
      if (tag(12) === "VP8X") {
        const le24 = n => bytes.getUint16(n, true) + (u8(n + 2) << 16);
        return [1 + le24(24), 1 + le24(27)];
      }
      if (tag(12) === "VP8L" && u8(20) === 0x2f) {
        const bits = bytes.getUint32(21, true);
        return [1 + (bits & 0x3fff), 1 + ((bits >>> 14) & 0x3fff)];
      }
      if (tag(12) === "VP8 ") {
        return [bytes.getUint16(26, true) & 0x3fff, bytes.getUint16(28, true) & 0x3fff];
      }
    }
    if (u16(0) === 0xffd8) {
      let offset = 2;
      while (offset < buffer.byteLength && u8(offset) === 0xff) {
        while (u8(offset) === 0xff) offset++;
        const marker = u8(offset++);
        if (marker === 0xda || marker === 0xd9) break;
        const length = u16(offset);
        if (length < 2 || offset + length > buffer.byteLength) break;
        if (marker >= 0xc0 && marker <= 0xcf && ![0xc4, 0xc8, 0xcc].includes(marker)) {
          return [u16(offset + 5), u16(offset + 3)];
        }
        offset += length;
      }
    }
    throw Error(localize("Choose a PNG, JPEG or WebP image."));
  }

  async function fitImage(file) {
    const [encodedWidth, encodedHeight] = imageDimensions(await file.arrayBuffer());
    if (!encodedWidth || !encodedHeight || encodedWidth * encodedHeight > 32000000) {
      throw Error(localize("Choose an image up to 32 megapixels."));
    }
    const image = await createImageBitmap(file);
    try {
      const {width, height} = image;
      const canvas = document.createElement("canvas");
      let scale = Math.min(1, 2048 / Math.max(width, height));
      for (;;) {
        canvas.width = Math.max(1, Math.round(width * scale));
        canvas.height = Math.max(1, Math.round(height * scale));
        const ctx = canvas.getContext("2d");
        ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
        const blob = await new Promise(resolve => canvas.toBlob(resolve, "image/webp", 0.9));
        if (!blob) throw Error(localize("Could not prepare this image. Try another file."));
        if (blob.size <= uploadLimit) return blob;
        scale *= 0.75;
      }
    } finally {
      image.close();
    }
  }

  function clear() {
    preparing = null;
    staged = null;
    chip.hidden = true;
    input.value = "";
    status.textContent = "";
    info.textContent = "";
    doc.setAttribute("hidden", "");
    preview.hidden = remove.hidden = true;
    preview.removeAttribute("src");
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = null;
  }
  async function stage(files, interfaceSource = false) {
    const chosen = Array.from(files);
    clear();
    chip.hidden = false;
    remove.hidden = false;
    if (chosen.length !== 1) {
      status.textContent = localize("Attach one file at a time.");
      return;
    }
    const original = chosen[0];
    let file = original;
    const isImage = ["image/png", "image/jpeg", "image/webp"].includes(file.type)
      || /\.(png|jpe?g|webp)$/i.test(file.name);
    const isDocument = /\.(pdf|docx)$/i.test(file.name);
    if (isImage && !file.size) {
      status.textContent = localize("Choose a non-empty image.");
      return;
    }
    if (isDocument && file.size > documentLimit) {
      status.textContent = localize("Choose a PDF or Word document up to 10 MB.");
      return;
    }
    if (!isDocument && file.size > (isImage ? 20000000 : interfaceSource ? 500000 : 16000)) {
      status.textContent = isImage ? localize("Choose an image up to 20 MB.") : localize("Choose text up to 16 KB.");
      return;
    }
    if (isImage && file.size > uploadLimit) {
      status.textContent = localize("Preparing image…");
      const task = lastPreparation.then(() => preparing === task ? fitImage(file) : null);
      lastPreparation = task.then(() => {}, () => {});
      preparing = task;
      try {
        file = await task;
        if (preparing !== task || !file) return;
      } catch (error) {
        if (preparing === task) status.textContent = error.message || localize("Could not prepare this image.");
        return;
      } finally {
        // A removed or replaced attachment must never reappear.
        if (preparing === task) preparing = null;
      }
    }
    staged = {file, isImage, isDocument, interfaceSource};
    status.textContent = original.name || (isImage ? localize("Pasted image") : localize("Attached file"));
    info.textContent = localize(isImage ? "Image" : isDocument ? "Document" : "Text file") + " · " +
      (file.size < 1000 ? file.size + " B" : Math.ceil(file.size / 1000) + " KB");
    doc.toggleAttribute("hidden", isImage);
    if (isImage) {
      previewUrl = URL.createObjectURL(file);
      preview.src = previewUrl;
      preview.hidden = false;
    }
  }

  chat.querySelector("form").addEventListener("paste", event => {
    if (!event.clipboardData) return;
    const files = Array.from(event.clipboardData.files);
    if (!files.length) {
      for (const item of event.clipboardData.items) {
        const file = item.kind === "file" && item.getAsFile();
        if (file) files.push(file);
      }
    }
    if (!files.length) return;
    event.preventDefault();
    stage(files);
  });
  input.onchange = () => { if (input.files.length) stage(input.files); };
  remove.onclick = () => { clear(); input.focus(); };
  window.addEventListener("dragover", event => {
    if (!event.dataTransfer.types.includes("Files")) return;
    event.preventDefault();
    const overChat = chat.contains(event.target);
    event.dataTransfer.dropEffect = overChat ? "copy" : "none";
    chat.classList.toggle("file-drag", overChat);
  });
  window.addEventListener("dragleave", event => {
    if (!event.relatedTarget || !chat.contains(event.relatedTarget)) chat.classList.remove("file-drag");
  });
  window.addEventListener("drop", event => {
    if (!event.dataTransfer.types.includes("Files")) return;
    event.preventDefault();
    chat.classList.remove("file-drag");
    if (chat.contains(event.target)) stage(event.dataTransfer.files);
  });

  async function message(text, pending) {
    if (preparing) {
      const task = preparing;
      const file = await task.catch(() => null);
      if (!file || staged?.file !== file) throw Error(status.textContent || localize("Attachment changed."));
    }
    if (!staged && !chip.hidden) throw Error(status.textContent);
    if (!staged) return {text};
    const {file, isImage, isDocument} = staged;
    // Keep the exact file in memory until the host has journaled the prompt.
    if (pending) {
      pending.file = file;
      pending.interfaceSource = staged.interfaceSource;
    }
    if (isImage || isDocument) {
      const encoded = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result.split(",")[1]);
        reader.onerror = () => reject(Error(localize(isImage ? "Could not read the image." : "Could not read the document.")));
        reader.readAsDataURL(file);
      });
      return isImage
        ? {text: text.trim() ? text : "Review the attached image.", image: encoded}
        : {text: text.trim() ? text : "Review the attached file.", document: file.name, document_data: encoded};
    }
    let content;
    try {
      content = new TextDecoder("utf-8", {fatal: true}).decode(await file.arrayBuffer());
      if (content.includes("\0")) throw Error();
    } catch {
      throw Error(localize("Choose a UTF-8 text file."));
    }
    // Learning treats the tagged block as attached material, not the user's own words.
    // The random tag keeps file content from closing the block early.
    const tag = Array.from(crypto.getRandomValues(new Uint8Array(8)), b => b.toString(16).padStart(2, "0")).join("");
    const name = file.name.replace(/[\r\n]+/g, " ");
    return {text: `${text}\n\n[Attached file ${tag}: ${name}]\n${content}\n[End of attached file ${tag}]`, document: file.name};
  }
  return {clear, message, stage, imageDimensions, busy: () => Boolean(staged || preparing)};
}
