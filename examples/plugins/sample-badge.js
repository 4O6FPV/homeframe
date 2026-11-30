/**
 * Sample third-party widget — FR-W-16.
 *
 * "A sample third-party widget dropped into the plugins dir appears in the
 *  palette and works."
 *
 * Drop this file into the plugins directory (`<data>/plugins/` by default, or
 * wherever HOMEFRAME_PLUGINS_DIR points) and it appears in the builder palette and
 * renders on panels. Nothing in Homeframe's own source changes.
 *
 * The widget contract (frontend/src/widgets/contract.js): a plain object with `render(ctx) → HTMLElement`.
 * Deliberately no framework, no build step, and no import from Homeframe internals
 * — a plugin that needed those would not really be a plugin.
 */

export default {
  type: 'sample-badge',
  displayName: 'Sample badge',
  category: 'entity',
  defaultSize: { w: 3, h: 2 },
  minSize: { w: 2, h: 1 },
  supportedDomains: [],

  configSchema: [
    { key: 'entity_id', type: 'entity', label: 'Entity', required: true },
    { key: 'label', type: 'text', label: 'Label', default: 'Badge' },
    { key: 'accent', type: 'color', label: 'Accent colour', default: '#7c5cff' },
  ],

  render(ctx) {
    const root = document.createElement('div');
    root.className = 'hd-tile sample-badge';
    root.style.display = 'flex';
    root.style.flexDirection = 'column';
    root.style.justifyContent = 'center';
    root.style.gap = '4px';

    const label = document.createElement('div');
    label.className = 'hd-tile__name';

    const value = document.createElement('div');
    value.className = 'hd-tile__value';
    value.style.fontSize = '1.6em';
    value.style.fontWeight = '650';

    root.append(label, value);
    root._parts = { label, value };
    this.update(root, ctx);
    return root;
  },

  update(root, ctx) {
    const parts = root._parts;
    if (!parts) return;

    parts.label.textContent = ctx.config?.label ?? 'Badge';
    // textContent, never innerHTML: HA-sourced strings are untrusted here just
    // as they are in core (FR-SEC-6), and a plugin is not exempt.
    parts.value.textContent = ctx.state?.state ?? '—';
    root.style.borderColor = ctx.config?.accent ?? '#7c5cff';
    root.style.setProperty('--accent', ctx.config?.accent ?? '#7c5cff');
  },
};
