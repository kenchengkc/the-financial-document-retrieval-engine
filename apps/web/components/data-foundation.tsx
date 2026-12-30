"use client";

import {
  Activity,
  Building2,
  ChevronDown,
  CircleAlert,
  Database,
  Gauge,
  LoaderCircle,
  ShieldCheck,
} from "lucide-react";
import { useMemo, useState } from "react";

import { utcDate } from "@/lib/utc";

import { formatLatency, median, type SessionRun } from "./instruments";
import { UniverseAudit } from "./universe-audit";
import type { Foundation } from "./use-foundation";

function compactNumber(value: number | null | undefined) {
  if (value === null || value === undefined) return "Unavailable";
  return new Intl.NumberFormat("en", {
    notation: value >= 100_000 ? "compact" : "standard",
    maximumFractionDigits: 1,
  }).format(value);
}

function percent(value: number | null | undefined) {
  return value === null || value === undefined ? "Unavailable" : `${(value * 100).toFixed(1)}%`;
}

/** Recent updates read as an age. Older ones show the date, which is easier to judge than "57 d". */
function updatedLabel(iso: string | null | undefined) {
  if (!iso) return "Unavailable";
  const updated = new Date(iso);
  const minutes = Math.max(0, Math.round((Date.now() - updated.getTime()) / 60_000));
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 48) return `${hours} h ago`;
  return utcDate(iso);
}

function CoverageMeter({
  label,
  value,
  loading,
}: {
  label: string;
  value: number | null | undefined;
  loading: boolean;
}) {
  const width = loading
    ? 28
    : value === null || value === undefined
      ? 0
      : Math.max(0, Math.min(1, value)) * 100;
  const tone = value !== null && value !== undefined && value >= 0.99 ? "good" : "warn";

  return (
    <div className={`foundation-meter${loading ? " loading" : ""}`}>
      <span>{label}</span>
      <span className="foundation-track" aria-hidden="true">
        <span className={loading ? "loading" : tone} style={{ width: `${width}%` }} />
      </span>
      <code>{loading ? "Loading" : percent(value)}</code>
    </div>
  );
}

