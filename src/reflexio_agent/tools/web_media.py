"""Bounded public resource hints from an already authorized top-level document."""

import re
from typing import TypeGuard
from urllib.parse import urlsplit

import httpx

# Both browser drivers evaluate this fixed function. No extra navigation, requests,
# child frames, form values, or script execution for discovery.
SCAN = r"""kind => {
  const rows = [], seen = new Set();
  const clean = s => typeof s === "string" ? s.replace(/\s+/g, " ").trim().slice(0, 150) : "";
  function add(type, raw, label, detail) {
    if (!raw || typeof raw !== "string" || raw.length > 1024 ||
        (kind !== type && kind !== "all") || rows.length >= 64) return;
    let url;
    try { url = new URL(raw, document.baseURI); } catch { return; }
    if (url.protocol !== "https:" || url.username || url.password || seen.has(url.href)) return;
    if (url.origin === "https://cdn.shopify.com" && /^\?v=\d+$/.test(url.search)) url.search="";
    seen.add(url.href);
    rows.push({kind:type, url:url.href, label:clean(label), detail:clean(detail)});
  }
  const types = {audio:"audio", video:"video", image:"image", application:"document"};
  const captions = el => el.closest("figure")?.querySelector("figcaption")?.textContent;
  for (const el of Array.from(document.querySelectorAll(
      "audio,video,audio source,video source,a[href],img"
  )).slice(0, 3000)) {
    if (el.closest("[hidden],[aria-hidden=true],nav,footer")) continue;
    const node = el.localName === "source" ? el.parentElement : el;
    const label = node.getAttribute("aria-label") || node.title;
    if (node.localName === "a") {
      const group = node.closest("h1,h2,h3,h4,h5,h6");
      const name = clean(label || node.textContent);
      const path = node.pathname;
      let type = types[node.type?.split("/")[0]];
      if (type === "video" || /\.(webm|mp4|mov|ogv)$/i.test(path)) type = "video";
      else if (/\.(mp3|wav|ogg|oga|m4a|flac)$/i.test(path) ||
          /^audio\s+s?\d+\b/i.test(name)) type = "audio";
      else if (/\.(jpe?g|png|webp)$/i.test(path)) type = "image";
      else if (/\.(pdf|docx?|xlsx?|pptx?|csv|txt|odt|epub)$/i.test(path) ||
               node.hasAttribute("download")) type = "document";
      if (type) add(type, node.href, name || node.querySelector("img")?.alt,
                    group?.textContent || captions(node));
    } else if (node.localName === "img") {
      const w = Number(node.getAttribute("width")) || node.naturalWidth;
      const h = Number(node.getAttribute("height")) || node.naturalHeight;
      if ((w && w < 80) || (h && h < 60)) continue;
      add("image", node.currentSrc || node.src || node.dataset.src,
          node.alt || label, captions(node));
    } else add(node.localName, el.src, label || node.textContent, captions(node));
  }
  for (const meta of document.querySelectorAll('meta[property^="og:"]')) {
    const key = meta.getAttribute("property").split(":");
    if (key.length === 2 && types[key[1]]) add(types[key[1]], meta.content, document.title);
  }
  let budget = 300;
  function read(value, depth) {
    if (!value || typeof value !== "object" || depth > 8 || --budget < 0) return;
    const type = {ImageObject:"image", AudioObject:"audio", VideoObject:"video",
      DigitalDocument:"document",
      MediaObject:types[value.encodingFormat?.split?.("/")[0]]}[value["@type"]];
    if (type) add(type, value.contentUrl, value.name || value.caption, value.description);
    for (const child of Object.values(value)) read(child, depth+1);
  }
  const metadata = document.querySelectorAll('script[type="application/ld+json"]');
  for (const script of Array.from(metadata).slice(0,8)) {
    if (script.textContent.length <= 64000) {
      try { read(JSON.parse(script.textContent), 0); } catch {}
    }
  }
  return {title:clean(document.title), rows};
}"""

KINDS = ("image", "audio", "video", "document")
PLOS = re.compile(
    r"https://journals\.plos\.org/plos[a-z]+/article/file\?type=supplementary"
    r"&id=10\.1371/journal\.[a-z]+\.\d+\.sa\d+"
)


