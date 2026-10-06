"use client";

// Bengaluru's areas as a transit-style schematic: each area a stop at its real position, joined
// to its nearest neighbours (riders pick up across those borders). No map tiles: nothing about
// who is looking leaves for a third-party server, and it works offline.
//
// Encoding: stop size = riders; fill = net ₹/hour after fuel (one green, light to dark);
// a dashed grey stop = fewer than 5 riders, withheld; a triangle marker = an underpayment
// pattern found there. Never colour alone: the marker is a shape and the list beside it says it in words.

import { useMemo, useState } from "react";
import type { AreaStat } from "@/lib/api";
import { rupees } from "@/lib/format";
import styles from "./collective.module.css";

const W = 560;
const H = 560;
const PAD = 70;
const STEPS = ["var(--seq-1)", "var(--seq-2)", "var(--seq-3)", "var(--seq-4)"];

export function AreaMap({ areas, selected, onSelect }: {
  areas: AreaStat[];
  selected: string | null;
  onSelect: (name: string | null) => void;
}) {
  const [hover, setHover] = useState<string | null>(null);
  const { points, links, bins } = useMemo(() => layout(areas), [areas]);
  const active = points.find((p) => p.name === (hover ?? selected));

  return (
    <figure className={styles.mapFigure}>
      <svg viewBox={`0 0 ${W} ${H}`} className={styles.map} role="group" aria-label="Bengaluru areas">
        {links.map(([a, b]) => (
          <line key={`${a.name}-${b.name}`} x1={a.x} y1={a.y} x2={b.x} y2={b.y} className={styles.link} />
        ))}
        {points.map((p) => {
          const withheld = p.riders === null;
          const { r, label } = p;
          const fill = withheld ? "var(--surface)" : STEPS[Math.min(bin(bins, Number(p.per_hour)), STEPS.length - 1)];
          return (
            <g key={p.name} tabIndex={0} role="button" className={styles.stopGroup}
               aria-pressed={selected === p.name}
               aria-label={`${p.name}: ${withheld ? "fewer than 5 riders, withheld" :
                 `${p.riders} riders, ${rupees(p.per_hour)} an hour`}${p.patterns ? `, ${p.patterns} underpayment pattern(s)` : ""}`}
               onClick={() => onSelect(selected === p.name ? null : p.name)}
               onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), onSelect(selected === p.name ? null : p.name))}
               onMouseEnter={() => setHover(p.name)} onMouseLeave={() => setHover(null)}
               onFocus={() => setHover(p.name)} onBlur={() => setHover(null)}>
              <circle cx={p.x} cy={p.y} r={r + 10} className={styles.hit} />
              {selected === p.name && <circle cx={p.x} cy={p.y} r={r + 6} className={styles.selectedRing} />}
              <circle cx={p.x} cy={p.y} r={r} fill={fill} className={withheld ? styles.withheld : styles.stop} />
              {p.patterns > 0 && (
                <path d={triangle(p.x + r * 0.75, p.y - r * 0.75, 10)} className={styles.flag} />
              )}
              <text x={label.x} y={label.y} textAnchor={label.anchor} className={styles.label}>{p.name}</text>
            </g>
          );
        })}
      </svg>

      <div className={styles.tooltip} aria-live="polite">
        {active ? (
          <>
            <strong>{active.name}</strong>{" "}
            {active.riders === null ? (
              <span className="muted">Fewer than 5 riders: nothing shown</span>
            ) : (
              <span>
                {rupees(active.per_hour)} an hour after fuel, {active.riders} riders, {active.orders?.toLocaleString("en-IN")} orders
              </span>
            )}
            {active.patterns > 0 && <span className={styles.flagText}> ▲ {active.patterns} underpayment pattern{active.patterns > 1 ? "s" : ""}</span>}
          </>
        ) : (
          <span className="muted">Point at an area, or pick one, to see its numbers.</span>
        )}
      </div>

      <figcaption className={styles.legend}>
        <span className={styles.legendTitle}>Net ₹ an hour after fuel, last 28 days</span>
        <span className={styles.ramp}>
          {STEPS.slice(0, bins.length + 1).map((c, i) => (
            <span key={c}>
              <i style={{ background: c }} />
              {i === 0 ? `under ${rupees(bins[0])}` : i === bins.length ? `${rupees(bins[i - 1])}+` : `${rupees(bins[i - 1])}–${rupees(bins[i] - 1)}`}
            </span>
          ))}
        </span>
        <span><i className={styles.legendWithheld} /> fewer than 5 riders, withheld</span>
        <span><svg width="14" height="12" aria-hidden="true"><path d={triangle(7, 6, 10)} className={styles.flag} /></svg> underpayment pattern found</span>
        <span>Bigger stop, more riders.</span>
      </figcaption>
    </figure>
  );
}

