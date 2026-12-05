// Where stock is lost, on a map (T53, FR-38). The idea comes from location-data products:
// every site as a dot, sized and coloured by what happens there, and a click for the details.
//
// Each warehouse is a circle: bigger means more money lost, the colour shows its highest risk
// score. Transfer routes are lines between warehouses; the ones detection flagged for arriving
// short are drawn thick in the warning colour. Clicking a warehouse fills the panel on the right.
//
// The map itself comes from Leaflet, a small free map library, through react-leaflet (its React
// version). The background "tiles" (the map pictures) come from OpenStreetMap's own tile
// server, which needs no account or key, only the credit line on the map (NFR-19). Its usage
// policy allows light use like this PoC's. The tiles keep their own colours. Without internet
// the dots, lines and panel still work, on a blank background.
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { useEffect, useMemo, useState } from "react";
import {
  CircleMarker,
  MapContainer,
  Marker,
  Polyline,
  TileLayer,
  Tooltip,
  useMap,
} from "react-leaflet";
import { useApi } from "../api";
import {
  formatMoney,
  formatMoneyShort,
  formatNumber,
  formatPercent,
  lossByPattern,
  patternLabel,
  patternShort,
} from "../format";
import { useNames } from "../names";
import { Status } from "./Panel";

const REFRESH_MS = 30000;
const WARNING = "#ff5000"; // the one strong colour: high risk, and routes arriving short
const TILES = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const ATTRIBUTION =
  '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';

// The risk bands the dots are coloured by, darkest for the riskiest.
const RISK_BANDS = [
  { min: 0.8, colour: WARNING, label: "80% or more", short: "80%+" },
  { min: 0.5, colour: "#39393b", label: "50 to 79%", short: "50–79%" },
  {
    min: 0,
    colour: "#9e9ea0",
    label: "under 50%, or not scored",
    short: "Under 50%",
  },
];

const riskColour = (risk) =>
  RISK_BANDS.find((band) => (risk ?? 0) >= band.min).colour;

// The halo grows with the square root of the money lost, so its area (what the eye compares)
// grows in step with the money. 10 px for nothing lost, up to 40 px for the biggest loss.
const radius = (value, biggest) =>
  10 + 30 * Math.sqrt(biggest > 0 ? (value ?? 0) / biggest : 0);

// "$121,428" -> "$121K", short enough for a label on the map.
const compactMoney = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  notation: "compact",
  maximumFractionDigits: 0,
});

// Text that goes into the pin's HTML is escaped, so a name can never break the page.
const escapeHtml = (text) =>
  String(text).replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );

// A map pin drawn with HTML and CSS (a Leaflet "divIcon"): a teardrop in the risk colour, with
// a short label beside it. The icon's anchor is the pin's tip, so the tip sits exactly on the
// warehouse. The selected warehouse's pin is a little bigger, with a white ring.
function pinIcon(warehouse, selected) {
  const label = escapeHtml(warehouse.city ?? warehouse.warehouse_id);
  const money = escapeHtml(compactMoney.format(warehouse.lost_value ?? 0));
  const size = selected ? 34 : 28;
  return L.divIcon({
    className: `wh-marker${selected ? " is-selected" : ""}`,
    html:
      `<span class="wh-pin" style="--pin:${riskColour(warehouse.top_risk)};--size:${size}px">` +
      `<span class="wh-pin-hole"></span></span>` +
      `<span class="wh-label"><strong>${label}</strong> ${money}</span>`,
    iconSize: [size, size],
    // The tip of the teardrop: centred horizontally, at the bottom.
    iconAnchor: [size / 2, size],
  });
}

