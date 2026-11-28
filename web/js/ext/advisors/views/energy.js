// Energy and water advisor: operating power plants (energy.json) and desalination plants (resources.json).
// The energy extension draws the power plants ("Power plants" in the Map menu); this view lists them.
import { esc, fin } from "../core/util.js";
import { mw, int } from "../core/fmt.js";
import { barList, shareBar, stackedBars } from "../core/charts.js";
import { createTable } from "../core/table.js";
import { section, tiles, chips } from "../core/view.js";
import { focusPoint } from "../core/frame.js";
import { t } from "../../../i18n.js";
import { COLORS } from "../../energy/index.js";
import { TECH_LABEL } from "../../energy/strings.js";

// Columns of energy.json plants.rows.
const X = 0, Y = 1, TECH = 2, MW = 3, OP = 6, NAME = 8, CELL = 9;
const DESAL_COLOR = "#2a8fae";

export async function mount(ctx) {
  const { app, el, link } = ctx;
  const doc = await app.loadData("energy");
  const res = app.data.resources;
  if (!doc && !res) {
    el.innerHTML = `<p class="adv-empty pad">${esc(t("No energy and resource data is available."))}</p>`;
    return {};
  }
  const emirates = app.data.states || [];
  const owner = app.data.world?.owner || [];
  const techs = doc?.techs || [];
  const plants = (doc?.plants?.rows || []).filter((r) => r[OP] && fin(r[MW]));
  const desal = (res?.items || []).filter((it) => it.type === "desalination");
  const emirateName = (idx) => emirates[idx]?.name || "-";

  const byTech = {};
  for (const r of plants) byTech[techs[r[TECH]]] = (byTech[techs[r[TECH]]] || 0) + r[MW];
  const totalMW = Object.values(byTech).reduce((a, b) => a + b, 0);
  el.insertAdjacentHTML("beforeend", tiles([
    { label: t("Power capacity"), value: mw(totalMW), sub: t.plural(plants.length, { one: "{n} plant", other: "{n} plants" }) },
    { label: t("Desalination plants"), value: int(desal.length), sub: t("mapped sites") },
  ]));

  const mixBody = section(el, { title: t("Capacity by source") });
  const mix = Object.entries(byTech).sort((a, b) => b[1] - a[1]).map(([tech, v]) => ({
    key: tech, label: TECH_LABEL[tech] || tech, value: v, color: COLORS[tech], text: mw(v),
    sub: t.plural(plants.filter((r) => techs[r[TECH]] === tech).length, { one: "{n} plant", other: "{n} plants" }),
  }));
  shareBar(mixBody, { parts: mix, legend: false });
  barList(mixBody, { rows: mix, ariaLabel: t("Capacity by source") });

  const placeBody = section(el, { title: t("Power capacity by emirate") });
  const placeRows = emirates.map((s, idx) => {
    const u = doc?.units?.[s.fips] || {};
    return { key: s.abbr, label: s.name, idx, parts: u.by_tech || {}, total: u.mw || 0, text: mw(u.mw || 0) };
  }).filter((r) => r.total > 0).sort((a, b) => b.total - a.total);
  stackedBars(placeBody, {
    rows: placeRows, keys: techs.filter((k) => byTech[k]).map((k) => ({ key: k, label: TECH_LABEL[k] || k, color: COLORS[k] })), fmt: mw,
    ariaLabel: t("Power capacity by emirate"),
    onHover: (x) => link.hover(x ? { states: new Set([x.row.idx]), dimOthers: true, label: x.row.label } : null),
  });

  const rows = [
    ...plants.map((r) => ({ kind: "plant", name: r[NAME] || t("Power plant"), type: TECH_LABEL[techs[r[TECH]]] || techs[r[TECH]], value: r[MW], x: r[X], y: r[Y], place: emirateName(owner[r[CELL]]) })),
    ...desal.map((it) => ({ kind: "desal", name: it.name, type: t("Desalination plant"), value: null, x: it.x, y: it.y, place: emirates.find((s) => s.abbr === it.state)?.name || "-" })),
  ];
  const sitesBody = section(el, { title: t("Power and desalination sites") });
  const filter = { plant: true, desal: true };
  chips(sitesBody, {
    label: t("Types"),
    items: [
      { key: "plant", label: t("Power plants"), color: COLORS.gas, count: plants.length },
      { key: "desal", label: t("Desalination plants"), color: DESAL_COLOR, count: desal.length },
    ],
    onChange: (on) => { filter.plant = on.has("plant"); filter.desal = on.has("desal"); apply(); },
  });
  const table = createTable(sitesBody, {
    caption: t("Mapped resource sites"), search: t("Search sites and operators"), rank: true, maxHeight: 320,
    searchText: (r) => `${r.name} ${r.type}`,
    rows: [],
    columns: [
      { key: "name", label: t("Site"), align: "l", width: "minmax(0,1.7fr)", value: (r) => r.name, html: (r) => esc(r.name) },
      { key: "type", label: t("Type"), align: "l", width: "minmax(0,1fr)", value: (r) => r.type, text: (r) => r.type },
      { key: "place", label: t("Emirate"), align: "l", width: "90px", value: (r) => r.place, text: (r) => r.place },
      { key: "value", label: t("Size"), value: (r) => r.value, text: (r) => (fin(r.value) ? mw(r.value) : "-") },
    ],
    sort: { key: "value", dir: "desc" },
    onClick: (r) => focusPoint(app, r.x, r.y, Math.min(app.cam.maxScale, Math.max(app.cam.scale, (app.cam.fitScale || 1) * 3.2))),
  });
  function apply() {
    table.setRows(rows.filter((r) => filter[r.kind]));
    ctx.setResourceFilter(filter.desal ? null : { types: new Set() });
    ctx.setShowResources(filter.desal);
  }
  apply();
  return {};
}
