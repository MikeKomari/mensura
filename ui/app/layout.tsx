import type { Metadata } from "next";
import type { ReactNode } from "react";
import "@fontsource-variable/instrument-sans";
import "@fontsource-variable/geist-mono";
import { Nav } from "@/components/Nav";
import "./globals.css";

export const metadata: Metadata = {
  title: "Mensura",
  description: "Release comparisons, noise measurements and judge labelling for your LLM features.",
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>
        <div className="shell">
          <header className="rail">
            <Nav />
          </header>
          <main>{children}</main>
        </div>
      </body>
    </html>
  );
}
