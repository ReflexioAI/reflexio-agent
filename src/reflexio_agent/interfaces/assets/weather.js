/* exported renderForecast */
// Tool results supply values only. Layout, icons and all card elements are local.
const forecastIcons = new Set(["clear-day", "partly-cloudy-day", "overcast", "fog",
  "drizzle", "rain", "snow", "thunderstorms", "not-available"]);
let forecastLibrary;

function loadForecastLibrary() {
  if (!forecastLibrary) forecastLibrary = new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = "/assets/weather/adaptivecards.min.js";
    script.onload = () => resolve(window.AdaptiveCards);
    script.onerror = () => { forecastLibrary = undefined; reject(new Error("Forecast layout unavailable")); };
    document.head.append(script);
  });
  return forecastLibrary;
}

async function renderForecast(data) {
  const {days, location, unit} = data;
  const labels = days.map(day => new Intl.DateTimeFormat(document.documentElement.lang, {
    weekday: "short", month: "short", day: "numeric", timeZone: "UTC"
  }).format(new Date(day.date + "T00:00:00Z")));
  const precipitation = day => day.precipitation == null ? "—" : day.precipitation + "%";
  const source = localize("Source: {source} · Daily precipitation probability").replace("{source}", () => data.source_name);
  const fallback = document.createElement("div");
  try {
    const sdk = await loadForecastLibrary();
    sdk.AdaptiveCard.onProcessMarkdown = (text, output) => {
      const span = document.createElement("span");
      span.textContent = text;
      output.outputHtml = span.innerHTML;
      output.didProcess = true;
    };
    const text = (value, extra = {}) => ({type: "TextBlock", text: value, wrap: true, ...extra});
    const node = (tag, value, className) => {
      const element = document.createElement(tag);
      element.textContent = value;
      element.className = className;
      return element;
    };
    const image = day => {
      const icon = document.createElement("img");
      icon.src = "/assets/weather/" + (forecastIcons.has(day.icon) ? day.icon : "not-available") + ".svg";
      icon.alt = "";
      return icon;
    };
    const dateFormat = new Intl.DateTimeFormat(document.documentElement.lang, {month: "short", day: "numeric", timeZone: "UTC"});
    const dateRange = dateFormat.formatRange(new Date(days[0].date), new Date(days.at(-1).date));
    const card = new sdk.AdaptiveCard();
    card.hostConfig = new sdk.HostConfig({fontFamily: "inherit"});
    card.parse({type: "AdaptiveCard", version: "1.5", body: [
      text(location + " · " + dateRange, {size: "Small"}),
    ]});
    const panel = card.render();
    panel.classList.add("forecast-card");
    const first = days[0];
    const hero = node("div", "", "forecast-hero");
    const details = node("div", "", "forecast-details");
    details.append(node("strong", first.condition + " · " + localize("Forecast high"), ""), node("span", localize("Low {temperature}").replace("{temperature}", first.low + unit), ""));
    hero.append(image(first), node("strong", first.high + unit, "forecast-high"), details);
    hero.setAttribute("aria-label", labels[0] + " " + localize("Forecast high").toLowerCase() + " " + first.high + unit);
    panel.append(hero);
    const minimum = Math.min(...days.map(day => day.low));
    const maximum = Math.max(...days.map(day => day.high));
    days.forEach((day, i) => {
      const track = document.createElement("div");
      track.className = "forecast-track";
      track.setAttribute("aria-hidden", "true");
      const bar = document.createElement("span");
      const scale = maximum - minimum;
      bar.style.left = (scale ? 100 * (day.low - minimum) / scale : 50) + "%";
      bar.style.right = (scale ? 100 * (maximum - day.high) / scale : 50) + "%";
      track.append(bar);
      const row = node("div", "", "forecast-day");
      const condition = node("span", "", "forecast-condition");
      condition.append(image(day), node("span", day.condition, ""));
      row.append(node("time", labels[i], ""), condition, node("span", day.low + "°", "forecast-low"),
        track, node("strong", day.high + "°", ""), node("span", precipitation(day), "forecast-rain"));
      panel.append(row);
    });
    panel.append(node("small", source, "forecast-source"));
    if (document.documentElement.dataset.snapshotWidget) {
      const save = node("button", localize("Save to widget"), "forecast-widget");
      save.type = "button";
      save.dataset.widgetSnapshot = [location, labels[0], first.condition, first.low + "–" + first.high + unit, precipitation(first)].join(" · ").slice(0, 200);
      panel.append(save);
    }
    const group = document.createElement("div");
    group.append(node("h3", localize("{count}-day weather forecast").replace("{count}", days.length), "forecast-title"), panel);
    return group;
  } catch {
    fallback.textContent = [location, ...days.map((day, i) =>
      [labels[i], day.condition, day.low + " / " + day.high + unit, precipitation(day)].join(" · ")), source].join("\n");
    fallback.style.whiteSpace = "pre-line";
    return fallback;
  }
}
