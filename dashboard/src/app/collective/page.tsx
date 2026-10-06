"use client";

import { useEffect, useState } from "react";
import { SiteHeader } from "@/components/SiteHeader";
import { api, type CollectiveView, type Pattern, type RateImpact } from "@/lib/api";
import { count, day, percent, rupees, title } from "@/lib/format";
import { AreaMap } from "./AreaMap";
import styles from "./collective.module.css";

// What each finding means to someone who has never seen a payout screen (as in collective.py).
const KIND: Record<string, string> = {
  km_undercounted: "paid for fewer km than riders' phones logged",
  wait_undercounted: "counted less waiting time than riders' phones logged",
  wait_unpaid: "didn't pay for waiting time the screen itself shows",
  distance_underpaid: "paid less for distance than the rate card says",
  below_minimum_pay: "paid less than the minimum per order",
  net_shortfall: "paid less than the payout's own line items add up to",
  incentive_unpaid: "didn't pay a bonus whose target was met",
  unexplained_deduction: "deducted money without giving a reason",
};
const GPS_KINDS = new Set(["km_undercounted", "wait_undercounted"]);

export default function CollectivePage() {
  const [view, setView] = useState<CollectiveView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);

  useEffect(() => {
    api<CollectiveView>("/api/collective").then(setView).catch((e) => setError(e.message));
  }, []);

  return (
    <>
      <SiteHeader current="/collective" />
      <main className={`wrap ${styles.page}`}>
        {error && <p className="notice error" role="alert">{error}</p>}
        {!view && !error && <p className="muted">Pooling the audits… the first load of a large pool takes a few seconds.</p>}
        {view && view.report.checks === 0 && (
          <p className="notice">No audits in the pool yet. Each screenshot a rider confirms adds one, without their name or exact place.</p>
        )}
        {view && view.report.checks > 0 && <Evidence view={view} selected={selected} onSelect={setSelected} />}
      </main>
    </>
  );
}

function Evidence({ view, selected, onSelect }: { view: CollectiveView; selected: string | null; onSelect: (s: string | null) => void }) {
  const r = view.report;
  const [copied, setCopied] = useState(false);
  const impacts = r.impacts.filter((i) => !selected || i.zone === null || i.zone === selected);
  const patterns = selected ? r.patterns.filter((p) => p.zone === selected || p.zone === null) : r.patterns;

  return (
    <>
      <section className={styles.intro}>
        <h1>What {count(r.riders)} riders’ pay shows together</h1>
        <p className={styles.lede}>
          {count(r.checks)} audited screens from {day(r.first_day!, "en", true, false)} to {day(r.last_day!, "en", true, false)}.
          One rider can’t appeal a rate card or prove a pattern. Pooled, their audits can.
        </p>
        {view.simulated && (
          <p className={styles.simulated}>
            Simulated city: these riders come from PayCheck’s simulator, and the patterns were planted to test it. Not real findings.
          </p>
        )}
        <p className="muted small">
          No names, numbers, order ids or exact places are pooled. Nothing is shown about fewer than 5 riders ({r.hidden} groups left out).
        </p>
      </section>

      <div className={styles.grid}>
        <section className={styles.mapCol} aria-labelledby="map-h">
          <h2 id="map-h" className={styles.colHead}>Areas</h2>
          <AreaMap areas={view.areas} selected={selected} onSelect={onSelect} />
          {selected && (
            <button className={styles.clear} onClick={() => onSelect(null)}>Show every area</button>
          )}
        </section>

        <div className={styles.evidenceCol}>
          <section aria-labelledby="pat-h">
            <h2 id="pat-h" className={styles.colHead}>Underpayment patterns{selected ? ` in ${selected}` : ""}</h2>
            {patterns.length === 0 ? (
              <p className="muted">{selected ? "None found in this area." : "None above the noise."}</p>
            ) : (
              <ol className={styles.patterns}>
                {patterns.map((p) => <PatternRow key={`${p.platform}-${p.kind}-${p.zone}`} p={p} />)}
              </ol>
            )}
          </section>

          <section aria-labelledby="rate-h">
            <h2 id="rate-h" className={styles.colHead}>What rate cuts did to pay per hour</h2>
            {impacts.length === 0 ? (
              <p className="muted">Not enough riders worked both before and after a rate change to measure it.</p>
            ) : (
              <RateChart impacts={impacts} />
            )}
          </section>

          <section className={styles.briefBox}>
            <h2 className={styles.colHead}>The evidence brief</h2>
            <p className="muted small">Plain text for a union, the Welfare Board or the press. Every number is computed, none written by a model.</p>
            <div className={styles.briefActions}>
              <button className={styles.button} onClick={() => navigator.clipboard.writeText(view.brief).then(() => setCopied(true))}>
                {copied ? "Copied" : "Copy the brief"}
              </button>
            </div>
            <details>
              <summary>Read it here</summary>
              <pre className={styles.brief}>{view.brief}</pre>
            </details>
          </section>
        </div>
      </div>
    </>
  );
}

