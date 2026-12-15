"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  { href: "/", label: "Comparisons", match: ["/", "/comparison/"] },
  { href: "/runs/", label: "Runs", match: ["/runs/"] },
  { href: "/suites/", label: "Suites", match: ["/suites/", "/suite/"] },
  { href: "/labelling/", label: "Labelling", match: ["/labelling/"] },
  { href: "/noise/", label: "Noise", match: ["/noise/"] },
];

/** A small gauge: the product measures, so the mark is a dial. */
export function Mark({ size = 30 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden>
      <rect x="0.5" y="0.5" width="31" height="31" rx="8" fill="#111513" stroke="rgba(232,240,235,0.16)" />
      <path d="M7 21a9 9 0 0 1 18 0" fill="none" stroke="rgba(232,240,235,0.25)" strokeWidth="2" strokeLinecap="round" />
      <path d="M7 21a9 9 0 0 1 11.5-8.6" fill="none" stroke="#c6f26b" strokeWidth="2" strokeLinecap="round" />
      <path d="M16 21l5-7" stroke="#e9eeeb" strokeWidth="2" strokeLinecap="round" />
      <circle cx="16" cy="21" r="2" fill="#e9eeeb" />
    </svg>
  );
}

export function Nav() {
  const path = usePathname() ?? "/";
  const here = path.endsWith("/") ? path : `${path}/`;
  return (
    <>
      <Link href="/" className="brand" aria-label="Mensura home">
        <Mark />
        <span><strong className="name">Mensura</strong><span className="sub-brand">release gate for LLM features</span></span>
      </Link>
      <nav aria-label="Main">
        {LINKS.map((l, i) => (
          <Link key={l.href} href={l.href} aria-current={l.match.includes(here) ? "page" : undefined}>
            <span className="idx" aria-hidden>0{i + 1}</span>
            {l.label}
          </Link>
        ))}
      </nav>
      <div className="rail-foot">
        <div><b>●</b> local server</div>
        <div>suites are read-only here; change them in a pull request</div>
      </div>
    </>
  );
}
