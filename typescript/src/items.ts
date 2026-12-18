/** One reading of "a list of strings" for every option that takes one; mirrors `python/src/vicary/_items.py`. */

const kind = (value: unknown): string =>
  value === null ? "null" : Array.isArray(value) ? "array" : typeof value;

const isIterable = (value: unknown): value is Iterable<unknown> =>
  value !== null && typeof value === "object" && typeof (value as Iterable<unknown>)[Symbol.iterator] === "function";

/**
 * `value`'s items, for any option that expects a list of strings. Any iterable but a string
 * is accepted (array, Set, generator). A `Map` or a plain object is a mistake worth a
 * warning but not a refusal: its values are used, and they must all be strings. A string or
 * a non-iterable throws `TypeError`. With `onlyStrings` the items must be strings too; a
 * caller that checks each item against a pattern passes `false` and keeps its own message.
 * Messages name types, never the payload, which may be a student's essay.
 */
export function stringItems(where: string, value: unknown, onlyStrings = true): unknown[] {
  if (typeof value === "string") {
    throw new TypeError(`${where} must be a list of strings, not one string`);
  }
  const mapping = value instanceof Map || (
    value !== null && typeof value === "object" && !isIterable(value)
  );
  if (mapping) {
    console.warn(`${where} is a mapping, not a list; using its values`);
    const items = value instanceof Map ? [...value.values()] : Object.values(value as object);
    if (!items.every((item) => typeof item === "string")) {
      throw new TypeError(`${where} is a mapping whose values must all be strings`);
    }
    return items;
  }
  if (!isIterable(value)) {
    throw new TypeError(`${where} must be a list of strings, not ${kind(value)}`);
  }
  const items = [...value];
  if (onlyStrings) {
    const kinds = [...new Set(items.filter((item) => typeof item !== "string").map(kind))].sort();
    if (kinds.length > 0) throw new TypeError(`${where} must hold only strings, got ${kinds.join(", ")}`);
  }
  return items;
}