export default function MapSection() {
  const { data, error, loading } = useApi("/map", REFRESH_MS);
  const [selectedId, setSelectedId] = useState(null);

  const warehouses = useMemo(
    () =>
      (data?.warehouses ?? []).filter(
        (w) => w.latitude != null && w.longitude != null,
      ),
    [data],
  );
  const byId = useMemo(
    () => new Map(warehouses.map((w) => [w.warehouse_id, w])),
    [warehouses],
  );
  const biggest = Math.max(0, ...warehouses.map((w) => w.lost_value));
  const routes = data?.routes ?? [];
  const pairs = useMemo(() => routePairs(routes), [routes]);
  const approximate = warehouses.some((w) => w.location_from_city);

  // The warehouses by money lost, biggest first: the panel's arrows step through them (D5).
  const order = useMemo(
    () =>
      [...warehouses]
        .sort((a, b) => b.lost_value - a.lost_value)
        .map((w) => w.warehouse_id),
    [warehouses],
  );
  // Until someone clicks, show the warehouse that lost the most.
  const shown = byId.get(selectedId) ?? byId.get(order[0]);

  return (
    // E4: the top bar already names the page, so the map takes the whole panel, with one short
    // line on how to use it.
    <section className="panel map-page">
      <p className="tab-intro">
        Click a pin for that warehouse's details. Orange lines are transfer
        routes arriving short.
      </p>
      <Status loading={loading} error={error}>
        <div className="map-layout">
          <div className="map-frame">
            <MapContainer
              className="map"
              center={[38, -96]}
              zoom={4}
              scrollWheelZoom={false}
              attributionControl
            >
              <TileLayer url={TILES} attribution={ATTRIBUTION} maxZoom={19} />
              <FitToWarehouses warehouses={warehouses} />
              <FocusOn warehouse={selectedId ? byId.get(selectedId) : null} />
              <NoLeafletCredit />
              {/* One line per pair of warehouses, along real roads (T61). Drawn in three layers so
                the important ones end up on top: faint background routes, then the selected
                warehouse's routes, then the routes arriving short. */}
              {[0, 1, 2].map((layer) =>
                pairs
                  .filter(
                    (pair) => routeLayer(pair, shown?.warehouse_id) === layer,
                  )
                  .map((pair) => (
                    <RouteLine
                      key={pair.key}
                      pair={pair}
                      byId={byId}
                      selectedId={shown?.warehouse_id}
                    />
                  )),
              )}
              {/* A pale halo under each warehouse shows the size of its loss. It ignores clicks, so
                it never gets in the way of the pins. */}
              {warehouses.map((w) => (
                <CircleMarker
                  key={`halo-${w.warehouse_id}`}
                  center={[w.latitude, w.longitude]}
                  radius={radius(w.lost_value, biggest)}
                  interactive={false}
                  pathOptions={{
                    stroke: false,
                    fillColor: riskColour(w.top_risk),
                    fillOpacity: 0.18,
                  }}
                />
              ))}
              {/* The pin marks the exact spot; its label names the city and the loss. */}
              {warehouses.map((w) => (
                <Marker
                  key={w.warehouse_id}
                  position={[w.latitude, w.longitude]}
                  icon={pinIcon(w, shown?.warehouse_id === w.warehouse_id)}
                  zIndexOffset={
                    shown?.warehouse_id === w.warehouse_id ? 1000 : 0
                  }
                  eventHandlers={{ click: () => setSelectedId(w.warehouse_id) }}
                >
                  {/* D5: a preview on hover, before you click. */}
                  <Tooltip
                    direction="top"
                    offset={[0, -30]}
                    className="pin-preview"
                  >
                    <strong>{w.name ?? w.warehouse_id}</strong>
                    <span>
                      {formatMoney(w.lost_value)} lost · highest risk{" "}
                      {w.top_risk == null ? "–" : formatPercent(w.top_risk)}
                    </span>
                  </Tooltip>
                </Marker>
              ))}
            </MapContainer>
            {approximate && (
              <p className="map-note">
                Pins sit at city centres until the next pipeline run publishes
                each warehouse's location.
              </p>
            )}
            <Legend />
          </div>
          {shown ? (
            <WarehouseSummary
              warehouse={shown}
              routes={routes}
              byId={byId}
              order={order}
              onSelect={setSelectedId}
            />
          ) : (
            <p className="muted">No warehouses with a location yet.</p>
          )}
        </div>
      </Status>
    </section>
  );
}

// The API lists each direction separately (W1 -> W4 and W4 -> W1). On the map both run along
// the same road, so they become one "pair": its two directions, whether either arrives short,
// and the road between them.
function routePairs(routes) {
  const byKey = new Map();
  for (const route of routes) {
    const ends = [route.from_warehouse_id, route.to_warehouse_id].sort();
    const key = ends.join("|");
    const pair = byKey.get(key) ?? {
      key,
      ends,
      directions: [],
      path: null,
      roadKm: null,
    };
    pair.directions.push(route);
    if (!pair.path && route.path) {
      // Store the road running from the first end to the second, whichever direction this is.
      pair.path =
        route.from_warehouse_id === ends[0]
          ? route.path
          : [...route.path].reverse();
      pair.roadKm = route.road_km;
    }
    byKey.set(key, pair);
  }
  return [...byKey.values()].map((pair) => ({
    ...pair,
    short: pair.directions.some((d) => d.short),
  }));
}

