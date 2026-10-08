"use client";

// The worker's own page. Opened from the private link the bot sends (PAGE): the secret is in the
// #fragment, which the browser never sends to any server, and goes to the API as a Bearer token.

import { useEffect, useState, useSyncExternalStore } from "react";
import { api, ApiError, type AuditView, type Clock, type WorkerPage } from "@/lib/api";
import { day, rupees, title } from "@/lib/format";
import { Meter } from "./Meter";
import { STRINGS, fill, type Lang } from "./strings";
import styles from "./me.module.css";

type State = { kind: "loading" } | { kind: "error"; badLink: boolean; lang: Lang } | { kind: "ready"; page: WorkerPage };

// The language of the last page that loaded, so an error can be shown in it too.
// Only a convenience: private windows and blocked storage just fall back to English.
const LANG_KEY = "paycheck.lang";
const savedLang = (): Lang => {
  try {
    const v = localStorage.getItem(LANG_KEY);
    return v && v in STRINGS ? (v as Lang) : "en";
  } catch {
    return "en";
  }
};

// The link's secret, read from the #fragment. Undefined while rendering on the server.
function subscribeHash(onChange: () => void) {
  window.addEventListener("hashchange", onChange);
  return () => window.removeEventListener("hashchange", onChange);
}
const readToken = () => new URLSearchParams(window.location.hash.slice(1)).get("t");

export default function MePage() {
  const token = useSyncExternalStore(subscribeHash, readToken, () => undefined);
  const [state, setState] = useState<State>({ kind: "loading" });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!token) return;
    api<WorkerPage>("/api/me", token)
      .then((page) => {
        document.documentElement.lang = page.language;
        try {
          localStorage.setItem(LANG_KEY, page.language);
        } catch {}
        setState({ kind: "ready", page });
      })
      // A 401 is a dead link; anything else (429, 5xx, no network) is worth another try.
      .catch((e: ApiError) => setState({ kind: "error", badLink: e.status === 401, lang: savedLang() }));
  }, [token, attempt]);

  const t = STRINGS[state.kind === "ready" ? state.page.language : state.kind === "error" ? state.lang : "en"];
  return (
    <main className={styles.main}>
      <header className={styles.top}>
        <span className={styles.mark}>PayCheck</span>
        {state.kind === "ready" && <span className={styles.lang}>{state.page.language_name}</span>}
      </header>
      {token === null && <p className={`notice ${styles.pad}`}>{t.noLink}</p>}
      {token && state.kind === "loading" && <p className={styles.pad}>{t.loading}</p>}
      {state.kind === "error" && (
        <div className={styles.pad}>
          <p className="notice error" role="alert">{state.badLink ? t.badLink : t.tryLater}</p>
          {!state.badLink && (
            <button type="button" className={styles.retry} onClick={() => { setState({ kind: "loading" }); setAttempt((n) => n + 1); }}>
              {t.retry}
            </button>
          )}
        </div>
      )}
      {state.kind === "ready" && <Page page={state.page} />}
    </main>
  );
}

function Page({ page }: { page: WorkerPage }) {
  const lang = page.language;
  const t = STRINGS[lang];
  const owed = Number(page.owed);
  const complaints = page.audits.filter((a) => a.complaint);
  return (
    <>
      <section className={styles.meter} aria-label={t.owed}>
        <p className={styles.meterLabel}>{owed > 0 ? t.owed : t.nothingOwed}</p>
        {owed > 0 && <Meter amount={owed} />}
        {Number(page.lost) > 0 && <p className={styles.lost}>{fill(t.lost, { amount: rupees(page.lost) })}</p>}
      </section>

      <div className={styles.body}>
        {page.draft_waiting && <p className="notice">{t.draftWaiting}</p>}

        {complaints.map((a) => (
          <ComplaintBlock key={a.id} audit={a} lang={lang} />
        ))}

        <section>
          <h2>{t.checks}</h2>
          {page.audits.length === 0 ? (
            <p className={`notice ${styles.gap}`}>{t.empty}</p>
          ) : (
            <ol className={styles.checks}>
              {page.audits.map((a) => (
                <CheckRow key={a.id} audit={a} lang={lang} />
              ))}
            </ol>
          )}
        </section>

        <p className="muted small">{t.private}</p>
      </div>
    </>
  );
}

