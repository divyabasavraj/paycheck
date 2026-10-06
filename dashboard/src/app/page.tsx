import Link from "next/link";
import { SiteHeader } from "@/components/SiteHeader";
import styles from "./home.module.css";

export default function Home() {
  return (
    <>
      <SiteHeader current="/" />
      <main className={`wrap ${styles.page}`}>
        <h1 className={styles.title}>Did the app pay what its own rules say?</h1>
        <p className={styles.lede}>
          PayCheck checks delivery riders’ payout screenshots against the platform’s rate card, writes the complaint
          when they’re underpaid, and pools everyone’s checks into evidence no single rider could gather.
        </p>
        <ul className={styles.views}>
          <li>
            <h2><Link href="/collective">Collective evidence</Link></h2>
            <p>Patterns across riders, area by area, and what each rate cut did to pay per hour. Anonymised, and never about fewer than 5 riders.</p>
          </li>
          <li>
            <h2><Link href="/live">Agents, live</Link></h2>
            <p>A demo chat beside each agent’s steps as they happen: where code decides and where a model only writes. Operator only.</p>
          </li>
          <li>
            <h2>A rider’s own page</h2>
            <p>Riders open it from the private link PayCheck sends on WhatsApp when they reply PAGE: their checks, what they’re owed, and the dates their complaints must meet.</p>
          </li>
        </ul>
      </main>
    </>
  );
}
