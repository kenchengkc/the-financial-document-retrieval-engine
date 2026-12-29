import type { Metadata } from "next";
import Link from "next/link";
import { ArrowLeft } from "lucide-react";

import { SiteHeader } from "@/components/site-header";
import lab from "../lab.module.css";
import { RatioReplay } from "./ratio-replay";
import styles from "./ratios.module.css";

export const metadata: Metadata = {
  title: "Financial Ratios | FDRE",
  description: "Trace a current ratio or operating margin to the two reported figures in an SEC filing.",
};

export default function Ratios() {
  return (
    <div className="site-shell">
      <SiteHeader active="lab" />
      <main className={lab.main}>
        <header className={`${lab.intro} ${styles.intro}`}>
          <div>
            <h1>Financial ratios</h1>
            <p>Each offline replay uses one filing. SEC acceptance time is a proxy for public availability.</p>
          </div>
          <Link className={lab.link} href="/lab">
            <ArrowLeft size={16} aria-hidden="true" /> Filing evidence lab
          </Link>
        </header>
        <RatioReplay />
      </main>
    </div>
  );
}
