"use client";

import { ArrowUpRight } from "lucide-react";
import { type ReactNode, useState } from "react";
import comparison from "./comparison.json";
import direction from "./direction.json";
import grammar from "./grammar.json";
import hybrid from "./hybrid.json";
import ownership from "./ownership.json";
import payment from "./payment.json";
import report from "./report.json";
import revised from "./revised.json";
import scope from "./scope.json";
import scoped from "./scoped.json";
import transaction from "./transaction.json";
import transfer from "./transfer.json";
import styles from "./lab.module.css";

const variants = [
  ["original", "Use the original filing"],
  ["removed", "Remove the closing passage"],
  ["planned", "Change completed to planned"],
  ["paraphrase", "Reword the closing passage"],
  ["earlier", "Move the closing date one day earlier"],
] as const;

const dateFormat = new Intl.DateTimeFormat("en-US", {
  month: "short", day: "numeric", year: "numeric", timeZone: "UTC",
});
const timeFormat = new Intl.DateTimeFormat("en-GB", {
  hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23", timeZone: "UTC",
});
const pct = new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: 1 });
const scorePct = new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: 2 });
const dateLabel = (value: string) => dateFormat.format(new Date(value));
const timestamp = (value: string) => `${dateLabel(value)} · ${timeFormat.format(new Date(value))} UTC`;
const answerLabel = (value: string) => value === "yes" ? "Yes" : value === "no" ? "No" : "Insufficient evidence";
const allTrials = report.deals.flatMap((deal) => deal.trials);
const originals = allTrials.filter((trial) => trial.variant === "original");
const originalCorrect = originals.filter((trial) => trial.verdict === trial.expected).length;
const originalBaselineCorrect = originals.filter((trial) => trial.baseline === trial.expected).length;

const recognition = { ...revised, methods: revised.methods.slice(-3) };
const [previousReader, clauseReader] = scoped.methods.slice(-2);

function ComparisonTable({ study, heading, children }: {
  study: Pick<typeof comparison, "issuers" | "total" | "pairs" | "methods">;
  heading: string;
  children?: ReactNode;
}) {
  const measures = [
    ["Buyers with both dates correct", "both_dates", study.issuers],
    ["Individual dates correct at filing", "at_filing", 2 * study.issuers],
    ["Correct across all trials", "correct", study.total],
    ["Original and edit both correct", "paired", study.pairs],
  ] as const;
  return (
    <table className={styles.comparisonTable} aria-labelledby={heading}>
      <thead>
        <tr>
          <th scope="col">Measure</th>
          {study.methods.map((method) => <th key={method.name} scope="col">{method.name}</th>)}
        </tr>
      </thead>
      <tbody>
        {measures.map(([label, field, denominator]) => (
          <tr key={field}>
            <th scope="row">{label}</th>
            {study.methods.map((method) => <td key={method.name}>{method[field]}/<wbr />{denominator}</td>)}
          </tr>
        ))}
        {children}
        <tr>
          <th scope="row">Wrong yes or no answers</th>
          {study.methods.map((method) => (
            <td key={method.name}>{method.answered ? <>{method.wrong}/<wbr />{method.answered}</> : "No calls"}</td>
          ))}
        </tr>
      </tbody>
    </table>
  );
}

function RoleTable({ study, heading, children }: {
  study: Pick<typeof direction, "issuers" | "methods">;
  heading: string;
  children: ReactNode;
}) {
  return (
    <table className={styles.comparisonTable} aria-labelledby={heading}>
      <thead>
        <tr><th scope="col">Test</th><th scope="col">Before</th><th scope="col">After</th></tr>
      </thead>
      <tbody>
        {children}
        <tr>
          <th scope="row">Real filings with both dates correct</th>
          {study.methods.map((m) => <td key={m.name}>{m.both_dates}/{study.issuers}</td>)}
        </tr>
      </tbody>
    </table>
  );
}