function ComplaintBlock({ audit, lang }: { audit: AuditView; lang: Lang }) {
  const t = STRINGS[lang];
  const c = audit.complaint!;
  const at = c.ladder.findIndex(([id]) => id === c.step);
  return (
    <section className={styles.complaint}>
      <h2>{fill(t.complaintHeading, { subject: `${title(audit.platform)} ${audit.subject}` })}</h2>
      {c.filed_on && <p className="muted">{fill(t.filed, { day: day(c.filed_on, lang, true) })}</p>}

      {/* The escalation ladder really is a sequence, so it's drawn as a route with stops. */}
      <ol className={styles.route}>
        {c.ladder.map(([id, name], i) => (
          <li key={id} className={i < at ? styles.passed : i === at ? styles.here : undefined}
              aria-current={i === at ? "step" : undefined}>
            <span className={styles.stop} aria-hidden="true" />
            <span>{name}</span>
          </li>
        ))}
      </ol>

      {c.clocks.length > 0 && (
        <>
          <h3>{t.dates}</h3>
          <ul className={styles.clocks}>
            {c.clocks.map((clock) => (
              <ClockRow key={clock.label} clock={clock} lang={lang} />
            ))}
          </ul>
        </>
      )}

      <details className={styles.letter}>
        <summary>{t.complaintText}</summary>
        <pre lang="en">{c.text}</pre>
      </details>
    </section>
  );
}

function ClockRow({ clock, lang }: { clock: Clock; lang: Lang }) {
  const t = STRINGS[lang];
  const n = Math.abs(clock.days_left);
  const when = clock.days_left === 0 ? t.today
    : clock.days_left > 0 ? (n === 1 ? t.inDay : fill(t.inDays, { n }))
    : (n === 1 ? t.agoDay : fill(t.agoDays, { n }));
  const late = clock.days_left < 0;
  return (
    <li className={late ? styles.late : undefined}>
      <span>{clock.label}</span>
      <strong>
        {clock.approximate ? `${t.about} ` : ""}
        {day(clock.due, lang)} <span className={styles.when}>({when})</span>
      </strong>
    </li>
  );
}

function CheckRow({ audit, lang }: { audit: AuditView; lang: Lang }) {
  const t = STRINGS[lang];
  const owed = Number(audit.owed);
  const lost = Number(audit.lost);
  return (
    <li className={styles.check}>
      <div className={styles.checkHead}>
        <span>
          <strong>{title(audit.platform)}</strong> {audit.subject}
        </span>
        <span className={owed > 0 ? styles.owedTag : styles.okTag}>
          {owed > 0 ? fill(t.owedHere, { amount: rupees(audit.owed) }) : lost > 0 ? fill(t.lostHere, { amount: rupees(audit.lost) }) : t.paidRight}
        </span>
      </div>
      {audit.findings.length > 0 && (
        <ul className={styles.findings}>
          {audit.findings.map((f, i) => (
            <li key={i}>
              {t.kinds[f.kind] ?? f.kind}
              {f.amount && Number(f.amount) > 0 && <span className="muted"> · {rupees(f.amount)}</span>}
            </li>
          ))}
        </ul>
      )}
      {owed > 0 && !audit.complaint && <p className="small">{t.appealHint}</p>}
      {audit.findings.length > 0 && (
        <details className={styles.details}>
          <summary>{t.details}</summary>
          <ul lang="en">
            {audit.findings.map((f, i) => (
              <li key={i}>
                {f.detail} <span className="muted">({f.rule})</span>
              </li>
            ))}
            {audit.notes.map((n, i) => (
              <li key={`n${i}`} className="muted">{n}</li>
            ))}
          </ul>
        </details>
      )}
    </li>
  );
}
