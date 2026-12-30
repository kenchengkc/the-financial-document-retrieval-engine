import evidence from "@/app/home-evidence.json";
import { utcDate } from "@/lib/utc";

import styles from "./home-sections.module.css";
import type { Foundation } from "./use-foundation";

const recorded = evidence.recorded_answer;

const STAGES = [
  { count: recorded.retrieved, label: "passages retrieved" },
  { count: recorded.reranked, label: "kept after reranking" },
  { count: recorded.gate_passed, label: "passed the evidence check" },
  { count: recorded.cited, label: "quoted and verified", quoted: true },
];

export function RecordedRun() {
  return (
    <section className={styles.run} aria-labelledby="recorded-run-title">
      <div>
        <h2 id="recorded-run-title">From ten passages to one quote</h2>
        <p>
          This is the recorded run behind the answer above. It had no date set and took{" "}
          {recorded.latency_seconds} seconds. Reranking scores each passage against the question. If
          the set fails the evidence check, FDRE says so instead of answering.
        </p>
      </div>
      <ol className={styles.stages}>
        {STAGES.map((stage) => (
          <li key={stage.label}>
            <span className={styles.passages} aria-hidden="true">
              {Array.from({ length: recorded.retrieved }, (_, index) => (
                <i
                  key={index}
                  className={index < stage.count ? (stage.quoted ? styles.quoted : styles.kept) : undefined}
                />
              ))}
            </span>
            <strong>{stage.count}</strong> <span>{stage.label}</span>
          </li>
        ))}
      </ol>
    </section>
  );
}

export type ResearchTool = "ask" | "search" | "compare" | "screen" | "signals";

const TOOLS: { id: ResearchTool; name: string; description: string; action: string }[] = [
  {
    id: "ask",
    name: "Ask",
    description: "Get an answer quoted from a filing, or a clear refusal.",
    action: "Ask a question",
  },
  {
    id: "compare",
    name: "Compare",
    description: `See what changed. FDRE counts ${evidence.filing_comparison.materially_changed_count} rewritten passages between Apple’s 2024 and 2025 annual reports.`,
    action: "Compare two filings",
  },
  {
    id: "screen",
    name: "Screen",
    description: "Rank companies by the strength of their filing evidence on a topic.",
    action: "Screen companies",
  },
  {
    id: "signals",
    name: "Signals",
    description:
      "See how signals built from filings lined up with later returns, with p-values corrected for repeated tests.",
    action: "Read the studies",
  },
];

export function ResearchTools({ onOpen }: { onOpen: (tool: ResearchTool) => void }) {
  return (
    <section className={styles.tools} aria-labelledby="research-tools-title">
      <h2 id="research-tools-title">Research tools</h2>
      <ul>
        {TOOLS.map((tool) => (
          <li key={tool.id}>
            <h3>{tool.name}</h3>
            <p>{tool.description}</p>
            <a
              href={`#${tool.id}`}
              onClick={(event) => {
                event.preventDefault();
                onOpen(tool.id);
              }}
            >
              {tool.action}
            </a>
          </li>
        ))}
      </ul>
    </section>
  );
}

const count = (value: number) => value.toLocaleString("en-US");

export function CoverageFigures({ foundation }: { foundation: Foundation }) {
  const { data, sourceStatuses } = foundation;
  const { coverage, operations } = data;
  const updatedAt = operations?.latest_ingestion_completed_at;
  const searchable = operations
    ? operations.document_count - operations.documents_without_chunks
    : null;
  const failed = sourceStatuses.coverage === "error" || sourceStatuses.operations === "error";
  const show = (value: string | null | undefined, status: string) =>
    value ?? (status === "loading" ? "Loading" : "Unavailable");

  const figures = [
    {
      label: "S&P 500 companies",
      value: show(coverage && count(coverage.sp500_indexed_count), sourceStatuses.coverage),
    },
    {
      label:
        searchable === null ? "filings" : `filings, ${count(searchable)} with searchable passages`,
      value: show(coverage && count(coverage.document_count), sourceStatuses.coverage),
    },
    {
      label: "searchable passages",
      value: show(coverage && count(coverage.chunk_count), sourceStatuses.coverage),
    },
    {
      label: "last filing update",
      value: show(updatedAt && utcDate(updatedAt), sourceStatuses.operations),
    },
  ];

  return (
    <section
      className={styles.coverage}
      aria-label="Filing coverage"
      aria-busy={Object.values(sourceStatuses).includes("loading")}
    >
      <dl>
        {figures.map((figure) => (
          <div key={figure.label}>
            <dt>{figure.label}</dt>
            <dd data-pending={figure.value === "Loading" || figure.value === "Unavailable" || undefined}>
              {figure.value}
            </dd>
          </div>
        ))}
      </dl>
      <p role="status">
        {failed
          ? "The data service did not respond, so some counts are missing. "
          : "Counts come from the live database. "}
        Automatic filing updates are switched off to control cost, so newer filings may be missing.
      </p>
    </section>
  );
}

export function HomeFooter() {
  return (
    <footer className={styles.footer}>
      <span>Research only. Not investment advice.</span>
      <span>
        Built by <a href="https://kencheng.me">Ken Cheng</a>
      </span>
    </footer>
  );
}
