"use client";

import { ArrowUpRight } from "lucide-react";
import { useState } from "react";

import lab from "../lab.module.css";
import examples from "./examples.json";
import styles from "./ratios.module.css";

const dateFormat = new Intl.DateTimeFormat("en-US", {
  month: "short", day: "numeric", year: "numeric", timeZone: "UTC",
});
const day = (date: string) => dateFormat.format(new Date(date));
const scaleName: Record<number, string> = { 0: "", 3: "thousand", 6: "million", 9: "billion" };

// Transcribed from the two linked MD&A tables, independently of the tagged cells.
type Summary = { anchor: string; title: string; assets: string; liabilities: string; ratio: string };
const summaries: Partial<Record<string, Summary>> = {
  "0000093410-25-000009": {
    anchor: "ide8717194b4f4760a110dbf39ab1f2e5_247",
    title: "Current Ratio",
    assets: "40,911",
    liabilities: "38,558",
    ratio: "1.1",
  },
  "0000051143-25-000052": {
    anchor: "i8ff0180b0cc14fc2a3beaa9a33458adb_376",
    title: "IBM Working Capital",
    assets: "34,253",
    liabilities: "37,726",
    ratio: "0.91:1",
  },
};

function amount(cell: typeof examples[number]["numerator"]) {
  const sign = cell.amount.startsWith("-") ? "−" : "";
  return `${sign}$${cell.displayed} ${scaleName[cell.scale] ?? `× 10^${cell.scale}`}`.trim();
}

export function RatioReplay() {
  const [filing, setFiling] = useState(examples[0]);
  const [released, setReleased] = useState(true);
  const [reported, setReported] = useState(false);
  const { company, metric, numerator, denominator, period_start, period_end } = filing;
  const available = Date.parse(filing.available_at);
  const cutoffs = [available - 1000, available];
  const current = metric === "current_ratio";
  const summary = released && current ? summaries[filing.accession_number] : undefined;
  const disclosure = reported ? summary : undefined;
  const question = period_start
    ? `What was ${company}’s operating margin from ${day(period_start)} to ${day(period_end)}?`
    : `What was ${company}’s current ratio on ${day(period_end)}?`;
  const choices = examples.filter((item) => item.metric === metric);

  function switchMetric(next: string) {
    const options = examples.filter((item) => item.metric === next);
    setFiling(options.find((item) => item.company === company) ?? options[0]);
    setReported(false);
  }

  return (
    <div className={lab.workspace}>
      <section className={`${lab.controls} ${styles.filters}`} aria-label="Replay controls">
        <label className={lab.field}>
          Metric
          <select value={metric} onChange={(event) => switchMetric(event.target.value)}>
            <option value="current_ratio">Current ratio</option>
            <option value="operating_margin">Operating margin</option>
          </select>
        </label>
        <label className={lab.field}>
          Company
          <select value={filing.accession_number} onChange={(event) => setFiling(
            choices.find((item) => item.accession_number === event.target.value)!
          )}>
            {choices.map((item) => (
              <option key={item.accession_number} value={item.accession_number}>
                {item.company} · {item.form_type}
              </option>
            ))}
          </select>
        </label>
        <fieldset className={lab.fieldset}>
          <legend>Evidence cutoff</legend>
          <div className={lab.choices}>
            {cutoffs.map((cutoff) => {
              const atAcceptance = cutoff === available;
              const iso = new Date(cutoff).toISOString();
              return (
                <label key={cutoff}>
                  <input type="radio" name="cutoff" checked={released === atAcceptance}
                    onChange={() => setReleased(atAcceptance)} />
                  {atAcceptance ? "At acceptance" : "Before acceptance"}
                  <time dateTime={iso}>{day(iso)} <span>{iso.slice(11, 19)} UTC</span></time>
                </label>
              );
            })}
          </div>
        </fieldset>
      </section>
      <div className={`${lab.study} ${styles.study}`}>
        <section className={lab.decision} aria-labelledby="question">
          <h2 id="question">{question}</h2>
          <div className={lab.finding} aria-live="polite">
            {!released ? (
              <>
                <strong className={lab.verdict}>Insufficient evidence</strong>
                <p>The SEC accepts this {filing.form_type} one second later.</p>
              </>
            ) : disclosure ? (
              <>
                <strong className={styles.value}>{disclosure.ratio}</strong>
                <p>As printed in the {disclosure.title} table.</p>
              </>
            ) : (
              <>
                <strong className={styles.value}>{filing.value.replace("-", "−")}{current ? "×" : "%"}</strong>
                <p className={styles.equation}>
                  <span>{amount(numerator)}</span> ÷ <span>{amount(denominator)}{!current && " × 100"}</span>
                </p>
              </>
            )}
          </div>
          <div className={`${lab.comparison} ${styles.comparison}`}>
            <span>{current ? "Current assets ÷ current liabilities" : "Operating income ÷ revenue × 100"}</span>
            {summary && (
              <div className={styles.toggle} role="group" aria-label="Ratio source">
                <button type="button" aria-pressed={!reported} onClick={() => setReported(false)}>Calculated</button>
                <button type="button" aria-pressed={reported} onClick={() => setReported(true)}>As reported</button>
              </div>
            )}
          </div>
        </section>
        {disclosure ? (
          <section className={`${lab.evidence} ${lab.results}`} aria-labelledby="summary">
            <h3 id="summary">Reported figures</h3>
            <table aria-labelledby="summary">
              <thead><tr><th>USD in millions</th><th>{day(period_end)}</th></tr></thead>
              <tbody>
                <tr><th scope="row">Current assets</th><td>{disclosure.assets}</td></tr>
                <tr><th scope="row">Current liabilities</th><td>{disclosure.liabilities}</td></tr>
                <tr><th scope="row">Current ratio</th><td>{disclosure.ratio}</td></tr>
              </tbody>
            </table>
            <a className={`${lab.link} ${styles.source}`} href={`${filing.source_url}#${disclosure.anchor}`} target="_blank" rel="noreferrer">
              {disclosure.title} in the {filing.form_type} <ArrowUpRight size={14} aria-hidden="true" />
            </a>
          </section>
        ) : released && (
          <section className={lab.evidence} aria-labelledby="source-cells">
            <h3 id="source-cells">Source cells</h3>
            {[numerator, denominator].map((cell) => (
              <a key={cell.fact_id} className={styles.cell} href={`${filing.source_url}#${cell.fact_id}`}
                target="_blank" rel="noreferrer">
                <span>
                  <b>{cell.label}</b>
                  <small>{cell.concept} · {cell.fact_id}</small>
                </span>
                <span>{amount(cell)}</span>
                <ArrowUpRight size={16} aria-hidden="true" />
              </a>
            ))}
            {summary && (
              <p className={styles.note}>
                {company} reports {summary.ratio}. The calculation above rounds to two decimal places.
              </p>
            )}
            <a className={`${lab.link} ${styles.source}`} href={filing.source_url} target="_blank" rel="noreferrer">
              SEC filing {filing.accession_number} <ArrowUpRight size={14} aria-hidden="true" />
            </a>
          </section>
        )}
      </div>
    </div>
  );
}
