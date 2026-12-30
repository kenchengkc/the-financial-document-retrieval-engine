"use client";

import { Code2 } from "lucide-react";
import Image from "next/image";
import Link from "next/link";
import { useEffect, useState } from "react";

import styles from "./site-header.module.css";

type ActivePage = "home" | "lab" | "about" | "contact";

const SOURCE_URL = "https://github.com/kenchengkc/the-financial-document-retrieval-engine";

export function SiteHeader({
  tone = "light",
  active,
  onResearch,
}: {
  tone?: "dark" | "light";
  active: ActivePage;
  onResearch?: () => void;
}) {
  const [researchActive, setResearchActive] = useState(false);
  const onHome = active === "home";

  useEffect(() => {
    if (!onHome) return;

    const research = document.getElementById("research");
    if (!research) return;

    // Research is current once the console reaches the middle of the window.
    const observer = new IntersectionObserver(
      ([entry]) => setResearchActive(entry.isIntersecting),
      { rootMargin: "0px 0px -50% 0px" },
    );
    observer.observe(research);
    return () => observer.disconnect();
  }, [onHome]);

  return (
    <header className={`hd-nav${tone === "light" ? " light" : ""} ${styles.header}`}>
      <Link
        className="hd-brand"
        href={onHome ? "#top" : "/"}
        aria-label="FDRE home"
      >
        <Image
          className="hd-brand-img"
          src={tone === "dark" ? "/fdre-logo-white.png" : "/fdre-logo-color.png"}
          alt="FDRE"
          width={629}
          height={230}
          priority
        />
      </Link>

      <nav className={`hd-links ${styles.links}`} aria-label="Site">
        <Link
          className={onHome && !researchActive ? "on" : undefined}
          href={onHome ? "#top" : "/"}
        >
          Home
        </Link>
        <a
          className={researchActive ? "on" : undefined}
          href={onHome ? "#research" : "/#research"}
          onClick={(event) => {
            if (!onResearch) return;
            event.preventDefault();
            window.history.replaceState(null, "", "#research");
            onResearch();
          }}
        >
          Research
        </a>
        <Link
          className={active === "lab" ? "on" : undefined}
          aria-current={active === "lab" ? "page" : undefined}
          href="/lab"
        >
          Lab
        </Link>
        <Link className={active === "about" ? "on" : undefined} href="/about">
          About
        </Link>
        <Link className={active === "contact" ? "on" : undefined} href="/contact">
          Contact
        </Link>
      </nav>

      <a
        className={styles.source}
        href={SOURCE_URL}
        target="_blank"
        rel="noreferrer"
        aria-label="Source code on GitHub"
      >
        <Code2 size={16} aria-hidden="true" />
        Source
      </a>
    </header>
  );
}
