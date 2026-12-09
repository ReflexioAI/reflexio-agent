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
  const labels = days.map(day => new Intl.DateTimeFormat(undefined, {
    weekday: "short", month: "short", day: "numeric", timeZone: "UTC"
  }).format(new Date(day.date + "T00:00:00Z")));
  const precipitation = day => day.precipitation == null ? "—" : day.precipitation + "%";
  const source = "Source: " + data.source_name + " · Daily precipitation probability";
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
    const column = (width, item) => ({type: "Column", width, items: [item], verticalContentAlignment: "Center"});
    const rows = days.map((day, index) => {
      const icon = forecastIcons.has(day.icon) ? day.icon : "not-available";
      return {type: "ColumnSet", separator: true, columns: [
        column(1, text(labels[index])),
        column("26px", {type: "Image", url: "/assets/weather/" + icon + ".svg", altText: ""}),
        column(1.3, text(day.condition)),
        column(1.4, text(day.low + " / " + day.high + unit, {id: "range" + index})),
        column("40px", text(precipitation(day), {wrap: false, horizontalAlignment: "Right"}))
      ]};
    });
    const card = new sdk.AdaptiveCard();
    card.hostConfig = new sdk.HostConfig({fontFamily: "inherit", separator: {lineThickness: 1, lineColor: "#40808080"}});
    card.parse({type: "AdaptiveCard", version: "1.5", body: [
      text(location, {weight: "Bolder", size: "Large"}),
      text(days.length + "-day forecast · " + unit),
      text(labels[0] + " · " + days[0].condition + " · High " + days[0].high + unit +
        " / Low " + days[0].low + unit, {weight: "Bolder"}),
      ...rows, text(source, {size: "Small"})
    ]});
    const panel = card.render();
    panel.classList.add("forecast-card");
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
      card.getElementById("range" + i).renderedElement.append(track);
    });
    return panel;
  } catch {
    fallback.textContent = [location, ...days.map((day, i) =>
      [labels[i], day.condition, day.low + " / " + day.high + unit, precipitation(day)].join(" · ")), source].join("\n");
    fallback.style.whiteSpace = "pre-line";
    return fallback;
  }
}
