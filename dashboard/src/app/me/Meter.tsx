"use client";

import { useEffect, useState } from "react";
import { rupees } from "@/lib/format";
import styles from "./me.module.css";

// The amount owed, rolling up once like a fare meter. The page's one moving thing; skipped when
// the phone asks for reduced motion. Screen readers get the final amount straight away.
export function Meter({ amount }: { amount: number }) {
  const [shown, setShown] = useState(amount);

  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const start = performance.now();
    let frame = 0;
    const tick = (now: number) => {
      const p = Math.min((now - start) / 900, 1);
      setShown(Math.round(amount * (1 - Math.pow(1 - p, 3))));
      if (p < 1) frame = requestAnimationFrame(tick);
      else setShown(amount);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [amount]);

  return (
    <p className={styles.amount}>
      <span aria-hidden="true">{rupees(shown)}</span>
      <span className="visually-hidden">{rupees(amount)}</span>
    </p>
  );
}