def requested(args):
    kind = args.get("media")
    return kind if args["op"] in ("inspect", "open") and kind in (*KINDS, "all") else None


def safe_link(url) -> TypeGuard[str]:
    if not isinstance(url, str) or len(url) > 768 or re.search(r'[\s\\<>"\x00-\x1f]', url):
        return False
    if re.search(r"%2f|%5c|%2e|/\.\.?/", url, re.I):
        return False
    if PLOS.fullmatch(url):
        return True
    # No signed query strings, embedded credentials, nonstandard ports, LAN
    # names, IP literals or fragments. A link is NOT permission to fetch it.
    if not re.fullmatch(r"https://(?:[a-z0-9-]+\.)+[a-z]{2,}/[^?#]+", url):
        return False
    return not urlsplit(url).netloc.endswith(
        (".internal", ".localhost", ".local", ".lan", ".home.arpa")
    )


def observation(text, scan, args):
    """Keep the candidate list small enough to reach the model without paging."""
    rows = scan.get("rows")
    title = scan.get("title")
    candidates = []
    seen = set()
    query = str(args.get("query", ""))[:120].casefold().strip()
    for row in rows[:64] if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        url, kind = row.get("url"), row.get("kind")
        if (
            kind not in KINDS
            or requested(args) not in (kind, "all")
            or not safe_link(url)
            or url in seen
        ):
            continue
        seen.add(url)
        labels = [
            v[:150].strip() for v in (row.get("label"), row.get("detail")) if isinstance(v, str)
        ]
        if len(labels) == 2 and labels[1].startswith(labels[0]):
            labels.pop(0)
        label = " ".join(dict.fromkeys(labels)).strip()[:180] or url.split("/")[-1][:80]
        candidates.append({"kind": kind, "label": label, "url": url})
    if query:
        # An exact caption should not compete with an unrelated attachment
        # from the same paper. Fall back to partial matches for broader queries.
        exact = re.compile(r"(?<!\w)" + re.escape(query) + r"(?!\w)")
        matches = [item for item in candidates if exact.search(item["label"].casefold())]
        if matches:
            candidates = matches
        else:
            words = query.split()
            candidates.sort(
                key=lambda row: sum(w in row["label"].casefold() for w in words), reverse=True
            )
    if not candidates:
        return {
            "media": [],
            "page": text[:1200],
            "hint": "No public matches. For dynamic pages open normally, then inspect with media.",
        }
    return {
        "media": candidates[:6],
        "page": title[:150] if isinstance(title, str) and title else text[:600],
    }


def model_view(result):
    """Avoid copying long asset URLs through the model. Keep labels and credit domains."""
    return {
        **result,
        "media": [
            {
                "ref": row["ref"],
                "kind": row["kind"],
                "label": row["label"],
                "host": urlsplit(row["url"]).netloc,
            }
            for row in result["media"]
        ],
    }


def register(result, refs):
    """Bind selection to this turn. Keep the actual links in the journal."""
    for row in result["media"]:
        ref = next((key for key, item in refs.items() if item["url"] == row["url"]), None)
        row["ref"] = ref or f"media:{len(refs) + 1}"
        refs[row["ref"]] = row


def expand(reply, refs):
    """Resolve selections in prose, leaving code examples and citations alone."""

    def resolve(match):
        label, ref = match.groups()
        if not ref:  # Inline code.
            return match[0]
        resource = refs.get(ref)
        if not resource:
            return label
        image = "!" if resource["kind"] == "image" else ""
        return f"{image}[{label}](<{resource['url']}>)"

    lines = reply.split("\n")
    fence = ""
    for index, line in enumerate(lines):
        if match := re.match(r"^ {0,3}(\x60{3,}|~{3,})", line):
            if not fence:
                fence = match[1]
            elif match[1].startswith(fence) and not line[match.end() :].strip():
                fence = ""
        if fence or line.startswith(("    ", "\t")) or "(media:" not in line:
            continue
        lines[index] = re.sub(
            r"\x60+[^\x60]*\x60+|(?<!\\)!?\[([^\[\]]+)\]\((media:\d+)\)", resolve, line
        )
    return "\n".join(lines)


