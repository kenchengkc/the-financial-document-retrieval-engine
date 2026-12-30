import styles from "./sunrise-band.module.css";

const SWELL_PATH =
  "M0,58 C200,42 400,70 600,56 C800,42 1000,68 1200,54 L1200,120 L0,120 Z";

/** Repeats the filing's status, which the hero already states in text. */
export function SunriseBand({ risen }: { risen: boolean }) {
  return (
    <div className={styles.band} data-sun={risen ? "up" : "down"} aria-hidden="true">
      <div className={styles.sky}>
        <div className={styles.daylight} />
        <div className={styles.sun} />
      </div>
      <div className={styles.sea}>
        <div className={styles.reflection} />
        <svg className={styles.swell} viewBox="0 0 1200 120" preserveAspectRatio="none">
          <path d={SWELL_PATH} />
        </svg>
      </div>
    </div>
  );
}
