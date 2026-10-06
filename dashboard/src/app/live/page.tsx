"use client";

// The demo view: a rider's chat on the left, and what each agent did with it on the right, as it
// happens. Steps arrive as server-sent events, read with fetch (not EventSource) so the operator
// token travels in a header rather than the URL, where it would end up in server logs.

import { FormEvent, useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { SiteHeader } from "@/components/SiteHeader";
import { API, api, type Reply, type Screen, type Step } from "@/lib/api";
import styles from "./live.module.css";

// What each agent is, in a few words, and a short mark so identity never rests on colour.
const AGENTS: Record<string, { name: string; mark: string; does: string }> = {
  orchestrator: { name: "Orchestrator", mark: "O", does: "routes by keyword, no model" },
  voice: { name: "Voice", mark: "V", does: "Whisper speech to text" },
  evidence: { name: "Evidence", mark: "E", does: "vision model reads the screen" },
  auditor: { name: "Auditor", mark: "A", does: "plain Python, no model" },
  explainer: { name: "Explainer", mark: "X", does: "model writes; code checks every ₹" },
  advocate: { name: "Advocate", mark: "D", does: "drafts complaints; the rider approves" },
  coach: { name: "Coach", mark: "C", does: "₹/hour after fuel, social-security days" },
  collective: { name: "Collective", mark: "P", does: "anonymised pool" },
};
const QUICK = ["yes", "appeal", "send", "status", "history", "page", "earnings", "days", "hindi", "english"];
const TOKEN_KEY = "paycheck-operator";

type Line = { who: "rider" | "paycheck"; text: string; at: number };

// The token is kept for this browser tab only (sessionStorage), never in the URL.
function storedToken(): string | null {
  try {
    return sessionStorage.getItem(TOKEN_KEY);
  } catch {
    return null; // storage blocked: ask each time
  }
}
const noSubscribe = () => () => {};

export default function LivePage() {
  const stored = useSyncExternalStore(noSubscribe, storedToken, () => null);
  const [entered, setEntered] = useState<string | null | undefined>(undefined);
  const token = entered === undefined ? stored : entered;
  const remember = (t: string | null) => {
    try {
      if (t) sessionStorage.setItem(TOKEN_KEY, t);
      else sessionStorage.removeItem(TOKEN_KEY);
    } catch {
      /* not remembered; fine */
    }
    setEntered(t);
  };

  return (
    <>
      <SiteHeader current="/live" />
      <main className={`wrap ${styles.page}`}>
        {token ? <Live token={token} onSignOut={() => remember(null)} /> : <TokenForm onToken={remember} />}
      </main>
    </>
  );
}

function TokenForm({ onToken }: { onToken: (t: string) => void }) {
  const [value, setValue] = useState("");
  return (
    <form className={styles.tokenForm} onSubmit={(e) => { e.preventDefault(); if (value.trim()) onToken(value.trim()); }}>
      <h1>Agents, live</h1>
      <p>This view shows what riders write, so it’s for the operator only. Enter the <code>DASHBOARD_TOKEN</code> from the server’s <code>.env</code>.</p>
      <label htmlFor="token">Operator token</label>
      <div className={styles.row}>
        <input id="token" type="password" autoComplete="off" value={value} onChange={(e) => setValue(e.target.value)} />
        <button className={styles.primary} type="submit">Open the live view</button>
      </div>
    </form>
  );
}

function Live({ token, onSignOut }: { token: string; onSignOut: () => void }) {
  const [steps, setSteps] = useState<Step[]>([]);
  const [status, setStatus] = useState<"connecting" | "live" | "retrying" | "denied">("connecting");
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    const stop = new AbortController();
    let last = 0;
    let wait = 1000;
    (async () => {
      while (!stop.signal.aborted) {
        try {
          const res = await fetch(`${API}/api/live/stream?after=${last}`, {
            headers: { Authorization: `Bearer ${token}` }, signal: stop.signal,
          });
          if (res.status === 401 || res.status === 503) {
            const body = await res.json().catch(() => ({}));
            setStatus("denied");
            setProblem(body.detail ?? "The server refused the token.");
            return;
          }
          if (!res.ok || !res.body) throw new Error(String(res.status));
          setStatus("live");
          wait = 1000;
          const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
          let buffer = "";
          for (;;) {
            const { value, done } = await reader.read();
            if (done) break;
            buffer += value;
            const events = buffer.split("\n\n");
            buffer = events.pop() ?? "";
            const fresh = events.flatMap((e) => e.split("\n").filter((l) => l.startsWith("data: ")))
              .map((l) => JSON.parse(l.slice(6)) as Step);
            if (fresh.length) {
              last = fresh[fresh.length - 1].id;
              setSteps((s) => [...s, ...fresh].slice(-400));
            }
          }
        } catch {
          if (stop.signal.aborted) return;
        }
        setStatus("retrying");
        await new Promise((r) => setTimeout(r, wait));
        wait = Math.min(wait * 2, 10000);
      }
    })();
    return () => stop.abort();
  }, [token]);

  if (status === "denied") {
    return (
      <div className={styles.tokenForm}>
        <p className="notice error" role="alert">{problem}</p>
        <button className={styles.secondary} onClick={onSignOut}>Enter a different token</button>
      </div>
    );
  }

  return (
    <div className={styles.grid}>
      <DemoChat token={token} />
      <section aria-labelledby="log-h" className={styles.logCol}>
        <div className={styles.logHead}>
          <h2 id="log-h">What the agents did</h2>
          <span className={styles.status} data-status={status}>
            {status === "live" ? "Live" : status === "connecting" ? "Connecting…" : "Reconnecting…"}
          </span>
        </div>
        <p className="muted small">
          Every message to PayCheck, from WhatsApp or from this page. Riders show as a short tag that changes when the server restarts.
        </p>
        <AgentLog steps={steps} />
      </section>
    </div>
  );
}

