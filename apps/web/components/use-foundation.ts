"use client";

import { useEffect, useState } from "react";

import { fetchCompanies, fetchCoverage, fetchOperationsQuality } from "@/lib/api";
import type { Company, CoverageResponse, OperationsQuality } from "@/lib/types";

type FoundationData = {
  companies: Company[];
  coverage: CoverageResponse | null;
  operations: OperationsQuality | null;
};

type FoundationSource = keyof FoundationData;
type SourceStatus = "loading" | "ready" | "error";
type SourceStatuses = Record<FoundationSource, SourceStatus>;

export type Foundation = {
  data: FoundationData;
  sourceStatuses: SourceStatuses;
  cacheLoaded: boolean;
};

const EMPTY_DATA: FoundationData = {
  companies: [],
  coverage: null,
  operations: null,
};

const INITIAL_SOURCE_STATUSES: SourceStatuses = {
  companies: "loading",
  coverage: "loading",
  operations: "loading",
};

const FOUNDATION_CACHE_KEY = "fdre.foundation.v2";
const LEGACY_FOUNDATION_CACHE_KEY = "fdre.foundation.v1";
const FOUNDATION_CACHE_TTL_MS = 6 * 60 * 60 * 1000;

type FoundationCache = {
  savedAt: number;
  data: FoundationData;
};

function parseFoundationCache(raw: string): FoundationCache | null {
  const cached = JSON.parse(raw) as FoundationCache;
  if (
    !Number.isFinite(cached.savedAt) ||
    Date.now() - cached.savedAt > FOUNDATION_CACHE_TTL_MS ||
    !cached.data ||
    !Array.isArray(cached.data.companies)
  ) {
    return null;
  }
  return cached;
}

function foundationCacheIsCurrent(cached: FoundationCache) {
  const coverage = cached.data.coverage;
  if (!coverage) return false;
  return (
    coverage.sp500_catalog_count >= coverage.sp500_indexed_count &&
    coverage.sp500_indexed_count >= coverage.indexed_count - 5
  );
}

function readFoundationCache(): FoundationCache | null {
  try {
    const currentRaw = window.localStorage.getItem(FOUNDATION_CACHE_KEY);
    if (currentRaw) {
      const current = parseFoundationCache(currentRaw);
      if (current && foundationCacheIsCurrent(current)) return current;
      window.localStorage.removeItem(FOUNDATION_CACHE_KEY);
    }

    const legacyRaw = window.localStorage.getItem(LEGACY_FOUNDATION_CACHE_KEY);
    if (!legacyRaw) return null;
    const legacy = parseFoundationCache(legacyRaw);
    if (!legacy || !foundationCacheIsCurrent(legacy)) {
      window.localStorage.removeItem(LEGACY_FOUNDATION_CACHE_KEY);
      return null;
    }
    window.localStorage.setItem(FOUNDATION_CACHE_KEY, legacyRaw);
    window.localStorage.removeItem(LEGACY_FOUNDATION_CACHE_KEY);
    return legacy;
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

/** Loads the coverage, company and data-quality responses once for every part of the page. */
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
        setSourceStatuses({ companies: "ready", coverage: "ready", operations: "ready" });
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

    const coverageRequest = loadSource(
      "coverage",
      async () => {
        const coverage = await fetchCoverage();
        if (!coverage) throw new Error("Coverage is unavailable.");
        return coverage;
      },
      (current, coverage) => ({ ...current, coverage }),
    );
    void loadSource(
      "companies",
      fetchCompanies,
      (current, response) => ({ ...current, companies: response.companies }),
    );
    void coverageRequest.then(() => {
      if (!active) return;
      void loadSource(
        "operations",
        fetchOperationsQuality,
        (current, operations) => ({ ...current, operations }),
      );
    });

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
    if (foundationReady) writeFoundationCache(data);
  }, [data, foundationReady]);

  return { data, sourceStatuses, cacheLoaded };
}
