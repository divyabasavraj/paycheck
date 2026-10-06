import Link from "next/link";
import styles from "./SiteHeader.module.css";

const LINKS = [
  { href: "/collective", label: "Collective evidence" },
  { href: "/live", label: "Agents, live" },
];

export function SiteHeader({ current }: { current: string }) {
  return (
    <header className={styles.header}>
      <div className={`wrap ${styles.inner}`}>
        <Link href="/" className={styles.mark}>
          PayCheck
        </Link>
        <nav aria-label="Dashboard">
          {LINKS.map((l) => (
            <Link key={l.href} href={l.href} aria-current={current === l.href ? "page" : undefined}>
              {l.label}
            </Link>
          ))}
        </nav>
      </div>
    </header>
  );
}