function AgentLog({ steps }: { steps: Step[] }) {
  if (!steps.length) {
    return <p className={`notice ${styles.empty}`}>Nothing yet. Send a screenshot from the demo chat, or message the WhatsApp number.</p>;
  }
  const runs = Object.values(steps.reduce<Record<number, Step[]>>((g, s) => ((g[s.run] ??= []).push(s), g), {})).reverse();
  return (
    <ol className={styles.runs} aria-live="polite">
      {runs.map((run) => (
        <li key={run[0].run} className={styles.run}>
          <p className={styles.runHead}>
            Rider {run[0].rider}, {new Date(run[0].at).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit" })}
          </p>
          <ol className={styles.steps}>
            {run.map((s) => {
              const a = AGENTS[s.agent] ?? { name: s.agent, mark: "?", does: "" };
              return (
                <li key={s.id} className={styles.step} data-agent={s.agent}>
                  <span className={styles.badge} aria-hidden="true">{a.mark}</span>
                  <div>
                    <p><strong>{a.name}</strong> <span className="muted small">{a.does}</span></p>
                    <p>{s.text}</p>
                  </div>
                </li>
              );
            })}
          </ol>
        </li>
      ))}
    </ol>
  );
}

function DemoChat({ token }: { token: string }) {
  const [screens, setScreens] = useState<Screen[]>([]);
  const [screen, setScreen] = useState("");
  const [text, setText] = useState("");
  const [lines, setLines] = useState<Line[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const end = useRef<HTMLLIElement>(null);

  useEffect(() => {
    api<Screen[]>("/api/demo/screens", token).then((s) => { setScreens(s); setScreen(s[0]?.name ?? ""); })
      .catch((e) => setError(e.message));
  }, [token]);
  useEffect(() => {
    end.current?.scrollIntoView({ block: "nearest" }); // returns a Promise in new browsers: never return it from an effect
  }, [lines]);

  const send = useCallback(async (body: { text?: string; screen?: string }, shown: string) => {
    setBusy(true);
    setError(null);
    setLines((l) => [...l, { who: "rider", text: shown, at: Date.now() }]);
    try {
      const reply = await api<Reply>("/api/demo/message", token, { method: "POST", body: JSON.stringify(body) });
      setLines((l) => [...l, { who: "paycheck", text: reply.text, at: Date.now() }]);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, [token]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!text.trim()) return;
    send({ text }, text);
    setText("");
  };
  const picked = screens.find((s) => s.name === screen);

  return (
    <section aria-labelledby="chat-h" className={styles.chatCol}>
      <h2 id="chat-h">Demo rider</h2>
      <p className="muted small">Messages go through the real agents as rider “demo-rider”. A mock screen’s known values stand in for the vision model’s read.</p>

      <div className={styles.phone}>
        <ol className={styles.chat}>
          {lines.length === 0 && <li className={styles.hint}>Send a mock screenshot to start, then reply YES.</li>}
          {lines.map((l, i) => (
            <li key={i} className={l.who === "rider" ? styles.fromRider : styles.fromBot}>
              <span className="visually-hidden">{l.who === "rider" ? "Rider:" : "PayCheck:"}</span>
              {l.text}
            </li>
          ))}
          {busy && <li className={styles.fromBot} aria-busy="true">…</li>}
          <li ref={end} aria-hidden="true" />
        </ol>
      </div>
      {error && <p className="notice error small" role="alert">{error}</p>}

      <div className={styles.controls}>
        <label htmlFor="screen">Mock screenshot</label>
        <div className={styles.row}>
          <select id="screen" value={screen} onChange={(e) => setScreen(e.target.value)}>
            {screens.map((s) => <option key={s.name} value={s.name}>{s.name.replaceAll("_", " ")}</option>)}
          </select>
          <button className={styles.primary} disabled={busy || !screen}
                  onClick={() => send({ screen }, `📷 ${screen.replaceAll("_", " ")}`)}>Send screenshot</button>
        </div>
        {picked && <p className="muted small">Planted: {picked.planted_issue}</p>}

        <form onSubmit={submit}>
          <label htmlFor="msg">Message</label>
          <div className={styles.row}>
            <input id="msg" value={text} onChange={(e) => setText(e.target.value)} placeholder="yes, appeal, शिकायत…" />
            <button className={styles.secondary} disabled={busy} type="submit">Send</button>
          </div>
        </form>
        <div className={styles.quick} role="group" aria-label="Quick replies">
          {QUICK.map((q) => (
            <button key={q} disabled={busy} onClick={() => send({ text: q }, q)}>{q.toUpperCase()}</button>
          ))}
        </div>
      </div>
    </section>
  );
}