// Which layer a pair is drawn in: 2 = arriving short (always on top, orange), 1 = touches the
// selected warehouse (dark), 0 = everything else (faint background).
function routeLayer(pair, selectedId) {
  if (pair.short) return 2;
  return pair.ends.includes(selectedId) ? 1 : 0;
}

const ROUTE_STYLE = {
  0: { color: "#707072", weight: 1.5, opacity: 0.25 },
  1: { color: "#39393b", weight: 2.5, opacity: 0.75 },
  2: { color: WARNING, weight: 5, opacity: 0.95 },
};

// One pair of warehouses as a line along the real road (or a straight line if no road route
// is saved for it). Hovering shows both directions' transfers and the road distance.
function RouteLine({ pair, byId, selectedId }) {
  const [a, b] = pair.ends.map((id) => byId.get(id));
  if (!a || !b) return null;
  const positions = pair.path ?? [
    [a.latitude, a.longitude],
    [b.latitude, b.longitude],
  ];
  return (
    <Polyline
      positions={positions}
      pathOptions={{
        ...ROUTE_STYLE[routeLayer(pair, selectedId)],
        lineJoin: "round",
      }}
    >
      <Tooltip sticky>
        <strong>
          {a.city} ↔ {b.city}
        </strong>
        {pair.roadKm ? ` · ${formatNumber(pair.roadKm)} km by road` : ""}
        {pair.directions.map((route) => (
          <div key={`${route.from_warehouse_id}-${route.to_warehouse_id}`}>
            {byId.get(route.from_warehouse_id)?.city} →{" "}
            {byId.get(route.to_warehouse_id)?.city}:{" "}
            {route.short
              ? `${route.short_transfers} transfers arrived short, ${formatNumber(route.units_lost)} units lost`
              : `${route.recent_transfers} transfers in the last 30 days, none flagged`}
          </div>
        ))}
      </Tooltip>
    </Polyline>
  );
}

// Zooms the map so every warehouse fits, once the data has arrived. "useMap" gives this small
// component the Leaflet map it sits inside.
//
// Leaflet measures its box once, when it starts. If the page is still laying out at that moment
// (fonts loading, the panel arriving), it measures the wrong size and zooms out far too much.
// So this asks it to measure again ("invalidateSize") before fitting, and repeats both
// whenever the box changes size, which a ResizeObserver (a browser feature that reports size
// changes) tells it.
// When a warehouse is picked (by its pin or the panel's arrows), the map glides to it, so its
// pin is always in view. Only the centre moves; the zoom stays as the person left it.
function FocusOn({ warehouse }) {
  const map = useMap();
  const lat = warehouse?.latitude;
  const lng = warehouse?.longitude;
  useEffect(() => {
    if (lat == null || lng == null) return;
    map.panTo([lat, lng], {
      animate: true,
      duration: 0.6,
      easeLinearity: 0.25,
    });
  }, [map, lat, lng]);
  return null;
}