def resources(event):
    data = event.get("data")
    if event["kind"] == "tool_result" and isinstance(data, dict) and data.get("tool") == "browser":
        result = data.get("result")
        if isinstance(result, dict) and isinstance(result.get("media"), list):
            return result["media"]
    return []


def selections(events):
    """An assistant reply can select only resources observed in its own run."""
    available = {}
    for event in events:
        run = event.get("run")
        if event["kind"] == "assistant" and run is not None:
            body = str(event["data"])
            for row in available.pop(run, {}).values():
                if any(
                    part in body for part in ("](<" + row["url"] + ">)", "](" + row["url"] + ")")
                ):
                    yield event, row
        for row in resources(event):
            if (
                isinstance(row, dict)
                and safe_link(row.get("url"))
                and row.get("kind") in KINDS
                and isinstance(row.get("label"), str)
                and re.fullmatch(r"media:\d+", str(row.get("ref")))
            ):
                available.setdefault(run, {})[row["url"]] = row


def previews(events, session, rules):
    """Expose only known public catalogs. Never turn an arbitrary page URL into a load."""
    policy = None
    for event, row in selections(events):
        url, kind = row["url"], row["kind"]
        if policy is None:
            policy = rules.read()
        origin = "https://" + urlsplit(url).netloc
        item = {"kind": kind, "url": url}
        # Do not let a legacy extension heuristic override the observation.
        if policy["sites"].get(origin, policy["browser_default"]) == "block" or (
            kind == "video" and not url.lower().endswith((".mp4", ".webm"))
        ):
            item["kind"] = "link"
        elif kind == "audio" and PLOS.fullmatch(url):
            item["clip"] = f"/{session}/audio/{event['id']}/{row['ref']}"
        elif kind == "document":
            item["label"] = row["label"]
        elif not (
            (
                kind == "image"
                and url.startswith(
                    ("https://cdn.shopify.com/s/files/", "https://images-assets.nasa.gov/image/")
                )
            )
            or (
                kind == "video"
                and url.startswith(
                    (
                        "https://interactive-examples.mdn.mozilla.net/media/cc0-videos/",
                        "https://upload.wikimedia.org/wikipedia/commons/",
                        "https://images-assets.nasa.gov/video/",
                    )
                )
            )
            or (
                kind == "audio"
                and url.startswith("https://interactive-examples.mdn.mozilla.net/media/cc0-audio/")
            )
        ):
            continue
        event.setdefault("media", []).append(item)


def supplement(events, event_id, ref, rules):
    """Anonymous, bounded playback for a selected PLOS WAV. No URL input from clients."""
    target = next(
        (
            row["url"]
            for event, row in selections(events)
            if event["id"] == event_id
            and row.get("ref") == ref
            and row["kind"] == "audio"
            and PLOS.fullmatch(row["url"])
        ),
        None,
    )
    if not target:
        raise ValueError
    publisher = "https://journals.plos.org"
    # PLOS issues short-lived signed redirects. Keep them out of chat and logs.
    storage = "https://corpus-prod.f505aadad1e46610c8f8563037eb3c4b.r2.cloudflarestorage.com"

    def check():
        if (
            rules.website_decision(publisher) == "block"
            or rules.website_decision(storage) == "block"
        ):
            raise ValueError

    check()
    try:
        with httpx.Client(
            trust_env=False, timeout=6, headers={"accept-encoding": "identity"}
        ) as client:
            with client.stream("GET", target) as response:
                location = response.headers.get("location", "")
                if response.status_code != 302 or not location.startswith(
                    storage + "/10.1371/journal."
                ):
                    raise ValueError
            check()
            client.cookies.clear()
            with client.stream("GET", location) as response:
                size = int(response.headers.get("content-length", "0"))
                if (
                    response.status_code != 200
                    or not 0 < size <= 4_000_000
                    or response.headers.get("content-type", "").split(";")[0]
                    not in ("audio/wav", "audio/x-wav")
                ):
                    raise ValueError
                data = bytearray()
                for block in response.iter_raw():
                    if len(data) + len(block) > size:
                        raise ValueError
                    data.extend(block)
                check()
                if len(data) == size and data.startswith(b"RIFF") and data[8:12] == b"WAVE":
                    return bytes(data)
    except httpx.HTTPError:
        pass
    raise ValueError("Recording unavailable.")
