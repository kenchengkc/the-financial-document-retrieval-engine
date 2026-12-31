"use client";

import {
  ArrowRight,
  Braces,
  CalendarClock,
  CircleAlert,
  FileDiff,
  Layers3,
  LoaderCircle,
  Search,
  SlidersHorizontal,
} from "lucide-react";
import { FormEvent, useState } from "react";

import { runSearch } from "@/lib/api";
import type { SearchFilters, SearchResponse } from "@/lib/types";

import {
  EvidenceCard,
  ResultAnalysis,
  formatLatency,
  rankDeltas,
  type SessionRun,
} from "./instruments";
import { RetrieveResearchTool } from "./retrieve-research-tool";
import { ResultHandoff } from "./result-handoff";

const FORM_OPTIONS = ["10-K", "10-Q", "8-K"];
export type RetrieveTool = "search" | "compare" | "facts" | "dataset";

const RETRIEVE_TOOLS = [
  {
    id: "search" as const,
    label: "Search text",
    description: "Rank relevant passages",
    icon: Search,
  },
  {
    id: "compare" as const,
    label: "Compare filings",
    description: "Review disclosure changes",
    icon: FileDiff,
  },
  {
    id: "facts" as const,
    label: "Financial facts",
    description: "Query reported values",
    icon: Braces,
  },
  {
    id: "dataset" as const,
    label: "Build dataset",
    description: "Export issuer-period rows",
    icon: Layers3,
  },
];

function splitList(value: string): string[] {
  return value
    .split(/[,\s]+/)
    .map((item) => item.trim())
    .filter(Boolean);
}

export function RetrievePanel({
  tool,
  onTool,
  onRun,
}: {
  tool: RetrieveTool;
  onTool: (tool: RetrieveTool) => void;
  onRun?: (run: SessionRun) => void;
}) {
  const [query, setQuery] = useState("");
  const [tickers, setTickers] = useState("");
  const [sections, setSections] = useState("");
  const [forms, setForms] = useState<string[]>(["10-K"]);
  const [asOf, setAsOf] = useState("");
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<SearchResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  function toggleForm(form: string) {
    setForms((current) =>
      current.includes(form) ? current.filter((item) => item !== form) : [...current, form],
    );
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!query.trim() || loading) return;
    setLoading(true);
    setResult(null);
    setError(null);
    const filters: SearchFilters = {};
    const tickerList = splitList(tickers).map((item) => item.toUpperCase());
    if (tickerList.length) filters.tickers = tickerList;
    if (forms.length) filters.form_types = forms;
    if (sections.trim()) filters.sections = [sections.trim()];
    if (asOf) filters.as_of = `${asOf}T00:00:00+00:00`;
    try {
      const response = await runSearch(query.trim(), filters, 8);
      setResult(response);
      const top = response.results[0]?.rerank_score ?? 0;
      onRun?.({
        mode: "retrieve",
        latencyMs: response.latency_ms,
        grounded: response.results.length > 0,
        abstained: false,
        topScore: top ?? 0,
        confidence: 0,
      });
    } catch (cause) {
      setResult(null);
      setError(cause instanceof Error ? cause.message : "The search failed.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="mode-panel">
      <div className="panel-intro">
        <p className="eyebrow">SEC filing search</p>
        <h2>Retrieve</h2>
        <p className="panel-lede">
          Search filing text, compare disclosures, look up reported financial data, or export
          company-period research data.
        </p>
      </div>

      <div className="retrieve-tools" role="tablist" aria-label="Retrieval research tools">
        {RETRIEVE_TOOLS.map((item) => {
          const Icon = item.icon;
          return (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-label={item.label}
              aria-selected={tool === item.id}
              className={tool === item.id ? "on" : undefined}
              onClick={() => onTool(item.id)}
            >
              <Icon size={15} aria-hidden="true" />
              <span className="retrieve-tool-copy">
                <strong>{item.label}</strong>
                <small>{item.description}</small>
              </span>
            </button>
          );
        })}
      </div>

      {tool === "search" ? (
        <>
          <form className="retrieve-form" onSubmit={submit}>
            <div className="rf-query">
              <SlidersHorizontal size={18} aria-hidden="true" />
              <input
                aria-label="Search query"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Search filings: data center capacity constraints…"
              />
              <button type="submit" disabled={loading}>
                {loading ? (
                  <LoaderCircle className="spin" size={16} />
                ) : (
                  <ArrowRight size={16} />
                )}
                {loading ? "Searching" : "Search"}
              </button>
            </div>

            <div className="rf-controls">
              <label className="rf-field">
                <span>Tickers</span>
                <input
                  value={tickers}
                  onChange={(event) => setTickers(event.target.value)}
                  placeholder="AAPL, MSFT"
                />
              </label>
              <label className="rf-field">
                <span>Section contains</span>
                <input
                  value={sections}
                  onChange={(event) => setSections(event.target.value)}
                  placeholder="Risk Factors"
                />
              </label>
              <label className="rf-field rf-asof">
                <span>
                  <CalendarClock size={12} aria-hidden="true" /> As-of date
                </span>
                <input
                  type="date"
                  aria-describedby="search-date-help"
                  value={asOf}
                  onChange={(event) => setAsOf(event.target.value)}
                />
              </label>
              <div className="rf-field rf-forms">
                <span>Form type</span>
                <div className="rf-chips">
                  {FORM_OPTIONS.map((form) => (
                    <button
                      key={form}
                      type="button"
                      className={forms.includes(form) ? "on" : undefined}
                      onClick={() => toggleForm(form)}
                    >
                      {form}
                    </button>
                  ))}
                </div>
              </div>
            </div>
            <small id="search-date-help" className="muted">
              The cutoff is midnight UTC at the start of the selected date. To include filings
              accepted later that day, choose the next date.
            </small>
          </form>

          {error && (
            <div className="notice error" role="alert">
              <CircleAlert size={19} />
              <div>
                <strong>Search failed</strong>
                <p>{error}</p>
              </div>
            </div>
          )}

          <ResultHandoff shape="retrieve" loading={loading} ready={!!result}
            status={loading ? "Searching filings" : result ? `${result.results.length} passages found` : ""}>
            {result && (
              <div className="retrieve-results">
                <div className="rr-summary">
                  <span>
                    <strong>{result.results.length}</strong> ranked passages
                  </span>
                  <span>{formatLatency(result.latency_ms)}</span>
                  <span className={asOf ? "pit-on" : "pit-off"}>
                    <CalendarClock size={13} aria-hidden="true" />
                    {asOf ? `As-of date: ${asOf}` : "Latest available"}
                  </span>
                </div>
                {result.results.length === 0 ? (
                  <p className="muted">No passages matched these filters.</p>
                ) : (
                  (() => {
                    const deltas = rankDeltas(result.results);
                    return (
                      <>
                        <ResultAnalysis candidates={result.results} />
                        <div className="evidence-list">
                          {result.results.map((candidate, index) => (
                            <EvidenceCard
                              key={candidate.chunk_id}
                              candidate={candidate}
                              index={index}
                              defaultOpen={index === 0}
                              rankDelta={deltas.get(candidate.chunk_id)}
                            />
                          ))}
                        </div>
                      </>
                    );
                  })()
                )}
              </div>
            )}
          </ResultHandoff>

          {!result && !error && !loading && (
            <div className="empty-state compact">
              <CalendarClock size={26} />
              <h3>Search filings as of a date</h3>
              <p>Leave the date blank to search without a cutoff.</p>
            </div>
          )}
        </>
      ) : (
        <RetrieveResearchTool tool={tool} />
      )}
    </div>
  );
}
