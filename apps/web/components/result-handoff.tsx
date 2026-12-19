import type { ReactNode } from "react";
import styles from "./result-handoff.module.css";

type Shape = "ask" | "retrieve" | "screen";

function PassageShape() {
  return <div className={styles.paper} aria-hidden="true">
    <i className={styles.label} /><i /><i /><i className={styles.short} />
  </div>;
}

export function ResultHandoff({
  shape, loading, ready, status, progress, children,
}: {
  shape: Shape;
  loading: boolean;
  ready: boolean;
  status: string;
  progress?: ReactNode;
  children: ReactNode;
}) {
  return (
    <>
      <span className="sr-only" role="status">{status}</span>
      {loading || ready ? (
        <div className={styles.shell} data-handoff={loading ? "pending" : "ready"} aria-busy={loading}>
          <div className={styles.content}>{!loading && children}</div>
          <div className={styles.placeholder} aria-hidden={!loading} inert={!loading}>
            <div className={styles.shapes}>
              {shape === "ask" ? (
                <div className="result-grid has-result">
                  <div className={styles.rows}><PassageShape /><PassageShape /></div>
                  <div className={styles.progress}>{progress}</div>
                </div>
              ) : (
                <>
                  <div className={styles.summary}>{progress ?? "Searching filings"}</div>
                  <div className={shape === "screen" ? "issuer-grid" : styles.rows}>
                    <PassageShape /><PassageShape /><PassageShape />
                  </div>
                </>
              )}
            </div>
          </div>
        </div>
      ) : children}
    </>
  );
}