function PatternRow({ p }: { p: Pattern }) {
  const of = GPS_KINDS.has(p.kind) ? "GPS-logged orders" : "audited screens";
  const max = Math.max(Number(p.rate), Number(p.rate_elsewhere ?? 0));
  return (
    <li className={styles.pattern}>
      <p className={styles.patternClaim}>
        <strong>{title(p.platform)}</strong> {KIND[p.kind] ?? p.kind.replaceAll("_", " ")}{" "}
        {p.zone ? <>in <strong>{p.zone}</strong></> : "in every area"}
      </p>
      <dl className={styles.bars}>
        <dt>{p.zone ?? "All areas"}</dt>
        <dd>
          <span className={styles.bar} style={{ width: `${(Number(p.rate) / max) * 100}%` }} />
          <span>{percent(p.rate)} of {of}</span>
        </dd>
        {p.zone && p.rate_elsewhere !== null && (
          <>
            <dt>Other areas</dt>
            <dd>
              <span className={`${styles.bar} ${styles.barQuiet}`} style={{ width: `${(Number(p.rate_elsewhere) / max) * 100}%` }} />
              <span>{percent(p.rate_elsewhere)}</span>
            </dd>
          </>
        )}
      </dl>
      <p className="small">
        {count(p.hits)} of {count(p.checks)}, {p.riders} riders, {rupees(p.owed)} unpaid.{" "}
        {p.since ? <>Since the week of {day(p.since, "en", true, false)}.</> : "From the start of the data."}
      </p>
    </li>
  );
}

// Before → after ₹/hour for the same riders, one row per area, on one shared axis.
function RateChart({ impacts }: { impacts: RateImpact[] }) {
  const [hover, setHover] = useState<string | null>(null);
  const groups = Object.values(impacts.reduce<Record<string, RateImpact[]>>((g, i) => {
    (g[`${i.platform}-${i.since}`] ??= []).push(i);
    return g;
  }, {}));
  return (
    <div className={styles.rate}>
      {groups.map((rows) => {
        const first = rows[0];
        const max = Math.max(...rows.map((i) => Number(i.per_hour_before)), ...rows.map((i) => Number(i.per_hour_after)));
        const top = Math.ceil(max / 20) * 20;
        return (
          <figure key={`${first.platform}-${first.since}`} className={styles.rateFigure}>
            <figcaption>
              <strong>{title(first.platform)}, rate card of {day(first.since, "en", true, false)}.</strong> {first.changes.join("; ")}.
              Same riders, 28 days before and after.
            </figcaption>
            <div className={styles.rateLegend} aria-hidden="true">
              <span><i className={styles.dotBefore} /> before</span>
              <span><i className={styles.dotAfter} /> after</span>
            </div>
            <table className={styles.rateTable}>
              <thead className="visually-hidden">
                <tr><th>Area</th><th>Net ₹ an hour before → after</th><th>Change</th></tr>
              </thead>
              <tbody>
                {rows.map((i) => {
                  const b = (Number(i.per_hour_before) / top) * 100;
                  const a = (Number(i.per_hour_after) / top) * 100;
                  const key = `${i.platform}-${i.since}-${i.zone ?? "all"}`;
                  return (
                    <tr key={i.zone ?? "all"} className={i.zone === null ? styles.rateAll : undefined}
                        onMouseEnter={() => setHover(key)} onMouseLeave={() => setHover(null)}>
                      <th scope="row">{i.zone ?? "All areas"}</th>
                      <td className={styles.track}>
                        <span className="visually-hidden">{rupees(i.per_hour_before)} → {rupees(i.per_hour_after)}</span>
                        <span className={styles.span} style={{ left: `${Math.min(a, b)}%`, width: `${Math.abs(b - a)}%` }} />
                        <span className={styles.dotBefore} style={{ left: `${b}%` }} />
                        <span className={styles.dotAfter} style={{ left: `${a}%` }} />
                        {hover === key && (
                          <span className={styles.rateTip} role="tooltip">
                            {rupees(i.per_hour_before)} → {rupees(i.per_hour_after)} an hour; {i.riders} riders,{" "}
                            {count(i.orders_before)} + {count(i.orders_after)} orders
                            {Number(i.lost) > 0 && <>; {rupees(i.lost)} lost to the cut</>}
                          </span>
                        )}
                      </td>
                      <td className={styles.pct}>{Number(i.change_pct) > 0 ? "+" : ""}{i.change_pct}%</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <p className={styles.axis} aria-hidden="true"><span>₹0</span><span>{rupees(top)} an hour</span></p>
          </figure>
        );
      })}
    </div>
  );
}
