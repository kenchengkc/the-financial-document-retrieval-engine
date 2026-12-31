"use client";

import { Building2, ChevronDown, CircleAlert, Database, LoaderCircle } from "lucide-react";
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

export function DataFoundation({
  runs,
  foundation: { data, sourceStatuses },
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
  const { coverage } = data;
  const coverageLoading = sourceStatuses.coverage === "loading" && !coverage;
  const companiesLoading = sourceStatuses.companies === "loading" && !data.companies.length;
  const latestFiling = coverage?.latest_filing_date;
  const searchUpdate = coverage?.last_embedding_update_at;
  const strip = [
    { label: "companies", value: compactNumber(coverage?.indexed_count) },
    { label: "filings", value: compactNumber(coverage?.document_count) },
    { label: "passages", value: compactNumber(coverage?.chunk_count) },
    { label: "Latest filing", value: latestFiling ? utcDate(latestFiling) : "Unavailable" },
  ].map((item) => ({ ...item, loading: coverageLoading }));
  if (runs.length) {
    strip.push({
      label: "median response time",
      value: formatLatency(median(runs.map((run) => run.latencyMs))),
      loading: false,
    });
  }
  const figures = [
    { label: "Companies covered", value: coverage?.indexed_count },
    { label: "Searchable filings", value: coverage?.searchable_filing_count },
    { label: "Historical filings", value: coverage?.historical_filing_count },
    { label: "Last semantic search update", value: searchUpdate ? utcDate(searchUpdate) : null },
  ];
  const pendingSources = Object.values(sourceStatuses).filter((status) => status === "loading").length;
  const failedSources = Object.values(sourceStatuses).filter((status) => status === "error").length;
  const noData = !coverage && !data.companies.length;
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
                Some figures could not be loaded.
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
                    : (coverage?.sp500_indexed_count ?? "Unavailable")}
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

          <section className="foundation-column" aria-labelledby="data-coverage-title">
            <h3 id="data-coverage-title">
              <Database size={16} aria-hidden="true" /> Data coverage
            </h3>
            <p>
              New filings can match keywords before they match by meaning.
              Historical filings don’t appear in search results.
            </p>
            <dl className="foundation-coverage">
              {figures.map(({ label, value }) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd>
                    {coverageLoading ? "Loading" : (value?.toLocaleString("en-US") ?? "Unavailable")}
                  </dd>
                </div>
              ))}
            </dl>
          </section>

          <UniverseAudit />
        </div>
      )}
    </section>
  );
}
