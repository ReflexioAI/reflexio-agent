// Paste, drop, and the file picker share one preview and outgoing attachment.
function createAttachments() {
  const chat = document.querySelector("#chat"), input = document.querySelector("#attach");
  const chip = document.querySelector("#attachment");
  const preview = document.querySelector("#attachmentPreview");
  const remove = document.querySelector("#removeAttachment");
  const status = document.querySelector("#attachmentStatus");
  const info = document.querySelector("#attachmentInfo"), doc = document.querySelector("#attachmentDocument");
  let staged = null, previewUrl = null;

  const uploadLimit = 1000000;
  let preparing = null, lastPreparation = Promise.resolve();

  async function fitImage(file) {
    const url = URL.createObjectURL(file);
    const image = new Image();
    image.decoding = "async";
    try {
      // Read the intrinsic dimensions before requesting decoded pixels.
      await new Promise((resolve, reject) => {
        image.onload = resolve;
        image.onerror = () => reject(Error("Could not read this image. Try another file."));
        image.src = url;
      });
      const {naturalWidth: width, naturalHeight: height} = image;
      if (!width || !height || width * height > 32000000) {
        throw Error("Choose an image up to 32 megapixels.");
      }
      const canvas = document.createElement("canvas");
      let scale = Math.min(1, 2048 / Math.max(width, height));
      for (;;) {
        canvas.width = Math.max(1, Math.round(width * scale));
        canvas.height = Math.max(1, Math.round(height * scale));
        const ctx = canvas.getContext("2d");
        ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
        const blob = await new Promise(resolve => canvas.toBlob(resolve, "image/webp", 0.9));
        if (!blob) throw Error("Could not prepare this image. Try another file.");
        if (blob.size <= uploadLimit) return blob;
        scale *= 0.75;
      }
    } finally {
      image.removeAttribute("src");
      URL.revokeObjectURL(url);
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
  async function stage(files) {
    const chosen = Array.from(files);
    clear();
    chip.hidden = false;
    remove.hidden = false;
    if (chosen.length !== 1) {
      status.textContent = "Attach one file at a time.";
      return;
    }
    const original = chosen[0];
    let file = original;
    const isImage = ["image/png", "image/jpeg", "image/webp"].includes(file.type)
      || /\.(png|jpe?g|webp)$/i.test(file.name);
    if (isImage && !file.size) {
      status.textContent = "Choose a non-empty image.";
      return;
    }
    if (file.size > (isImage ? 20000000 : 16000)) {
      status.textContent = isImage ? "Choose an image up to 20 MB." : "Choose text up to 16 KB.";
      return;
    }
    if (isImage && file.size > uploadLimit) {
      status.textContent = "Preparing image…";
      const task = lastPreparation.then(() => preparing === task ? fitImage(file) : null);
      lastPreparation = task.then(() => {}, () => {});
      preparing = task;
      try {
        file = await task;
        if (preparing !== task || !file) return;
      } catch (error) {
        if (preparing === task) status.textContent = error.message || "Could not prepare this image.";
        return;
      } finally {
        // A removed or replaced attachment must never reappear.
        if (preparing === task) preparing = null;
      }
    }
    staged = {file, isImage};
    status.textContent = original.name || (isImage ? "Pasted image" : "Attached file");
    info.textContent = (isImage ? "Image" : "Text file") + " · " +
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

  async function message(text) {
    if (preparing) {
      const task = preparing;
      const file = await task.catch(() => null);
      if (!file || staged?.file !== file) throw Error(status.textContent || "Attachment changed.");
    }
    if (!staged && !chip.hidden) throw Error(status.textContent);
    if (!staged) return {text};
    const {file, isImage} = staged;
    if (isImage) {
      const image = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result.split(",")[1]);
        reader.onerror = () => reject(Error("Could not read the image."));
        reader.readAsDataURL(file);
      });
      return {text: text.trim() ? text : "Review the attached image.", image};
    }
    let content;
    try {
      content = new TextDecoder("utf-8", {fatal: true}).decode(await file.arrayBuffer());
      if (content.includes("\0")) throw Error();
    } catch {
      throw Error("Choose a UTF-8 text file.");
    }
    return {text: text + "\n" + file.name + "\n" + content};
  }
  return {clear, message};
}
