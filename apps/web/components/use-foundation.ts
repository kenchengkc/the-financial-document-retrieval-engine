"use client";

import { useEffect, useState } from "react";

import { fetchCompanies, fetchCoverage } from "@/lib/api";
import type { Company, CoverageResponse } from "@/lib/types";

type FoundationData = {
  companies: Company[];
  coverage: CoverageResponse | null;
};

type FoundationSource = keyof FoundationData;
type SourceStatus = "loading" | "ready" | "error";
type SourceStatuses = Record<FoundationSource, SourceStatus>;

export type Foundation = {
  data: FoundationData;
  sourceStatuses: SourceStatuses;
};

const EMPTY_DATA: FoundationData = {
  companies: [],
  coverage: null,
};

const INITIAL_SOURCE_STATUSES: SourceStatuses = {
  companies: "loading",
  coverage: "loading",
};

const FOUNDATION_CACHE_KEY = "fdre.foundation.v3";
const FOUNDATION_CACHE_TTL_MS = 6 * 60 * 60 * 1000;

type FoundationCache = {
  savedAt: number;
  data: FoundationData;
};

function readFoundationCache(): FoundationCache | null {
  try {
    const raw = window.localStorage.getItem(FOUNDATION_CACHE_KEY);
    if (!raw) return null;
    const cached = JSON.parse(raw) as FoundationCache;
    const coverage = cached.data?.coverage;
    if (
      Number.isFinite(cached.savedAt) &&
      Date.now() - cached.savedAt <= FOUNDATION_CACHE_TTL_MS &&
      Array.isArray(cached.data?.companies) &&
      coverage &&
      Number.isInteger(coverage.searchable_filing_count) &&
      Number.isInteger(coverage.historical_filing_count) &&
      coverage.latest_filing_date !== undefined &&
      coverage.last_embedding_update_at !== undefined &&
      coverage.sp500_catalog_count >= coverage.sp500_indexed_count &&
      coverage.sp500_indexed_count >= coverage.indexed_count - 5
    ) {
      return cached;
    }
    window.localStorage.removeItem(FOUNDATION_CACHE_KEY);
    return null;
  } catch {
    return null;
  }
}

function writeFoundationCache(data: FoundationData) {
  try {
    window.localStorage.setItem(
      FOUNDATION_CACHE_KEY,
      JSON.stringify({ savedAt: Date.now(), data } satisfies FoundationCache),
    );
  } catch {
    // Storage can be disabled; live requests remain the source of truth.
  }
}

/** Shares one set of coverage and company data across the page. */
export function useFoundation(): Foundation {
  const [data, setData] = useState<FoundationData>(EMPTY_DATA);
  const [sourceStatuses, setSourceStatuses] =
    useState<SourceStatuses>(INITIAL_SOURCE_STATUSES);
  const [cacheLoaded, setCacheLoaded] = useState(false);

  useEffect(() => {
    let active = true;
    const retryWaits = new Map<number, () => void>();
    const cached = readFoundationCache();
    if (cached) {
      const restoreTimer = window.setTimeout(() => {
        retryWaits.delete(restoreTimer);
        if (!active) return;
        setData(cached.data);
        setCacheLoaded(true);
        setSourceStatuses({ companies: "ready", coverage: "ready" });
      }, 0);
      retryWaits.set(restoreTimer, () => undefined);
      return () => {
        active = false;
        window.clearTimeout(restoreTimer);
        retryWaits.clear();
      };
    }

    const waitForRetry = (delayMs: number) =>
      new Promise<void>((resolve) => {
        const timer = window.setTimeout(() => {
          retryWaits.delete(timer);
          resolve();
        }, delayMs);
        retryWaits.set(timer, resolve);
      });

    async function retryRequest<T>(request: () => Promise<T>): Promise<T> {
      let lastError: unknown = new Error("Foundation request failed.");
      for (let attempt = 0; attempt < 3; attempt += 1) {
        if (!active) throw new Error("Foundation request cancelled.");
        try {
          return await request();
        } catch (error) {
          lastError = error;
          if (attempt < 2) await waitForRetry(attempt === 0 ? 700 : 1_500);
        }
      }
      throw lastError;
    }

    async function loadSource<T>(
      source: FoundationSource,
      request: () => Promise<T>,
      apply: (current: FoundationData, value: T) => FoundationData,
    ) {
      try {
        const value = await retryRequest(request);
        if (!active) return;
        setData((current) => apply(current, value));
        setSourceStatuses((current) => ({ ...current, [source]: "ready" }));
      } catch {
        if (active) {
          setSourceStatuses((current) => ({ ...current, [source]: "error" }));
        }
      }
    }

    void loadSource(
      "coverage",
      fetchCoverage,
      (current, coverage) => ({ ...current, coverage }),
    );
    void loadSource(
      "companies",
      fetchCompanies,
      (current, response) => ({ ...current, companies: response.companies }),
    );

    return () => {
      active = false;
      for (const [timer, resolve] of retryWaits) {
        window.clearTimeout(timer);
        resolve();
      }
      retryWaits.clear();
    };
  }, []);

  const foundationReady = Object.values(sourceStatuses).every((status) => status === "ready");
  useEffect(() => {
    if (foundationReady && !cacheLoaded) writeFoundationCache(data);
  }, [data, foundationReady, cacheLoaded]);

  return { data, sourceStatuses };
}