type Label = { x: number; y: number; anchor: "start" | "middle" | "end" };
type Point = AreaStat & { x: number; y: number; r: number; label: Label };

function layout(areas: AreaStat[]) {
  const lat0 = areas.reduce((s, a) => s + a.lat, 0) / areas.length;
  const k = Math.cos((lat0 * Math.PI) / 180);
  const xs = areas.map((a) => a.lon * k);
  const ys = areas.map((a) => a.lat);
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const scale = Math.min((W - 2 * PAD) / (x1 - x0), (H - 2 * PAD) / (y1 - y0));
  const points: Point[] = areas.map((a, i) => ({
    ...a,
    x: PAD + (xs[i] - x0) * scale + ((W - 2 * PAD) - (x1 - x0) * scale) / 2,
    y: H - PAD - (ys[i] - y0) * scale,
    r: a.riders === null ? 6 : 5 + Math.sqrt(a.riders) * 1.3,
    label: { x: 0, y: 0, anchor: "start" },
  }));
  placeLabels(points);
  const seen = new Set<string>();
  const links: [Point, Point][] = [];
  for (const p of points) {
    const near = points.filter((q) => q !== p).sort((a, b) => dist(p, a) - dist(p, b)).slice(0, 2);
    for (const q of near) {
      const key = [p.name, q.name].sort().join("|");
      if (!seen.has(key)) {
        seen.add(key);
        links.push([p, q]);
      }
    }
  }
  // Bin edges at the quartiles of the areas shown, to the rupee; equal edges merge into one bin.
  const rates = areas.filter((a) => a.per_hour !== null).map((a) => Number(a.per_hour)).sort((a, b) => a - b);
  const q = (f: number) => Math.round(rates[Math.floor(f * (rates.length - 1))] ?? 0);
  const bins = [...new Set([q(0.25), q(0.5), q(0.75)])];
  return { points, links, bins };
}

// Each label goes in whichever of four spots overlaps the stops and the labels already placed
// the least; the biggest stops choose first. Areas in the south-central cluster sit close together.
function placeLabels(points: Point[]) {
  type Box = [number, number, number, number];
  const boxes: Box[] = [];
  const overlap = (a: Box, b: Box) =>
    Math.max(0, Math.min(a[2], b[2]) - Math.max(a[0], b[0])) * Math.max(0, Math.min(a[3], b[3]) - Math.max(a[1], b[1]));
  const circles: Box[] = points.map((p) => [p.x - p.r, p.y - p.r, p.x + p.r, p.y + p.r]);
  for (const p of [...points].sort((a, b) => b.r - a.r)) {
    const w = p.name.length * 7.2;
    const options: [Label, Box][] = [
      [{ x: p.x + p.r + 5, y: p.y + 4, anchor: "start" }, [p.x + p.r + 5, p.y - 9, p.x + p.r + 5 + w, p.y + 6]],
      [{ x: p.x - p.r - 5, y: p.y + 4, anchor: "end" }, [p.x - p.r - 5 - w, p.y - 9, p.x - p.r - 5, p.y + 6]],
      [{ x: p.x, y: p.y - p.r - 6, anchor: "middle" }, [p.x - w / 2, p.y - p.r - 19, p.x + w / 2, p.y - p.r - 4]],
      [{ x: p.x, y: p.y + p.r + 15, anchor: "middle" }, [p.x - w / 2, p.y + p.r + 2, p.x + w / 2, p.y + p.r + 17]],
    ];
    const cost = ([, b]: [Label, Box]) =>
      [...circles, ...boxes].reduce((s, o) => s + overlap(b, o), 0)
      + (b[0] < 4 || b[2] > W - 4 || b[1] < 4 || b[3] > H - 4 ? 1e6 : 0);
    const best = options.reduce((a, b) => (cost(b) < cost(a) ? b : a));
    p.label = best[0];
    boxes.push(best[1]);
  }
}

function bin(edges: number[], v: number) {
  return edges.filter((e) => v >= e).length;
}

function dist(a: Point, b: Point) {
  return Math.hypot(a.x - b.x, a.y - b.y);
}

function triangle(cx: number, cy: number, size: number) {
  const h = (size * Math.sqrt(3)) / 2;
  return `M${cx} ${cy - h / 2} L${cx + size / 2} ${cy + h / 2} L${cx - size / 2} ${cy + h / 2} Z`;
}
