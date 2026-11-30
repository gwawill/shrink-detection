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
// policy allows light use like this PoC's. styles.css turns the tiles grey (and dark in dark
// mode) with a CSS filter, so the map matches the page. Without internet the dots, lines and
// panel still work, on a blank background.
import "leaflet/dist/leaflet.css";
import { useEffect, useMemo, useState } from "react";
import { CircleMarker, MapContainer, Polyline, TileLayer, Tooltip, useMap } from "react-leaflet";
import { useApi } from "../api";
import { formatMoney, formatNumber, formatPercent, patternLabel } from "../format";
import { useNames } from "../names";
import Panel from "./Panel";

const REFRESH_MS = 30000;
const WARNING = "#ff5000"; // the one strong colour: high risk, and routes arriving short
const TILES = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const ATTRIBUTION =
  '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';

// The risk bands the dots are coloured by, darkest for the riskiest.
const RISK_BANDS = [
  { min: 0.8, colour: WARNING, label: "80% or more" },
  { min: 0.5, colour: "#39393b", label: "50 to 79%" },
  { min: 0, colour: "#9e9ea0", label: "under 50%, or not scored" },
];

const riskColour = (risk) => RISK_BANDS.find((band) => (risk ?? 0) >= band.min).colour;

// Dot size grows with the square root of the money lost, so the area (what the eye compares)
// grows in step with the money. 8 px for nothing lost, up to 34 px for the biggest loss.
const radius = (value, biggest) => 8 + 26 * Math.sqrt(biggest > 0 ? (value ?? 0) / biggest : 0);

export default function MapSection() {
  const { data, error, loading } = useApi("/map", REFRESH_MS);
  const [selectedId, setSelectedId] = useState(null);
  const dark = useDarkMode();

  const warehouses = useMemo(
    () => (data?.warehouses ?? []).filter((w) => w.latitude != null && w.longitude != null),
    [data],
  );
  const byId = useMemo(() => new Map(warehouses.map((w) => [w.warehouse_id, w])), [warehouses]);
  const biggest = Math.max(0, ...warehouses.map((w) => w.lost_value));
  const routes = data?.routes ?? [];
  const approximate = warehouses.some((w) => w.location_from_city);

  // Until someone clicks, show the warehouse that lost the most.
  const shown =
    byId.get(selectedId) ?? [...warehouses].sort((a, b) => b.lost_value - a.lost_value)[0];

  return (
    <Panel
      title="Where stock is lost on the map"
      subtitle="Each warehouse sized by the money it has lost and coloured by its highest risk. Lines are transfer routes; orange ones arrive short."
      loading={loading}
      error={error}
    >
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
            {routes
              .filter((r) => !r.short)
              .map((r) => (
                <RouteLine
                  key={`${r.from_warehouse_id}-${r.to_warehouse_id}`}
                  route={r}
                  byId={byId}
                />
              ))}
            {routes
              .filter((r) => r.short)
              .map((r) => (
                <RouteLine
                  key={`${r.from_warehouse_id}-${r.to_warehouse_id}`}
                  route={r}
                  byId={byId}
                />
              ))}
            {warehouses.map((w) => (
              <CircleMarker
                key={w.warehouse_id}
                center={[w.latitude, w.longitude]}
                radius={radius(w.lost_value, biggest)}
                pathOptions={{
                  color: shown?.warehouse_id === w.warehouse_id ? (dark ? "#fff" : "#111") : "#fff",
                  weight: shown?.warehouse_id === w.warehouse_id ? 3 : 1.5,
                  fillColor: riskColour(w.top_risk),
                  fillOpacity: 0.9,
                }}
                eventHandlers={{ click: () => setSelectedId(w.warehouse_id) }}
              >
                <Tooltip direction="top" offset={[0, -6]}>
                  {w.name ?? w.warehouse_id} · {formatMoney(w.lost_value)} lost
                </Tooltip>
              </CircleMarker>
            ))}
          </MapContainer>
          {approximate && (
            <p className="map-note">
              Dots sit at city centres until the next pipeline run publishes each warehouse's
              location.
            </p>
          )}
          <Legend />
        </div>
        {shown ? (
          <WarehouseSummary warehouse={shown} routes={routes} byId={byId} />
        ) : (
          <p className="muted">No warehouses with a location yet.</p>
        )}
      </div>
    </Panel>
  );
}

