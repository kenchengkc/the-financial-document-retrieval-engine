import type { Metadata } from "next";
import Link from "next/link";
import { ArrowRight, ArrowUpRight } from "lucide-react";

import { SiteHeader } from "@/components/site-header";
import { FilingExperiment } from "./filing-experiment";
import styles from "./lab.module.css";

export const metadata: Metadata = {
  title: "Filing Evidence Lab | FDRE",
  description: "Test what an SEC filing can establish about an acquisition by a particular date.",
};

export default function Lab() {
  return (
    <div className="site-shell">
      <SiteHeader active="lab" />
      <main className={styles.main}>
        <header className={styles.intro}>
          <div>
            <h1>Filing evidence lab</h1>
            <p>Had the acquisition closed? Choose a date and test what the selected filing excerpts establish. Other filings or public announcements may have reported the news earlier.</p>
          </div>
          <div className={styles.actions}>
            <Link className={styles.link} href="/lab/ratios">
              Explore financial ratios <ArrowRight size={16} aria-hidden="true" />
            </Link>
            <a className={styles.link} href="https://github.com/kenchengkc/the-financial-document-retrieval-engine/blob/main/docs/evaluations/temporal_entailment.md">
              Read the method <ArrowUpRight size={16} aria-hidden="true" />
            </a>
          </div>
        </header>
        <FilingExperiment />
      </main>
    </div>
  );
}