function FitToWarehouses({ warehouses }) {
  const map = useMap();
  const key = warehouses.map((w) => w.warehouse_id).join(",");
  useEffect(() => {
    if (warehouses.length === 0) return undefined;
    const points = warehouses.map((w) => [w.latitude, w.longitude]);
    const fit = () => {
      map.invalidateSize();
      map.fitBounds(points, { padding: [48, 48], maxZoom: 6 });
    };
    fit();
    const observer = new ResizeObserver(fit);
    observer.observe(map.getContainer());
    return () => observer.disconnect();
    // Only when the set of warehouses changes, not on every refresh.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map, key]);
  return null;
}

// Leaflet adds its own name and a small flag in front of the map credit. Its licence does not
// require that, so it is removed. The OpenStreetMap credit after it stays: OpenStreetMap's
// licence requires it to be shown with the map.
function NoLeafletCredit() {
  const map = useMap();
  useEffect(() => {
    map.attributionControl?.setPrefix(false);
  }, [map]);
  return null;
}

// The legend, in three small groups: what the pin's colour, the halo and the lines mean.
function Legend() {
  return (
    <div className="map-legend" aria-label="Map legend">
      <div className="legend-group">
        <span className="legend-title">Pin · highest risk</span>
        {RISK_BANDS.map((band) => (
          <span className="map-legend-item" key={band.label}>
            <span
              className="map-legend-pin"
              style={{ "--pin": band.colour }}
              aria-hidden="true"
            />
            {band.short}
          </span>
        ))}
      </div>
      <div className="legend-group">
        <span className="legend-title">Halo</span>
        <span className="map-legend-item">
          <span className="map-legend-size" aria-hidden="true" />
          Money lost
        </span>
      </div>
      <div className="legend-group">
        <span className="legend-title">Routes</span>
        <span className="map-legend-item">
          <span className="map-legend-line" aria-hidden="true" />
          Arriving short
        </span>
        <span className="map-legend-item">
          <span
            className="map-legend-line map-legend-line-selected"
            aria-hidden="true"
          />
          Selected warehouse
        </span>
      </div>
    </div>
  );
}

// "#2 of 5" as five small dots with the rank lit: the position reads at a glance.
function RankMeter({ rank, count, label }) {
  if (rank == null) return null;
  return (
    <div className="rank-meter" title={`${label}: #${rank} of ${count}`}>
      <span className="rank-meter-label">{label}</span>
      <span className="rank-meter-dots" aria-hidden="true">
        {Array.from({ length: count }, (_, i) => (
          <span
            key={i}
            className={`rank-dot${i + 1 === rank ? " is-on" : ""}`}
          />
        ))}
      </span>
      <span className="rank-meter-value">
        #{rank}
        <span className="map-rank-of"> of {count}</span>
      </span>
    </div>
  );
}

// T63: what each "outside or inside?" reading says. The API decides which one applies, by
// comparing the site's loss per 1,000 visits and its area crime with the other warehouses.
const AREA_READINGS = {
  outside:
    "High loss for its activity, in one of our higher-crime areas: check outside theft first " +
    "(fences, gates, cameras).",
  inside:
    "High loss for its activity, in one of our lower-crime areas: look inside first (staff, " +
    "process, paperwork).",
  low: "Low loss for its activity, so the area is shown for context only.",
};

// T63: the city's real property-crime rate, set against the US average, with its source.
function AreaContext({ crime, reading }) {
  return (
    <section className="summary-section">
      <h4>Area context</h4>
      <p className="summary-visits">
        <strong>{formatNumber(Math.round(crime.rate))}</strong> property crimes
        per 100,000 people · {crime.ratio_to_us.toFixed(1)}× the US average
      </p>
      {reading && (
        <p className="area-reading" data-reading={reading}>
          {AREA_READINGS[reading]}
        </p>
      )}
      <p className="summary-footnote">
        {crime.agency}, {crime.year}. Source: FBI Crime Data Explorer. A hint
        for where to look, not a finding.
      </p>
    </section>
  );
}

// The panel next to the map (D5): one warehouse as a small analytics view. Its header steps to
// the previous or next warehouse (ordered by money lost); then the loss and where it came from,
// the key facts, how the site ranks for activity and loss per visit, its riskiest products and
// any transfer routes arriving short.
function WarehouseSummary({ warehouse, routes, byId, order, onSelect }) {
  const { product } = useNames();
  const id = warehouse.warehouse_id;
  const { data: risks } = useApi(`/risk-scores?warehouse_id=${id}&limit=3`);
  const { data: findings } = useApi(`/findings?warehouse_id=${id}&limit=500`);
  // While the next warehouse loads, the hooks still hold the previous one's rows: keep only
  // rows that belong to this warehouse, so nothing from the last one flashes up (D6).
  const ownFindings = useMemo(
    () => (findings ?? []).filter((f) => f.warehouse_id === id),
    [findings, id],
  );
  const ownRisks = (risks ?? []).filter((r) => r.warehouse_id === id);
  // In the same fixed pattern order as the overview's chart (E2), counted the same way.
  const breakdown = useMemo(() => lossByPattern(ownFindings), [ownFindings]);
  const breakdownTotal = breakdown.reduce((sum, b) => sum + b.value, 0);
  const rankedCount = [...byId.values()].filter(
    (w) => w.activity_rank != null,
  ).length;
  const position = order.indexOf(id);
  const step = (delta) =>
    onSelect(order[(position + delta + order.length) % order.length]);
  const shortRoutes = routes.filter(
    (r) => r.short && (r.from_warehouse_id === id || r.to_warehouse_id === id),
  );
  const nameOf = (wid) => byId.get(wid)?.name ?? wid;

  return (
    <aside className="map-summary" aria-live="polite">
      <div className="summary-body" key={id}>
        <div className="summary-head">
          <div className="summary-head-text">
            <p className="map-summary-kicker">{warehouse.city}</p>
            <h3 className="map-summary-title">{warehouse.name ?? id}</h3>
          </div>
          {order.length > 1 && (
            <div className="summary-nav">
              <button
                type="button"
                onClick={() => step(-1)}
                aria-label="Previous warehouse"
              >
                ‹
              </button>
              <span>
                {position + 1}/{order.length}
              </span>
              <button
                type="button"
                onClick={() => step(1)}
                aria-label="Next warehouse"
              >
                ›
              </button>
            </div>
          )}
        </div>

        {warehouse.loss_rate_rank === 1 && (
          <span className="summary-flag">
            Loses the most for how busy it is
          </span>
        )}

        <p className="map-summary-value">
          {formatMoney(warehouse.lost_value)} <span>lost</span>
        </p>

        {breakdownTotal > 0 && (
          <div className="summary-breakdown">
            <div
              className="share-bar summary-share"
              role="img"
              aria-label="Loss by pattern"
            >
              {breakdown.map((b) => (
                <span
                  key={b.pattern}
                  className="share-seg"
                  data-pattern={b.pattern}
                  style={{ flexGrow: b.value }}
                  title={`${patternLabel(b.pattern)}: ${formatMoney(b.value)}`}
                />
              ))}
            </div>
            <ul className="summary-rows">
              {breakdown.map((b) => (
                <li key={b.pattern}>
                  <span
                    className="row-key"
                    data-pattern={b.pattern}
                    title={patternLabel(b.pattern)}
                  >
                    {patternShort(b.pattern)}
                  </span>
                  <span className="summary-num">
                    {formatMoneyShort(b.value)}
                  </span>
                  <span className="summary-sub">
                    {formatPercent(b.value / breakdownTotal)}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}

        <dl className="map-facts">
          <div>
            <dt>Units lost</dt>
            <dd>{formatNumber(warehouse.lost_units)}</dd>
          </div>
          <div>
            <dt>Products short</dt>
            <dd>{formatNumber(warehouse.findings)}</dd>
          </div>
          <div>
            <dt>Live alerts</dt>
            <dd>{formatNumber(warehouse.alerts)}</dd>
          </div>
          <div>
            <dt>Highest risk</dt>
            <dd>
              {warehouse.top_risk == null
                ? "–"
                : formatPercent(warehouse.top_risk)}
            </dd>
          </div>
        </dl>

        {/* T60: how the site ranks among the warehouses, from estimated site activity. */}
        {warehouse.weekly_visits != null && (
          <section className="summary-section">
            <h4>Site activity</h4>
            <p className="summary-visits">
              <strong>{formatNumber(warehouse.weekly_visits)}</strong> visits a
              week · {formatMoney(warehouse.loss_per_1000_visits)} lost per
              1,000 visits
            </p>
            <RankMeter
              rank={warehouse.activity_rank}
              count={rankedCount}
              label="Busiest"
            />
            <RankMeter
              rank={warehouse.loss_rate_rank}
              count={rankedCount}
              label="Loss rate"
            />
            <p className="summary-footnote">
              Estimated from anonymous visit data.
            </p>
          </section>
        )}

        {/* T63: the real crime rate where the site is, as context for where to look first. */}
        {warehouse.area_crime && (
          <AreaContext
            crime={warehouse.area_crime}
            reading={warehouse.area_reading}
          />
        )}

        <section className="summary-section">
          <h4>Riskiest products, next 30 days</h4>
          {ownRisks.length ? (
            <ul className="summary-risks">
              {ownRisks.map((r) => (
                <li key={r.product_id}>
                  <span className="summary-risk-name">
                    {product(r.product_id) ?? r.product_id}
                  </span>
                  <span className="bar">
                    <span>{formatPercent(r.risk_score)}</span>
                    <span className="bar-track">
                      <span
                        className="bar-fill"
                        style={{ width: formatPercent(r.risk_score) }}
                      />
                    </span>
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted small">No risk scores yet.</p>
          )}
        </section>

        {shortRoutes.length > 0 && (
          <section className="summary-section">
            <h4>Transfers arriving short</h4>
            <ul className="summary-rows">
              {shortRoutes.map((r) => (
                <li key={`${r.from_warehouse_id}-${r.to_warehouse_id}`}>
                  <span className="row-key row-key-route">
                    {nameOf(r.from_warehouse_id)} → {nameOf(r.to_warehouse_id)}
                  </span>
                  <span className="summary-num">
                    {formatNumber(r.units_lost)}
                  </span>
                  <span className="summary-sub">units</span>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </aside>
  );
}