// A transfer route as a line. Short ones are thick and orange, the rest thin and grey.
function RouteLine({ route, byId }) {
  const from = byId.get(route.from_warehouse_id);
  const to = byId.get(route.to_warehouse_id);
  if (!from || !to) return null;
  const options = route.short
    ? { color: WARNING, weight: 4, opacity: 0.95 }
    : { color: "#9e9ea0", weight: 1.5, opacity: 0.55 };
  return (
    <Polyline
      positions={[
        [from.latitude, from.longitude],
        [to.latitude, to.longitude],
      ]}
      pathOptions={options}
    >
      <Tooltip sticky>
        {from.name} → {to.name}:{" "}
        {route.short
          ? `${route.short_transfers} transfers arrived short, ${formatNumber(route.units_lost)} units lost`
          : `${route.recent_transfers} transfers in the last 30 days, none flagged`}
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

function Legend() {
  return (
    <div className="map-legend" aria-label="Map legend">
      <span className="map-legend-item">
        <span className="map-legend-size" aria-hidden="true" />
        Bigger dot: more money lost
      </span>
      {RISK_BANDS.map((band) => (
        <span className="map-legend-item" key={band.label}>
          <span className="map-legend-dot" style={{ background: band.colour }} aria-hidden="true" />
          Highest risk {band.label}
        </span>
      ))}
      <span className="map-legend-item">
        <span className="map-legend-line" aria-hidden="true" />
        Transfers arriving short
      </span>
    </div>
  );
}

// The panel next to the map: one warehouse's losses, patterns, top risks, alerts and routes.
function WarehouseSummary({ warehouse, routes, byId }) {
  const { product } = useNames();
  const { data: risks } = useApi(`/risk-scores?warehouse_id=${warehouse.warehouse_id}&limit=3`);
  const shortRoutes = routes.filter(
    (r) =>
      r.short &&
      (r.from_warehouse_id === warehouse.warehouse_id ||
        r.to_warehouse_id === warehouse.warehouse_id),
  );
  const nameOf = (id) => byId.get(id)?.name ?? id;

  return (
    <aside className="map-summary" aria-live="polite">
      <p className="map-summary-kicker">{warehouse.city}</p>
      <h3 className="map-summary-title">{warehouse.name ?? warehouse.warehouse_id}</h3>
      <p className="map-summary-value">
        {formatMoney(warehouse.lost_value)} <span>lost</span>
      </p>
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
          <dd>{warehouse.top_risk == null ? "–" : formatPercent(warehouse.top_risk)}</dd>
        </div>
      </dl>

      <h4>Loss patterns</h4>
      {warehouse.patterns.length > 0 ? (
        <ul className="map-list">
          {warehouse.patterns.map((pattern) => (
            <li key={pattern}>
              <span className="chip" data-pattern={pattern}>
                {patternLabel(pattern)}
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted small">No known pattern explains its losses.</p>
      )}

      <h4>Riskiest products, next 30 days</h4>
      {risks?.length ? (
        <ul className="map-list">
          {risks.map((r) => (
            <li key={r.product_id}>
              <span>{product(r.product_id) ?? r.product_id}</span>
              <strong>{formatPercent(r.risk_score)}</strong>
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted small">No risk scores yet.</p>
      )}

      {shortRoutes.length > 0 && (
        <>
          <h4>Transfers arriving short</h4>
          <ul className="map-list">
            {shortRoutes.map((r) => (
              <li key={`${r.from_warehouse_id}-${r.to_warehouse_id}`}>
                <span>
                  {nameOf(r.from_warehouse_id)} → {nameOf(r.to_warehouse_id)}
                </span>
                <strong>{formatNumber(r.units_lost)} units</strong>
              </li>
            ))}
          </ul>
        </>
      )}
    </aside>
  );
}

// True while the computer is in dark mode, so the map can use dark tiles.
function useDarkMode() {
  const query = "(prefers-color-scheme: dark)";
  const [dark, setDark] = useState(() => window.matchMedia?.(query).matches ?? false);
  useEffect(() => {
    const media = window.matchMedia?.(query);
    if (!media) return undefined;
    const update = () => setDark(media.matches);
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);
  return dark;
}
