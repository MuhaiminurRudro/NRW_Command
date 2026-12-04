import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Circle, CircleMarker, MapContainer, Marker, Polygon, TileLayer, Tooltip, useMap } from "react-leaflet";
import { divIcon } from "leaflet";
import type { LatLngBoundsExpression, LatLngExpression } from "leaflet";
import "leaflet/dist/leaflet.css";
import { api } from "../api/client";
import type { MapDma } from "../api/types";
import { ACTION_LABEL, PATTERN_LABEL } from "../format";
import { setQuery } from "../router";

// OSM tiles, muted to greyscale in CSS so the DMA colours stand out. VITE_TILE_URL overrides (e.g. a local server).
const TILE_URL = import.meta.env.VITE_TILE_URL || "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const TILE_ATTRIBUTION = "&copy; OpenStreetMap contributors";

/** Fill colour by priority (same thresholds as auto-open: 30 opens a case). */
function fill(d: MapDma): string {
  const p = d.priority ?? 0;
  if (p >= 60) return "#dc2626";
  if (p >= 30) return "#f59e0b";
  if (p >= 10) return "#facc15";
  return "#94a3b8";
}

/** Rank label to the right of the polygon (non-interactive, so the polygon keeps its hover tooltip). */
function label(d: MapDma) {
  const coords = d.geometry?.coordinates?.[0] ?? [];
  const east = coords.length ? Math.max(...coords.map((c) => c[0])) : d.centroid[1];
  return {
    position: [d.centroid[0], east] as LatLngExpression,
    icon: divIcon({
      className: "dma-label",
      html: `<span>#${d.rank ?? "–"} ${d.dma_id.replace("DMA-", "")}</span>`,
      iconSize: undefined,
      iconAnchor: [-4, 9],
    }),
  };
}

function ring(d: MapDma): LatLngExpression[] {
  const coords = d.geometry?.coordinates?.[0] ?? [];
  return coords.map(([lon, lat]) => [lat, lon] as LatLngExpression);
}

/** Fit the DMAs once the map knows its real size (the initial `bounds` prop can run before layout settles). */
function FitBounds({ bounds }: { bounds: LatLngBoundsExpression }) {
  const map = useMap();
  useEffect(() => {
    map.invalidateSize();
    map.fitBounds(bounds, { padding: [24, 24] });
  }, [map, bounds]);
  return null;
}

