/**
 * Widget registry — FR-W-3, FR-W-16.
 *
 * `resolve()` is where the parity guarantee lives. The generic fallback is
 * "the architectural promise that we never *lose* the ability
 * to see or control an entity". So resolution never returns nothing: an
 * unknown widget type, or an entity from a domain HA added last week, falls
 * through to the generic entity widget rather than rendering a blank tile.
 *
 * Registration is open (FR-W-16): a plugin calls `registerWidget` and appears
 * in the palette without any core file changing.
 */

import { defineWidget } from './contract.js';

const widgets = new Map();

/** Registered last and used whenever nothing more specific matches. */
let fallbackType = null;

export function registerWidget(spec, { isFallback = false } = {}) {
  const widget = defineWidget(spec);
  if (widgets.has(widget.type)) {
    throw new Error(`Widget type "${widget.type}" is already registered`);
  }
  widgets.set(widget.type, widget);
  if (isFallback) fallbackType = widget.type;
  return widget;
}

/* These two have no caller in `src/`; both are the admin's, via admin/widgets.ts
   — `findWidget` and the category picker in the builder's palette. Keep them
   exported. A grep across the runtime alone says they are dead, and deleting
   them on that basis takes the builder down. */
export function getWidget(type) {
  return widgets.get(type) ?? null;
}

export function listWidgets() {
  return [...widgets.values()];
}

export function listByCategory(category) {
  return listWidgets().filter((widget) => widget.category === category);
}

export function getFallbackWidget() {
  return fallbackType ? widgets.get(fallbackType) : null;
}

/**
 * Resolve the widget to render for a placed instance.
 *
 * @param {string} type widget type from the dashboard JSON
 * @returns {{widget: object, substituted: boolean}}
 *   `substituted` is true when the requested type was missing and the fallback
 *   is standing in — the runtime surfaces that so a missing plugin is visible
 *   rather than silently papered over.
 */
export function resolve(type) {
  const exact = widgets.get(type);
  if (exact) return { widget: exact, substituted: false };

  const fallback = getFallbackWidget();
  if (!fallback) {
    throw new Error(`No widget registered for type "${type}" and no fallback available`);
  }
  return { widget: fallback, substituted: true };
}

/**
 * Widgets that can render a given entity, best-first.
 * Drives the builder's "what can I put here?" and the area auto-generator
 * (FR-B-8), which needs a sensible default widget per entity.
 */
export function candidatesForDomain(domain) {
  const specific = listWidgets().filter(
    (widget) => widget.category === 'entity' && widget.supportedDomains.includes(domain),
  );
  const fallback = getFallbackWidget();
  // The fallback is always last but always present: no domain is unrenderable.
  return fallback && !specific.includes(fallback) ? [...specific, fallback] : specific;
}

/** Test seam: registration is module-global, so tests need a way to reset. */
export function _resetRegistry() {
  widgets.clear();
  fallbackType = null;
}
