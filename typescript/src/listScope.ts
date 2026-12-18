/**
 * The active word-list set for the call in flight (see `lists.ts`).
 *
 * Kept apart, with no value imports, so the gazetteer and the candidate generator
 * can read it without a cycle through the module that builds list sets. Every
 * public entry point is synchronous, so a plain slot set and restored in
 * try/finally is the whole of the scope; nothing outlives the call.
 */

import type { ListSet } from "./lists.js";

let current: ListSet | null = null;

/** The list set in force for this call, or `null` for the bundled lists. */
export function active(): ListSet | null {
  return current;
}

/** Run `fn` against `listSet` (`null`: the bundled lists), then put back what was there. */
export function use<T>(listSet: ListSet | null, fn: () => T): T {
  const previous = current;
  current = listSet;
  try {
    return fn();
  } finally {
    current = previous;
  }
}