export function DataFoundation({
  runs,
  foundation: { data, sourceStatuses, cacheLoaded },
}: {
  runs: SessionRun[];
  foundation: Foundation;
}) {
  const [open, setOpen] = useState(true);
  const topCompanies = useMemo(
    () => [...data.companies].sort((left, right) => right.chunk_count - left.chunk_count).slice(0, 5),
    [data.companies],
  );
  const maxChunks = Math.max(1, ...topCompanies.map((company) => company.chunk_count));
  const nyse = data.companies.filter((company) => company.exchange?.toUpperCase() === "NYSE").length;
  const nasdaq = data.companies.filter((company) =>
    company.exchange?.toUpperCase().includes("NASDAQ"),
  ).length;
  const operations = data.operations;
  const issuerCount = data.coverage?.indexed_count ?? operations?.company_count;
  const filingCount = data.coverage?.document_count ?? operations?.document_count;
  const chunkCount = data.coverage?.chunk_count ?? operations?.chunk_count;
  const coverageLoading = sourceStatuses.coverage === "loading" && !data.coverage;
  const companiesLoading = sourceStatuses.companies === "loading" && !data.companies.length;
  const operationsLoading = sourceStatuses.operations === "loading" && !operations;
  const corpusLoading = issuerCount === undefined && (coverageLoading || operationsLoading);
  const strip = [
    { label: "companies available", value: compactNumber(issuerCount), loading: corpusLoading },
    { label: "filings", value: compactNumber(filingCount), loading: corpusLoading },
    { label: "search passages", value: compactNumber(chunkCount), loading: corpusLoading },
    {
      label: "vector coverage",
      value: percent(operations?.embedding_coverage),
      loading: operationsLoading,
    },
    {
      label: "last successful update",
      value: updatedLabel(operations?.latest_ingestion_completed_at),
      loading: operationsLoading,
    },
    ...(runs.length
      ? [
          {
            label: "median response time",
            value: formatLatency(median(runs.map((run) => run.latencyMs))),
            loading: false,
          },
        ]
      : []),
  ];
  const operationMeters = [
    { label: "Filings split into passages", value: operations?.document_chunk_coverage },
    { label: "Vector coverage", value: operations?.embedding_coverage },
    { label: "Freshness ratio", value: operations?.freshness_ratio },
    { label: "Update success", value: operations?.recent_ingestion_success_rate },
  ];
  const pendingSources = Object.values(sourceStatuses).filter((status) => status === "loading").length;
  const failedSources = Object.values(sourceStatuses).filter((status) => status === "error").length;
  const noData = !data.coverage && !data.companies.length && !data.operations;
  const unavailable = pendingSources === 0 && noData;
  const refreshDelayed = failedSources > 0 && !unavailable;

  return (
    <section
      className={`data-foundation${open ? " open" : ""}${unavailable ? " unavailable" : ""}`}
      aria-label="Data status"
      aria-busy={pendingSources > 0}
    >
      <button
        type="button"
        className="foundation-bar"
        onClick={() => setOpen((current) => !current)}
        aria-expanded={open}
        aria-controls="foundation-details"
      >
        <span className="foundation-title">
          <span className="foundation-live" aria-hidden="true" />
          Data status
        </span>
        <span className="foundation-stats">
          {strip.map((item) => (
            <span className="foundation-stat" key={item.label}>
              <strong
                className={item.loading || item.value === "Unavailable" ? "loading" : undefined}
              >
                {item.loading ? "Loading" : item.value}
              </strong>
              <small>{item.label}</small>
            </span>
          ))}
        </span>
        <span className="foundation-inspect">
          Details <ChevronDown size={14} aria-hidden="true" />
        </span>
      </button>

      {open && (
        <div className="foundation-details" id="foundation-details">
          {(unavailable || refreshDelayed) && (
            <div className="foundation-service-error" role="status">
              <CircleAlert size={16} aria-hidden="true" />
              <span>
                <strong>
                  {unavailable ? "Live data service unavailable." : "Live refresh delayed."}
                </strong>{" "}
                {cacheLoaded
                  ? "Showing the most recent saved metrics where available."
                  : "Some data metrics could not be loaded."}
              </span>
            </div>
          )}
          <section className="foundation-column">
            <h3>
              <Building2 size={16} aria-hidden="true" /> Company coverage
            </h3>
            <p>
              SEC filing coverage, matched to company metadata and searchable passages.
            </p>
            <div className="foundation-split">
              <span>
                <strong>
                  {coverageLoading
                    ? "Loading"
                    : (data.coverage?.sp500_indexed_count ?? "Unavailable")}
                </strong>{" "}
                S&amp;P 500 universe
              </span>
              <span>
                <strong>
                  {companiesLoading ? "Loading" : data.companies.length ? nyse : "Unavailable"}
                </strong>{" "}
                NYSE-listed
              </span>
              <span>
                <strong>
                  {companiesLoading ? "Loading" : data.companies.length ? nasdaq : "Unavailable"}
                </strong>{" "}
                Nasdaq-listed
              </span>
            </div>
            <div className="foundation-company-list" role="list" aria-label="Companies with the most filing passages">
              {topCompanies.map((company) => (
                <div className="foundation-company" role="listitem" key={company.ticker}>
                  <span className="foundation-ticker">{company.ticker}</span>
                  <span className="foundation-track" aria-hidden="true">
                    <span style={{ width: `${(company.chunk_count / maxChunks) * 100}%` }} />
                  </span>
                  <code>{compactNumber(company.chunk_count)} passages</code>
                </div>
              ))}
              {companiesLoading && (
                <p className="foundation-unavailable loading" role="status">
                  <LoaderCircle className="spin" size={14} aria-hidden="true" /> Loading company coverage
                </p>
              )}
              {!topCompanies.length && !companiesLoading && (
                <p className="foundation-unavailable">
                  <Database size={14} aria-hidden="true" /> Company coverage is temporarily unavailable.
                </p>
              )}
            </div>
          </section>

          <section className="foundation-column">
            <h3>
              <Gauge size={16} aria-hidden="true" /> Operations
            </h3>
            <p>Each filing is checked before it becomes searchable.</p>
            <div className="foundation-meters">
              {operationMeters.map((meter) => (
                <CoverageMeter key={meter.label} {...meter} loading={operationsLoading} />
              ))}
            </div>
            <div className="foundation-ops">
              <span>
                <Activity size={13} aria-hidden="true" />
                <strong>
                  {operationsLoading
                    ? "Loading"
                    : updatedLabel(operations?.latest_ingestion_completed_at)}
                </strong>{" "}
                last update
              </span>
              <span>
                <ShieldCheck size={13} aria-hidden="true" />
                <strong>
                  {operationsLoading
                    ? "Loading"
                    : (operations?.documents_without_chunks ?? "Unavailable")}
                </strong>{" "}
                filings without passages
              </span>
              <span>
                <Database size={13} aria-hidden="true" />
                <strong>
                  {operationsLoading
                    ? "Loading"
                    : compactNumber(operations?.chunks_without_embeddings)}
                </strong>{" "}
                passages without vectors
              </span>
            </div>
          </section>

          <UniverseAudit />
        </div>
      )}
    </section>
  );
}
