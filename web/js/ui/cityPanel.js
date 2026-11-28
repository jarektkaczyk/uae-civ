import { css } from "../color.js";
import { esc } from "../format.js";
import { t } from "../i18n.js";
import { isCapital } from "../world.js";
import { yieldGrid, amenities, industries, gdpRow, popLine, growthSpan, showPanel, hidePanel } from "./infoPanel.js";

// What the figure of a town covers (cities.json `area`): Dubai and Ajman show their emirate, Abu Dhabi and Al Ain
// their region of Abu Dhabi emirate.
const AREA_LABEL = {
  emirate: () => t("Emirate"), region: () => t("Region"), district: () => t("District"), community: () => t("Community"),
  city: () => t("City"), town: () => t("Town"),
};

/**
 * ctx: {w, nation, onClose, onPedia, onState(stateIndex)}
 */
export function openCityPanel(city, ctx) {
  const { w, nation } = ctx;
  const n = nation.nation;
  const owner = city.cell != null ? w.raw.owner[city.cell] : -1;
  const col = css(w.stateColor[owner] || [190, 190, 190]);

  // The city's states as links to their state panels.
  const states = (city.states || [])
    .map((abbr) => ({ abbr, i: w.raw.states.findIndex((s) => s.abbr === abbr) }))
    .map(({ abbr, i }) => (i >= 0 && ctx.onState
      ? `<button class="chip" data-state="${i}" title="${esc(t("Open {name}", { name: w.raw.states[i].name }))}">${esc(abbr)}</button>`
      : `<span class="chip">${esc(abbr)}</span>`))
    .join("");

  const growth = growthSpan(city, n);

  showPanel({
    kind: "city",
    stripe: col,
    title: city.name,
    kindLabel: AREA_LABEL[city.area]?.() ?? (city.kind === "city" ? t("City") : t("Town")),
    titleHtml: `${isCapital(city) ? `<span class="cap" title="${esc(t("Capital of the UAE"))}">\u2605</span> ` : ""}${esc(city.name)}`,
    sub: `${esc(city.full || "")}${states ? `<div class="chips">${states}</div>` : ""}`,
    headExtra: popLine(city, growth),
    sections: [
      nation.yields?.length && { title: t("Yields"), html: `<div class="yield-grid">${yieldGrid(nation, city.yields)}</div>` },
      (city.wage != null || city.unemployment != null || city.pit_per_person != null) && { title: t("Prosperity"), html: amenities(city, n) + gdpRow(city) },
      Object.keys(city.jobs || {}).length && { title: t("Workers by sector"), html: industries(city, nation) },
    ],
    foot: "",
    onClose: ctx.onClose,
    onPedia: ctx.onPedia,
    wire(panel) {
      panel.querySelectorAll("[data-state]").forEach((b) => (b.onclick = () => ctx.onState(+b.dataset.state)));
    },
  });
}

export const closeCityPanel = hidePanel;
