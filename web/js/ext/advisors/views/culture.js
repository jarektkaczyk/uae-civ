// Culture advisor: the UAE's World Heritage property, nature, landmarks and places of worship.
import { esc } from "../core/util.js";
import { int } from "../core/fmt.js";
import { createTable } from "../core/table.js";
import { section, tiles, segmented } from "../core/view.js";
import { focusPoint } from "../core/frame.js";
import { t } from "../../../i18n.js";

const KIND = {
  unesco: { label: t("World Heritage"), color: "#c9a45c" },
  natural: { label: t("Nature"), color: "#6e9a3c" },
  landmark: { label: t("Landmark"), color: "#c46a4f" },
  sacred: { label: t("Place of worship"), color: "#b9b39a" },
};

const RULE_TITLE = () => ({
  unesco_property: t("World Heritage"), natural_site: t("Nature"), landmark: t("Landmarks"), worship: t("Places of worship"),
});
const RULE_TEXT = () => ({
  unesco_property: t("The World Heritage property in the UAE: the Cultural Sites of Al Ain."),
  natural_site: t("The highest mountains, the wetland of Ras Al Khor, the Liwa dunes and Sir Bani Yas."),
  landmark: t("Records, museums, forts and old quarters named in published lists of the emirates' heritage."),
  worship: t("Mosques that stand as national landmarks. They are marked quietly."),
});

export async function mount(ctx) {
  const { app, el, link } = ctx;
  const places = await app.loadData("wonders");
  if (!places) {
    el.innerHTML = `<p class="adv-empty pad">${esc(t("No heritage data is available."))}</p>`;
    return {};
  }
  const all = (places.wonders || []).map((site, index) => ({ ...site, key: site.id || String(index), label: t(site.name), shortLabel: t(site.short || site.name) }));
  const count = (kind) => all.filter((site) => site.kind === kind).length;
  el.insertAdjacentHTML("beforeend", tiles([
    { label: t("World Heritage"), value: int(count("unesco")), sub: t("marked sites") },
    { label: t("Nature"), value: int(count("natural")), sub: t("marked sites") },
    { label: t("Landmarks"), value: int(count("landmark")), sub: t("marked sites") },
  ]));

  const rulesBody = section(el, { title: t("What appears on the map") });
  const titles = RULE_TITLE(), texts = RULE_TEXT();
  rulesBody.insertAdjacentHTML("beforeend", (places.rules || []).map((rule) => `<p class="adv-note"><b>${esc(titles[rule.id] || rule.id)}:</b> ${esc(texts[rule.id] || "")}</p>`).join(""));

  const siteBody = section(el, { title: t("Heritage sites and landmarks") });
  let kind = "all";
  segmented(siteBody, {
    label: t("Show"),
    value: kind,
    options: [{ value: "all", label: t("All") }, ...Object.entries(KIND).map(([value, item]) => ({ value, label: item.label }))],
    onChange: (value) => { kind = value; draw(); },
  });
  const table = createTable(siteBody, {
    caption: t("Marked sites"), search: t("Search places"), rank: false, maxHeight: 390, rows: [],
    searchText: (r) => `${r.label} ${r.shortLabel} ${r.name}`,
    columns: [
      { key: "name", label: t("Place"), align: "l", width: "minmax(0,1.8fr)", value: (r) => r.label, html: (r) => `<span class="dot" style="background:${KIND[r.kind]?.color || "#aaa"}"></span>${esc(r.label)}` },
      { key: "kind", label: t("Type"), align: "l", width: "minmax(0,1fr)", value: (r) => KIND[r.kind]?.label, text: (r) => KIND[r.kind]?.label || r.kind },
    ],
    sort: { key: "kind", dir: "asc" },
    onHover: (r) => link.hover(r ? { cells: new Set([r.cell]), dimOthers: true, label: r.label } : null),
    onClick: (r) => focusPoint(app, r.x, r.y, Math.min(app.cam.maxScale, Math.max(app.cam.scale, (app.cam.fitScale || 1) * 3.2))),
  });
  function draw() {
    table.setRows(kind === "all" ? all : all.filter((site) => site.kind === kind));
  }
  draw();

  return {
    onMapHover(event) {
      if (event.layer === "wonders" && event.item?.data?.id) table.setHot(event.item.data.id);
    },
  };
}
