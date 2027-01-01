/* Multi-part stage switcher helpers for standalone .CATPart batches.
   Plain ES module, zero dependencies — testable directly in Node. */

import { normalizePath } from "./catalog.js";

/**
 * Extracts the normalized parent directory of a relative path, or "" if at root.
 *
 * @param {string} path
 * @returns {string}
 */
export function extractParentDir(path) {
  const norm = normalizePath(path);
  const slashIdx = norm.lastIndexOf("/");
  return slashIdx > 0 ? norm.slice(0, slashIdx) : "";
}

/**
 * Formats dropdown option labels for a list of CatalogEntry-like objects.
 *
 * Entries with unique filenames display their base filename (`entry.name`).
 * Entries whose filenames collide (case-insensitively) are disambiguated by
 * appending their normalized relative folder path from `entry.path`, e.g.
 * `bracket.CATPart (sub/dir)`. If two colliding entries also share the same
 * folder path, a 1-based `#N` suffix is appended so every label is distinct.
 *
 * @param {Array<{ name?: string, path?: string }>} entries
 * @returns {string[]}
 */
export function formatPartOptionLabels(entries) {
  if (!Array.isArray(entries) || entries.length === 0) return [];

  const nameCounts = new Map();
  const normalized = entries.map((entry, idx) => {
    const rawPath = normalizePath((entry && entry.path) || "");
    const name = (entry && entry.name) || rawPath || `part-${idx + 1}.CATPart`;
    const key = name.toLowerCase();
    nameCounts.set(key, (nameCounts.get(key) || 0) + 1);
    return { name, key, dir: extractParentDir(rawPath) };
  });

  const baseLabels = normalized.map(({ name, key, dir }) => {
    if ((nameCounts.get(key) || 0) <= 1) {
      return name;
    }
    return dir ? `${name} (${dir})` : name;
  });

  const labelCounts = new Map();
  for (const label of baseLabels) {
    const key = label.toLowerCase();
    labelCounts.set(key, (labelCounts.get(key) || 0) + 1);
  }

  const seen = new Map();
  return baseLabels.map((label) => {
    const key = label.toLowerCase();
    if ((labelCounts.get(key) || 0) <= 1) {
      return label;
    }
    const next = (seen.get(key) || 0) + 1;
    seen.set(key, next);
    return `${label} (#${next})`;
  });
}

/**
 * Clamps a requested part index into `[0, total - 1]`.
 *
 * @param {number} index
 * @param {number} total
 * @returns {number}
 */
export function clampPartIndex(index, total) {
  if (!Number.isFinite(total) || total <= 0) return 0;
  const n = Math.trunc(Number(index) || 0);
  if (n < 0) return 0;
  if (n >= total) return total - 1;
  return n;
}

/**
 * Formats the switcher index readout (`1 / N`).
 *
 * @param {number} index - 0-based active index
 * @param {number} total - total number of parts
 * @returns {string}
 */
export function formatPartCounter(index, total) {
  const safeTotal = Math.max(0, Math.trunc(Number(total) || 0));
  if (safeTotal === 0) return "0 / 0";
  return `${clampPartIndex(index, safeTotal) + 1} / ${safeTotal}`;
}

/**
 * Creates a multi-part batch state object when 2 or more standalone parts are
 * present; returns null for empty or single-part inputs.
 *
 * @param {any} catalog
 * @param {Array<{ name?: string, path?: string, getBytes?: Function }>} entries
 * @param {number} [initialIndex=0]
 * @returns {{ catalog: any, entries: any[], labels: string[], index: number } | null}
 */
export function createPartBatchState(catalog, entries, initialIndex = 0) {
  if (!Array.isArray(entries) || entries.length < 2) {
    return null;
  }
  const list = entries.slice();
  return {
    catalog: catalog || null,
    entries: list,
    labels: formatPartOptionLabels(list),
    index: clampPartIndex(initialIndex, list.length),
  };
}