export function FilingExperiment() {
  const [dealId, setDealId] = useState(report.deals[0].id);
  const [dateIndex, setDateIndex] = useState(1);
  const [cutoffIndex, setCutoffIndex] = useState(1);
  const [variant, setVariant] = useState("original");
  const [thresholdIndex, setThresholdIndex] = useState(50);

  const deal = report.deals.find((item) => item.id === dealId)!;
  const by = deal.dates[dateIndex];
  const cutoff = deal.cutoffs[cutoffIndex];
  const trial = deal.trials.find((item) => item.by === by && item.cutoff === cutoff && item.variant === variant)!;
  const point = report.risk_curve[thresholdIndex];
  const cueCalibration = Object.entries(report.calibration).find(([cue]) => cue === trial.cue)?.[1];
  const missedAnswers = allTrials.filter((item) => item.expected !== "unknown" &&
    (item.verdict === "unknown" || item.confidence === null || item.confidence < point.threshold)).length;
  const withheld = trial.verdict !== "unknown" && (trial.confidence === null || trial.confidence < point.threshold);
  const verdict = withheld ? "Answer withheld" : answerLabel(trial.verdict);
  const closing = deal.sources[deal.sources.length - 1].accession;
  const sources = deal.sources.filter((source) => Date.parse(source.available_at) <= Date.parse(cutoff)
    && (source.accession !== closing || variant !== "removed")).toReversed();

  return (
    <>
      <div className={styles.workspace}>
        <section className={styles.controls} aria-label="Experiment controls">
          <label className={styles.field}>
            Acquisition
            <select value={dealId} onChange={(event) => { setDealId(event.target.value); setVariant("original"); }}>
              {report.deals.map((item) => <option key={item.id} value={item.id}>{item.issuer} / {item.target}</option>)}
            </select>
          </label>
          <fieldset className={styles.fieldset}>
            <legend>Closed by</legend>
            <div className={styles.choices}>
              {deal.dates.map((value, index) => (
                <label key={value}>
                  <input type="radio" name="by" checked={dateIndex === index} onChange={() => setDateIndex(index)} />
                  {dateLabel(value)}
                </label>
              ))}
            </div>
          </fieldset>
          <fieldset className={styles.fieldset}>
            <legend>Evidence cutoff</legend>
            <div className={styles.choices}>
              {deal.cutoffs.map((value, index) => (
                <label key={value}>
                  <input type="radio" name="cutoff" checked={cutoffIndex === index}
                    onChange={() => { setCutoffIndex(index); setVariant("original"); }} />
                  <span>{index === 0 ? "Just before filing" : "At filing"}<small>{timestamp(value)}</small></span>
                </label>
              ))}
            </div>
          </fieldset>
          <label className={styles.field}>
            Change the evidence
            <select value={variant} disabled={cutoffIndex === 0} onChange={(event) => setVariant(event.target.value)}>
              {variants.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
            </select>
          </label>
          {cutoffIndex === 0 && <p className={styles.hint}>The closing passage becomes available at filing.</p>}
        </section>
        <div className={styles.study}>
          <section className={styles.decision} aria-labelledby="claim">
            <h2 id="claim">Had {deal.issuer} acquired {deal.target} by {dateLabel(by)}?</h2>
            <div className={styles.finding} aria-live="polite">
              {variant !== "original" && <span className={styles.simulatedVerdict}>Simulated result</span>}
              <strong className={styles.verdict}>{verdict}</strong>
              <p>{withheld
                ? `The rule returned “${answerLabel(trial.verdict)}” but did not meet the ${pct.format(point.threshold)} confidence requirement.`
                : trial.reason}</p>
              {trial.verdict !== trial.expected && <p>Expected answer for this trial: <b>{answerLabel(trial.expected)}</b>.</p>}
            </div>
            <div className={styles.comparison}>
              <span>Date-only baseline <b>{answerLabel(trial.baseline)}</b></span>
              {trial.confidence !== null && <span>Rule confidence <b>{pct.format(trial.confidence)}</b>
                {cueCalibration && <>({cueCalibration.issuers} issuers with similar wording)</>}
              </span>}
            </div>
          </section>
          <section className={styles.evidence} aria-labelledby="passages">
            <h3 id="passages">Evidence at the cutoff</h3>
            {sources.length === 0 && <p className={styles.empty}>No eligible passage is available for this deal at the selected cutoff.</p>}
            {sources.map((source) => {
              const edited = source.accession === closing && trial.edited_text !== null;
              return (
                <article key={source.accession} className={edited ? styles.simulation : styles.source}>
                  {edited ? (
                    <>
                      <h4>Simulated passage</h4>
                      <p>{trial.edited_text}</p>
                    </>
                  ) : (
                    <>
                      <h4>{trial.citation === source.accession ? "Cited passage" : "Available passage"} <span>· {source.form}</span></h4>
                      <blockquote>{source.text}</blockquote>
                      <a href={source.url} className={styles.link} target="_blank" rel="noreferrer">
                        SEC filing {source.accession} <ArrowUpRight size={14} aria-hidden="true" />
                      </a>
                      <span className={styles.sourceTime}>Accepted {timestamp(source.available_at)}</span>
                    </>
                  )}
                </article>
              );
            })}
            {variant === "removed" && <p className={styles.editNote}>Simulated removal. The closing passage is excluded from this trial.</p>}
          </section>
        </div>
      </div>
      <section className={styles.calibration} aria-labelledby="calibration">
        <div>
          <h2 id="calibration">When should the lab answer?</h2>
          <p>Confidence estimates how often the rule was right on similar wording from a separate set of issuers. That rate is smoothed to account for small samples. Raise the minimum to withhold more answers.</p>
          <label className={styles.sliderLabel} htmlFor="threshold">Minimum confidence <strong>{pct.format(point.threshold)}</strong></label>
          <input id="threshold" className={styles.slider} type="range" min="0" max={report.risk_curve.length - 1} step="1"
            value={thresholdIndex} aria-valuetext={pct.format(point.threshold)} onChange={(event) => setThresholdIndex(Number(event.target.value))} />
        </div>
        <div className={styles.pilot} aria-live="polite">
          <dl>
            <div>
              <dt>Trials answered</dt>
              <dd>{point.answered} / {report.total}<small>{pct.format(point.answered / report.total)} coverage</small></dd>
            </div>
            <div>
              <dt>Wrong answers</dt>
              <dd>
                {point.answered ? `${point.errors} / ${point.answered}` : "—"}
                <small>{point.answered ? `${pct.format(point.errors / point.answered)} error rate` : "No answered trials"}</small>
              </dd>
            </div>
          </dl>
          <div className={styles.bar} aria-hidden="true">
            <span style={{ width: pct.format((point.answered - point.errors) / report.total) }} />
            <span style={{ width: pct.format(point.errors / report.total) }} />
          </div>
          <p className={styles.pilotNote}>
            Of {report.total} trials, {missedAnswers} had enough evidence for an answer but received none.
            The error rate counts only yes or no answers.
          </p>
        </div>
      </section>
      <section className={styles.results} aria-labelledby="results">
        <h2 id="results">Pilot results</h2>
        <p>
          We estimated confidence using {report.calibration_issuers} companies and tested the rule
          on {report.evaluation_issuers} others. The date-only baseline treats a single date in a
          passage mentioning the target as its closing date. The table counts correct decisions
          to report insufficient evidence and ignores the slider setting.
        </p>
        <table>
          <thead><tr><th scope="col">Measure</th><th scope="col">Text rule</th><th scope="col">Date only</th></tr></thead>
          <tbody>
            <tr><th scope="row">Accuracy across all trials</th><td>{scorePct.format(report.accuracy)}</td><td>{scorePct.format(report.baseline_accuracy)}</td></tr>
            <tr><th scope="row">Correct on original excerpts</th><td>{originalCorrect}/{originals.length}</td><td>{originalBaselineCorrect}/{originals.length}</td></tr>
            <tr><th scope="row">Correct on both the original and changed evidence</th><td>{scorePct.format(report.pair_accuracy)}</td><td>{scorePct.format(report.baseline_pair_accuracy)}</td></tr>
          </tbody>
        </table>
        {report.brier !== null && <p>The text rule’s confidence error on definite answers was {report.brier.toFixed(3)} (Brier score, lower is better).</p>}
      </section>
      <section className={styles.results} aria-labelledby="model-comparison">
        <h2 id="model-comparison">Can a small language model read the closing date?</h2>
        <p>
          Natural language inference asks whether a passage supports a claim, contradicts it, or
          leaves the answer open. We tested a local model and the two rules on acquisitions
          by {comparison.issuers} new buyers. The controls above apply to the earlier pilot.
        </p>
        <p>
          To count a buyer as correct on the main test, a method must use the original filing to
          answer “no” for the day before closing and “yes” for the closing date.
        </p>
        <ComparisonTable study={comparison} heading="model-comparison" />
        <p>
          <strong>Moving the closing date earlier exposed a problem.</strong> We kept the
          deadline fixed and moved the closing back one day in the passage. The answer
          should still be yes. The model switched from yes to no for 28 of 32 buyers.
        </p>
        <p>
          <a className={styles.link} href="https://github.com/kenchengkc/the-financial-document-retrieval-engine/blob/main/docs/evaluations/local_nli.md">
            Read the findings and reproduce the test <ArrowUpRight size={14} aria-hidden="true" />
          </a>
        </p>
      </section>
      <section className={styles.results} aria-labelledby="hybrid-comparison">
        <h2 id="hybrid-comparison">Can the model recognize a closing and leave the dates to code?</h2>
        <p>
          The hybrid checks for uncertain wording and hides the date before asking DeBERTa
          whether the buyer completed the deal. If the model confirms it, code compares
          the date with the deadline. We tested all four methods on {hybrid.issuers} new buyers.
        </p>
        <p>
          We moved each closing one day earlier and kept the deadline fixed. The answer
          should still be yes. In a separate test we replaced the deal with a distribution
          partnership. That leaves too little evidence to answer.
        </p>
        <ComparisonTable study={hybrid} heading="hybrid-comparison">
          <tr>
            <th scope="row">Earlier close correctly answered yes</th>
            {hybrid.methods.map((method) => <td key={method.name}>{method.earlier}/{hybrid.issuers}</td>)}
          </tr>
          <tr>
            <th scope="row">Correctly withheld on partnerships</th>
            {hybrid.methods.map((method) => <td key={method.name}>{method.partnership}/{2 * hybrid.issuers}</td>)}
          </tr>
        </ComparisonTable>
        <p>
          <strong>The hybrid avoided all 30 date reversals.</strong> It answered yes for
          24 earlier closings and withheld eight answers. On the original filings, direct
          DeBERTa got both dates right for three more buyers. The hybrid fell short on
          that main test.
        </p>
        <p>
          <a className={styles.link} href="https://github.com/kenchengkc/the-financial-document-retrieval-engine/blob/main/docs/evaluations/hybrid_nli.md">
            Read the results and reproduce the test <ArrowUpRight size={14} aria-hidden="true" />
          </a>
        </p>
      </section>
      <section className={styles.results} aria-labelledby="closing-recognition">
        <h2 id="closing-recognition">Did the revised hybrid recognize more deals?</h2>
        <p>
          <strong>
            The two versions tied on {recognition.issuers} new buyers.
            Each got the same {recognition.methods[2].both_dates} deals right.
          </strong>{" "}
          The revised reader accepts more ways to state a closing date, including “effective”
          followed by a date. We also changed how we asked the model about the deal.
          The code that compares dates stayed the same.
        </p>
        <ComparisonTable study={recognition} heading="closing-recognition">
          <tr>
            <th scope="row">Yes changed to no after an earlier close</th>
            {recognition.methods.map((method) => <td key={method.name}>{method.reversals}</td>)}
          </tr>
        </ComparisonTable>
        <p>
          The revised filters stopped all four missed passages before they reached the model.
          CF Industries, for example, bought the interests it “did not already own.”
          The word “not” made the reader stop, even though the purchase went through.
        </p>
        <p>
          <a className={styles.link} href="https://github.com/kenchengkc/the-financial-document-retrieval-engine/blob/main/docs/evaluations/closing_recognition.md">
            See all four misses and rerun the test <ArrowUpRight size={14} aria-hidden="true" />
          </a>
        </p>
      </section>
      <section className={styles.results} aria-labelledby="closing-clauses">
        <h2 id="closing-clauses">Did the fixes work on other filings?</h2>
        <p>
          The new reader checks what a date or a word like “not” refers to before asking the
          same model about the deal. It recovered all four missed deals. On {scoped.issuers} new
          buyers, the two versions made identical decisions.
        </p>
        <table className={styles.comparisonTable} aria-labelledby="closing-clauses">
          <thead>
            <tr><th scope="col">Test</th><th scope="col">Before</th><th scope="col">After</th></tr>
          </thead>
          <tbody>
            <tr><th scope="row">Previous misses recovered</th><td>0/4</td><td>4/4</td></tr>
            <tr>
              <th scope="row">New buyers with both dates correct</th>
              <td>{previousReader.both_dates}/{scoped.issuers}</td>
              <td>{clauseReader.both_dates}/{scoped.issuers}</td>
            </tr>
            <tr><th scope="row">Fictional pairs passed</th><td>2/12</td><td>4/12</td></tr>
          </tbody>
        </table>
        <p>
          Each fictional pair describes a purchase and a similar event that leaves the deal
          uncertain. Both readers withheld answers on all 12 uncertain cases. The new reader
          recognized two more purchases described inside longer sentences.
        </p>
        <p>
          Neither reader answered before a filing was available or changed yes to no when
          we moved the closing earlier. Both missed five real deals, including a merger where
          the buyer called itself “the Company.”
        </p>
        <p>
          <a className={styles.link} href="https://github.com/kenchengkc/the-financial-document-retrieval-engine/blob/main/docs/evaluations/closing_clauses.md">
            See the five filings and the paired examples <ArrowUpRight size={14} aria-hidden="true" />
          </a>
        </p>
      </section>
      <section className={styles.results} aria-labelledby="acquisition-grammar">
        <h2 id="acquisition-grammar">Does grammar help identify the buyer?</h2>
        <p>
          We added a parser that links a verb to the companies involved, what changed
          hands and the date of the action. Both readers used the same local language
          model and the same code to compare dates.
        </p>
        <p>
          <strong>The current hybrid got both dates right for {grammar.methods[0].both_dates} of
          {" "}{grammar.issuers} new buyers. The grammar version got {grammar.methods[1].both_dates}.</strong>{" "}
          It missed two additional deals. In one filing, it read “Inc.” as the buyer
          and failed to connect it to the company name.
        </p>
        <ComparisonTable study={grammar} heading="acquisition-grammar">
          <tr>
            <th scope="row">Answers before disclosure</th>
            {grammar.methods.map((m) => <td key={m.name}>{m.early_answers}</td>)}
          </tr>
          <tr>
            <th scope="row">Yes changed to no after an earlier close</th>
            {grammar.methods.map((m) => <td key={m.name}>{m.reversals}</td>)}
          </tr>
        </ComparisonTable>
        <p>
          A separate test used 12 fictional pairs. Both readers passed four pairs,
          and both mistook “acquired from” for “acquired by.” We left the parser out.
        </p>
        <p>
          <a className={styles.link} href="https://github.com/kenchengkc/the-financial-document-retrieval-engine/blob/main/docs/evaluations/acquisition_grammar.md">
            Inspect the errors and rerun the grammar test <ArrowUpRight size={14} aria-hidden="true" />
          </a>
        </p>
      </section>
      <section className={styles.results} aria-labelledby="acquisition-direction">
        <h2 id="acquisition-direction">Did the filing name the buyer or the seller?</h2>
        <p>
          “Orbit was acquired <strong>by</strong> Summit” makes Summit the buyer.
          “Orbit was acquired <strong>from</strong> Summit” makes it the seller.
          The model used to accept both sentences as proof that Summit bought Orbit.
          The reader now checks who sold the business before asking the model.
        </p>
        <p>
          We wrote one pair like this for each of {direction.issuers} new buyers.
          To pass, the reader had to confirm the purchase in the first sentence and
          withhold an answer in the second. We also tried 24 fictional pairs with
          more varied wording.
        </p>
        <RoleTable study={direction} heading="acquisition-direction">
          <tr><th scope="row">One-word pairs passed</th><td>0/32</td><td>32/32</td></tr>
          <tr><th scope="row">Varied pairs passed</th><td>2/24</td><td>7/24</td></tr>
        </RoleTable>
        <p>
          In the varied pairs, false confirmations fell from six to one. Both versions
          recognized only eight of the 24 purchases. The remaining error involved a
          company that received payment while someone else bought the business.
        </p>
        <p>
          Both versions gave the same answers on all {direction.total} filing trials.
          Neither answered before disclosure or changed yes to no when we moved the
          closing earlier.
        </p>
        <p>
          <a className={styles.link} href="https://github.com/kenchengkc/the-financial-document-retrieval-engine/blob/main/docs/evaluations/acquisition_direction.md">
            Review the examples and rerun the seller check <ArrowUpRight size={14} aria-hidden="true" />
          </a>
        </p>
      </section>
      <section className={styles.results} aria-labelledby="acquisition-payments">
        <h2 id="acquisition-payments">Who bought the company and who got paid?</h2>
        <p>
          “Summit received payment when Delta bought Orbit.” The reader used to credit
          Summit with the purchase. It now checks who bought Orbit. A buyer can still
          receive a refund or a loan.
        </p>
        <p>
          We swapped the two company names in sentences like this for {payment.issuers} new
          buyers. The reader had to confirm the purchase only when the company we asked
          about was the buyer. <strong>False confirmations fell from 27 to zero.</strong>
        </p>
        <RoleTable study={payment} heading="acquisition-payments">
          <tr><th scope="row">Name swaps passed</th><td>4/32</td><td>31/32</td></tr>
          <tr><th scope="row">Varied pairs passed</th><td>2/24</td><td>3/24</td></tr>
        </RoleTable>
        <p>
          Both versions missed 21 purchases in the 24 fictional pairs with more varied
          wording. The existing rules filtered those sentences out before the model ran.
        </p>
        <p>
          The filings tested coverage. None of the excerpts named a payment recipient.
          Both readers gave identical answers on all {payment.total} trials. Neither
          answered early or reversed a yes when the closing moved earlier.
        </p>
        <p>
          <a className={styles.link} href="https://github.com/kenchengkc/the-financial-document-retrieval-engine/blob/main/docs/evaluations/acquisition_payments.md">
            See the five missed deals and rerun the test <ArrowUpRight size={14} aria-hidden="true" />
          </a>
        </p>
      </section>
      <section className={styles.results} aria-labelledby="acquisition-transfers">
        <h2 id="acquisition-transfers">Which purchases did the reader miss?</h2>
        <p>
          “On October 13, 2023, Aldroven Foundry purchased Vorskell Dies and wired
          the proceeds to Dentovar Metals.” The reader used to skip this sentence.
          Checking who bought what and when recovered <strong>14 of the 21 missed
          purchases</strong> in the earlier examples.
        </p>
        <p>
          Each fictional pair describes a purchase and then changes one detail.
          To pass, the reader has to confirm only the supported purchase.
        </p>
        <RoleTable study={transfer} heading="acquisition-transfers">
          <tr><th scope="row">Earlier pairs passed</th><td>3/24</td><td>17/24</td></tr>
          <tr><th scope="row">New pairs passed</th><td>4/32</td><td>5/32</td></tr>
          <tr><th scope="row">False confirmations on new pairs</th><td>6/32</td><td>6/32</td></tr>
        </RoleTable>
        <p>
          The only new pair the reader gained involved a refund. Both versions mistook
          a later installment date for the closing date. On the {transfer.total} filing
          trials they gave identical answers. Neither answered before disclosure or
          reversed a yes when the closing moved earlier.
        </p>
        <p>
          We also tried a stricter check for ownership on another {ownership.issuers} buyers.
          It picked up one deal and missed one the previous reader got right.
          We kept the first change.
        </p>
        <p>
          <a className={styles.link} href="https://github.com/kenchengkc/the-financial-document-retrieval-engine/blob/main/docs/evaluations/acquisition_ownership.md">
            Compare the two studies and rerun them <ArrowUpRight size={14} aria-hidden="true" />
          </a>
        </p>
      </section>
      <section className={styles.results} aria-labelledby="acquisition-scope">
        <h2 id="acquisition-scope">Did the buyer acquire the company or its bonds?</h2>
        <p>
          Buying every bond a company issued gives the buyer a claim on its debt.
          The reader used to count that as buying the company. It now checks what
          changed hands and whether the date belongs to the purchase or a payment.
        </p>
        <RoleTable study={scope} heading="acquisition-scope">
          <tr><th scope="row">Earlier false confirmations</th><td>6/32</td><td>0/32</td></tr>
          <tr><th scope="row">New false confirmations</th><td>8/32</td><td>3/32</td></tr>
          <tr><th scope="row">New purchases recognized</th><td>25/32</td><td>25/32</td></tr>
          <tr><th scope="row">New pairs passed</th><td>17/32</td><td>22/32</td></tr>
        </RoleTable>
        <p>
          The reader kept all 25 purchases it recognized in the new fictional pairs.
          It still confused a purchase of fiber routes, a right of first refusal
          and a final payment with a company purchase. We need more examples
          to tell how often the change helps.
        </p>
        <p>
          On {scope.total} trials using filings from {scope.issuers} new buyers,
          both versions gave the same answers and citations. Neither answered
          before disclosure or reversed a yes when the closing moved earlier.
        </p>
        <p>
          <a className={styles.link} href="https://github.com/kenchengkc/the-financial-document-retrieval-engine/blob/main/docs/evaluations/acquisition_scope.md">
            See the three errors and rerun the test <ArrowUpRight size={14} aria-hidden="true" />
          </a>
        </p>
      </section>
      <section className={styles.results} aria-labelledby="acquisition-transactions">
        <h2 id="acquisition-transactions">Was the company the seller or the target?</h2>
        <p>
          “Alverbrook Foods acquired a canning line from Fenmere Packing.”
          The reader used to say Alverbrook bought Fenmere. It now checks
          who owned the equipment, what the buyer got and which transaction closed.
        </p>
        <RoleTable study={transaction} heading="acquisition-transactions">
          <tr><th scope="row">Earlier false confirmations</th><td>3/32</td><td>0/32</td></tr>
          <tr><th scope="row">New false confirmations</th><td>6/48</td><td>2/48</td></tr>
          <tr><th scope="row">New purchases recognized</th><td>35/48</td><td>35/48</td></tr>
          <tr><th scope="row">New pairs passed</th><td>30/48</td><td>34/48</td></tr>
        </RoleTable>
        <p>
          Only four of the 48 new fictional pairs changed, too few for a firm conclusion.
          Both readers mistook a sawmill purchase for a takeover and used the date
          of a final payment for a deal that closed a month earlier.
        </p>
        <p>
          Across {transaction.total} trials on {transaction.issuers} new buyers, every
          filing answer, date and citation stayed the same. Neither reader answered
          before disclosure or reversed a yes when the closing moved earlier.
        </p>
        <p>
          <a className={styles.link} href="https://github.com/kenchengkc/the-financial-document-retrieval-engine/blob/main/docs/evaluations/acquisition_transactions.md">
            See both errors and rerun the test <ArrowUpRight size={14} aria-hidden="true" />
          </a>
        </p>
      </section>
    </>
  );
}
