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

export function Nav() {
  const path = usePathname() ?? "/";
  const here = path.endsWith("/") ? path : `${path}/`;
  return (
    <nav aria-label="Main">
      <Link href="/" className="brand">Mensura</Link>
      {LINKS.map((l) => (
        <Link key={l.href} href={l.href} aria-current={l.match.includes(here) ? "page" : undefined}>
          {l.label}
        </Link>
      ))}
    </nav>
  );
}
