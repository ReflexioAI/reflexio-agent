// The file picker and file drops share the same staged attachment.
function createAttachments() {
  const chat = document.querySelector("#chat"), input = document.querySelector("#attach");
  const chip = document.querySelector("#attachment");
  const preview = document.querySelector("#attachmentPreview");
  const remove = document.querySelector("#removeAttachment");
  const status = document.querySelector("#attachmentStatus");
  let staged = null, previewUrl = null;

  function clear() {
    staged = null;
    chip.hidden = true;
    input.value = "";
    status.textContent = "";
    preview.hidden = remove.hidden = true;
    preview.removeAttribute("src");
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = null;
  }
  function stage(files) {
    const chosen = Array.from(files);
    clear();
    chip.hidden = false;
    remove.hidden = false;
    if (chosen.length !== 1) {
      status.textContent = "Attach one file at a time.";
      return;
    }
    const file = chosen[0];
    const isImage = ["image/png", "image/jpeg", "image/webp"].includes(file.type)
      || /\.(png|jpe?g|webp)$/i.test(file.name);
    if (isImage && !file.size) {
      status.textContent = "Choose a non-empty image.";
      return;
    }
    if (file.size > (isImage ? 1000000 : 16000)) {
      status.textContent = isImage ? "Choose an image up to 1 MB." : "Choose text up to 16 KB.";
      return;
    }
    staged = {file, isImage};
    status.textContent = file.name;
    if (isImage) {
      previewUrl = URL.createObjectURL(file);
      preview.src = previewUrl;
      preview.hidden = false;
    }
  }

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
