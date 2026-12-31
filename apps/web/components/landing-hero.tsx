"use client";

import { FormEvent, KeyboardEvent, useEffect, useRef, useState } from "react";

import evidence from "@/app/home-evidence.json";
import { SiteHeader } from "@/components/site-header";
import { utcDate, utcTime } from "@/lib/utc";

import styles from "./landing-hero.module.css";
import { SunriseBand } from "./sunrise-band";

const recorded = evidence.recorded_answer;
const { filing } = recorded;
const [quoteStart, quoteEnd] = recorded.quote.split(recorded.quote_amount);

type AsOf = keyof typeof recorded.as_of;
const AS_OF_CHOICES: AsOf[] = ["before", "after"];

const dayAndMonth = (iso: string) => utcDate(iso, "long").replace(/, \d{4}$/, "");

export function LandingHero({
  asking,
  onAsk,
  onResearch,
  onSearchByDate,
}: {
  asking: boolean;
  onAsk: (question: string) => void;
  onResearch: () => void;
  onSearchByDate: () => void;
}) {
  const [question, setQuestion] = useState(recorded.question);
  const [asOf, setAsOf] = useState<AsOf>("after");
  const [connector, setConnector] = useState<{ path: string; x: number; y: number } | null>(null);
  const grid = useRef<HTMLDivElement>(null);
  const quote = useRef<HTMLSpanElement>(null);
  const sentence = useRef<HTMLElement>(null);
  const isPublic = asOf === "after";

  useEffect(() => {
    if (!isPublic || !grid.current) return;
    const draw = () => {
      if (!grid.current || !quote.current || !sentence.current) return;
      const origin = grid.current.getBoundingClientRect();
      const lines = [...quote.current.getClientRects()];
      const firstLine = lines.filter((line) => line.top < lines[0].top + 8);
      const from = { right: Math.max(...firstLine.map((line) => line.right)), line: lines[0] };
      const target = sentence.current.getClientRects()[0];
      const x = target.left - origin.left - 8;
      const y = target.top + target.height / 2 - origin.top;
      const startY = from.line.top + from.line.height / 2 - origin.top;
      const sideBySide = target.left > from.right;
      const path = sideBySide
        ? `M${from.right - origin.left + 10},${startY}H${x - 34}V${y}H${x}`
        : `M${from.line.left - origin.left - 4},${startY}H-9V${y}H${x}`;
      setConnector({ path, x, y });
    };
    const observer = new ResizeObserver(draw);
    observer.observe(grid.current);
    void document.fonts.ready.then(draw);
    return () => observer.disconnect();
  }, [isPublic]);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (question.trim() && !asking) onAsk(question);
  }

  function submitOnEnter(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    event.currentTarget.form?.requestSubmit();
  }

  return (
    <section className={styles.hero} id="top">
      <SiteHeader tone="dark" active="home" onResearch={onResearch} />

      <div className={styles.grid} ref={grid}>
        <div>
          <h1>
            Research SEC filings without <em>look-ahead bias</em>
          </h1>
          <p className={styles.lede}>
            Look-ahead bias means using information before it was public.
          </p>

          <form className={styles.ask} onSubmit={submit}>
            <textarea
              aria-label="Your question"
              rows={2}
              maxLength={4096}
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              onKeyDown={submitOnEnter}
            />
            <button type="submit" disabled={asking || !question.trim()}>
              {asking ? "Asking" : "Ask"}
            </button>
          </form>

          <div className={styles.answer} aria-live="polite">
            <div data-hidden={!isPublic || undefined}>
              <p className={styles.note}>
                Recorded example, saved {utcDate(recorded.saved_on, "long")}.
              </p>
              <blockquote className={styles.quote} cite={filing.url}>
                <span ref={quote}>
                  “{quoteStart}
                  <mark>{recorded.quote_amount}</mark>
                  {quoteEnd}”
                </span>
              </blockquote>
              <p className={styles.note}>
                <a href={filing.url} target="_blank" rel="noreferrer">
                  Meta’s {filing.form_type}, {filing.note}
                </a>
                . The {recorded.quote_amount} includes several types of commitments. This passage
                doesn’t give a separate total for data centers.
              </p>
            </div>
            <div data-hidden={isPublic || undefined}>
              <p className={styles.note}>The same filing, one day earlier.</p>
              <p className={styles.quote}>
                Meta had not filed this <span className={styles.form}>{filing.form_type}</span> yet,
                so a search as of this date leaves it out.
              </p>
              <p className={styles.note}>
                The date filter returns only filings the SEC had already accepted.
              </p>
            </div>
          </div>

          <div className={styles.asOf}>
            <span id="as-of-label">Example date</span>
            <div
              className={styles.dates}
              role="group"
              aria-labelledby="as-of-label"
              aria-describedby="example-date-help"
            >
              {AS_OF_CHOICES.map((choice) => (
                <button
                  key={choice}
                  type="button"
                  aria-pressed={asOf === choice}
                  onClick={() => setAsOf(choice)}
                >
                  {utcDate(recorded.as_of[choice])}
                </button>
              ))}
            </div>
          </div>
          <p className={styles.note}>
            <span id="example-date-help">
              This date changes the saved example only. Ask runs a live search without this cutoff.
            </span>{" "}
            Each date starts at 00:00 UTC. The SEC accepted this filing at{" "}
            {utcTime(filing.accepted_at)} UTC on {dayAndMonth(filing.accepted_at)} and dated it{" "}
            {dayAndMonth(filing.filing_date)}.{" "}
            <a
              href="#search"
              onClick={(event) => {
                event.preventDefault();
                onSearchByDate();
              }}
            >
              Search with your own date
            </a>
          </p>
        </div>

        <figure className={styles.sheet} aria-label={`Drawing of Meta’s ${filing.form_type}`}>
          <div className={styles.page} data-hidden={!isPublic || undefined}>
            <figcaption>
              <strong>{filing.company}</strong>
              <span>
                {filing.form_type}, filed {utcDate(filing.filing_date, "long")}
              </span>
            </figcaption>
            <TextLines count={3} />
            <p>
              <mark ref={sentence}>{recorded.quote}</mark> {recorded.following_text}
            </p>
            <TextLines count={4} />
            <TextLines count={2} />
          </div>
          {!isPublic && (
            <div className={styles.notFiled}>
              <strong>Not filed yet</strong>
              <p>The SEC accepted it later that day.</p>
            </div>
          )}
        </figure>

        {isPublic && connector && (
          <svg className={styles.connector} aria-hidden="true">
            <path d={connector.path} />
            <circle cx={connector.x} cy={connector.y} r="4" />
          </svg>
        )}
      </div>

      <SunriseBand risen={isPublic} />
    </section>
  );
}

function TextLines({ count }: { count: number }) {
  return (
    <div className={styles.lines} aria-hidden="true">
      {Array.from({ length: count }, (_, index) => (
        <i key={index} />
      ))}
    </div>
  );
}