/** DMA map (plan 6.4): polygons by priority, critical-site buffers, report clusters, unresolved reports. */
export function MapPage({ selectedDma }: { selectedDma: string | null }) {
  const map = useQuery({ queryKey: ["map"], queryFn: api.map, refetchInterval: 5000 });
  const [tilesFailed, setTilesFailed] = useState(false);
  const [showSites, setShowSites] = useState(true);
  const [showReports, setShowReports] = useState(true);
  const data = map.data;

  const bounds = useMemo<LatLngBoundsExpression | null>(() => {
    // DMAs plus any unresolved report with coordinates, so an F9 marker outside every DMA is still in view.
    const pts = [
      ...((data?.dmas ?? []).flatMap(ring) as [number, number][]),
      ...(data?.unresolved_reports ?? []).filter((r) => r.lat != null && r.lon != null).map((r) => [r.lat, r.lon] as [number, number]),
    ];
    if (!pts.length) return null;
    const lats = pts.map((p) => p[0]);
    const lons = pts.map((p) => p[1]);
    return [
      [Math.min(...lats), Math.min(...lons)],
      [Math.max(...lats), Math.max(...lons)],
    ];
    // Fit once per DMA set, not on every poll.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [[...(data?.dmas ?? []).map((d) => d.dma_id), ...(data?.unresolved_reports ?? []).map((r) => r.report_id)].join(",")]);

  const approx = data?.dmas.filter((d) => d.approximate).length ?? 0;
  const located = data?.clusters.filter((c) => c.lat != null && c.lon != null) ?? [];
  const unresolvedPts = data?.unresolved_reports.filter((r) => r.lat != null && r.lon != null) ?? [];

  return (
    <>
      <div className="page-head">
        <div>
          <h2>Map</h2>
          <div className="sub">Areas coloured by priority. Click an area for its details.</div>
        </div>
        <div className="head-actions">
          <label className="toggle">
            <input type="checkbox" checked={showSites} onChange={(e) => setShowSites(e.target.checked)} /> critical sites
          </label>
          <label className="toggle">
            <input type="checkbox" checked={showReports} onChange={(e) => setShowReports(e.target.checked)} /> report clusters
          </label>
        </div>
      </div>
      {tilesFailed && (
        <div className="banner banner-mock map-note">Basemap tiles could not be loaded (offline?). Showing DMA polygons only.</div>
      )}
      {map.isError && <p className="error-text">Map unavailable: {(map.error as Error).message}</p>}
      {data && bounds && (
        <div className="map-wrap">
          <div className="legend map-legend" aria-label="Map legend">
            <strong>Priority</strong>
            <span><span className="sw" style={{ background: "#dc2626" }} />60+ act now</span>
            <span><span className="sw" style={{ background: "#f59e0b" }} />30–60 case opens</span>
            <span><span className="sw" style={{ background: "#facc15" }} />10–30</span>
            <span><span className="sw" style={{ background: "#94a3b8" }} />below 10</span>
            <span className="muted">dashed = approximate boundary ({approx} of {data.dmas.length})</span>
            {showSites && <span><span className="ring" style={{ border: "2px solid #2563eb" }} />400 m around schools, clinics</span>}
            {showReports && (
              <>
                <span><span className="ring" style={{ border: "2.5px solid #b45309" }} />citizen-report cluster</span>
                <span><span className="ring" style={{ background: "#9aa5b1" }} />report with no area (F9)</span>
              </>
            )}
          </div>
          <MapContainer bounds={bounds} boundsOptions={{ padding: [24, 24] }} zoomSnap={0.25} zoomDelta={0.5} className="map" scrollWheelZoom>
            <FitBounds bounds={bounds} />
            {!tilesFailed && (
              <TileLayer
                url={TILE_URL}
                attribution={TILE_ATTRIBUTION}
                eventHandlers={{ tileerror: () => setTilesFailed(true) }}
              />
            )}
            {data.dmas.map((d) => (
              <Polygon
                key={`${d.dma_id}-${d.priority}-${selectedDma === d.dma_id}`}
                positions={ring(d)}
                className={`dma-poly dma-${d.dma_id}`}
                pathOptions={{
                  color: selectedDma === d.dma_id ? "#0f172a" : "#475569",
                  weight: selectedDma === d.dma_id ? 4 : 2,
                  dashArray: d.approximate ? "6 5" : undefined,
                  fillColor: fill(d),
                  fillOpacity: 0.6,
                }}
                eventHandlers={{ click: () => setQuery("dma", d.dma_id) }}
              >
                <Tooltip sticky>
                  <strong>
                    #{d.rank ?? "—"} {d.dma_id}
                  </strong>{" "}
                  {d.name}
                  <br />
                  priority {d.priority?.toFixed(1) ?? "—"} · {d.band ?? "—"} confidence
                  {d.review_required ? " · needs review" : ""}
                  <br />
                  {d.patterns.map((p) => PATTERN_LABEL[p]).join(", ") || "—"}
                  {d.next_action ? ` · next: ${ACTION_LABEL[d.next_action]}` : ""}
                  {d.case ? (
                    <>
                      <br />
                      case {d.case.case_id} ({d.case.status.replace("_", " ")})
                    </>
                  ) : null}
                  {d.approximate ? (
                    <>
                      <br />
                      <em>approximate boundary</em>
                    </>
                  ) : null}
                </Tooltip>
              </Polygon>
            ))}
            {data.dmas.map((d) => (
              <Marker key={`label-${d.dma_id}-${d.rank}`} {...label(d)} interactive={false} keyboard={false} />
            ))}
            {showSites &&
              data.sites.map((s) => (
                <Circle key={s.site_id} center={[s.lat, s.lon]} radius={s.radius_m} pathOptions={{ color: "#2563eb", weight: 1, fillOpacity: 0.06 }}>
                  <Tooltip>
                    {s.name} ({s.type}) · {s.dma_id} · 400 m buffer
                  </Tooltip>
                </Circle>
              ))}
            {showReports &&
              located.map((c) => (
                <CircleMarker
                  key={c.cluster_id}
                  center={[c.lat as number, c.lon as number]}
                  radius={6 + Math.min(10, c.unique * 1.5)}
                  className="cluster-marker"
                  // A ring, not a disc: the area's priority colour must stay visible under the cluster.
                  pathOptions={{ color: "#b45309", fillColor: "#f59e0b", fillOpacity: 0.1, weight: 2.5 }}
                  eventHandlers={{ click: () => setQuery("dma", c.dma_id) }}
                >
                  <Tooltip>
                    {c.cluster_id} · {c.dma_id}: {c.reports} reports ({c.unique} unique)
                    {c.intents.length ? ` · ${c.intents.join(", ")}` : ""}
                    {c.located ? "" : " · placed at the DMA centroid (no coordinates)"}
                  </Tooltip>
                </CircleMarker>
              ))}
            {showReports &&
              unresolvedPts.map((r) => (
                <CircleMarker
                  key={r.report_id}
                  center={[r.lat as number, r.lon as number]}
                  radius={5}
                  pathOptions={{ color: "#4b5a69", fillColor: "#9aa5b1", fillOpacity: 0.9, weight: 1 }}
                >
                  <Tooltip>
                    {r.report_id}: no DMA resolved ({r.reason ?? "unknown reason"}) — needs review (F9)
                  </Tooltip>
                </CircleMarker>
              ))}
          </MapContainer>
        </div>
      )}
      {data && data.unresolved_reports.length > 0 && (
        <p className="muted small">
          {data.unresolved_reports.length} report(s) could not be placed in any DMA ({data.unresolved_reports.length - unresolvedPts.length} without
          coordinates). They count toward no DMA and need review.
        </p>
      )}
    </>
  );
}
