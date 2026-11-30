/**
 * Template widget — FR-HA-7, FR-SEC-6.
 *
 * "renders a server-side HA Jinja template via `render_template` (sanitized
 *  before display)"
 *
 * The template is rendered *by Home Assistant*, which is what gives it access
 * to all state and makes it more capable than the client-side arrow functions
 * §5.3 offers. HA re-renders whenever a referenced entity changes, so this
 * widget subscribes once and repaints on push — no polling.
 *
 * On safety, precisely: the rendered result is inserted as **text**, never as
 * HTML. §8 calls the template widget an injection surface, and the defence is
 * that there is no code path here that parses the result as markup. A
 * `<script>` in the output is displayed as the characters `<script>`. The
 * optional markdown mode goes through the same DOM-building renderer the
 * markdown widget uses, which also never produces an HTML string.
 */

import { NAME, el, setText } from '../core/dom.js';
import { ICONS } from '../core/icons.js';
import { renderMarkdown } from '../core/markdown.js';
import { createTile, updateTile } from './base.js';

export default {
  type: 'template',
  displayName: 'Template',
  category: 'system',
  defaultSize: { w: 4, h: 2 },
  minSize: { w: 2, h: 1 },

  configSchema: [
    {
      key: 'template',
      type: 'text',
      label: 'Jinja template (rendered by Home Assistant)',
      multiline: true,
      default: "{{ states('sensor.example') }}",
      required: true,
    },
    { key: 'name', type: 'text', label: 'Title' },
    { key: 'markdown', type: 'boolean', label: 'Render result as markdown', default: false },
    { key: 'prominent', type: 'boolean', label: 'Large text', default: false },
  ],

  render(ctx) {
    const output = el('div', { class: 'hd-template__output', attrs: { ...NAME } });
    const { root, refs } = createTile(ctx, {
      extraClass: 'hd-tile--template',
      body: el('div', { class: 'hd-template', children: [output] }),
      // A template renders a string, not an entity, so nothing can be resolved
      // from state — without this the tile is captioned with a question mark.
      icon: ICONS.codeBraces,
    });

    const state = { key: null, template: null, destroyed: false, unlisten: null };
    const live = () => root._ctx ?? ctx;

    const paint = (result, error) => {
      if (state.destroyed) return;
      if (error) {
        output.replaceChildren();
        setText(output, error);
        root.classList.add('is-error');
        return;
      }
      root.classList.remove('is-error');

      const text = result ?? '';
      if (live().config?.markdown) {
        // Produces DOM nodes, never an HTML string (FR-SEC-6).
        output.replaceChildren(...renderMarkdown(text));
      } else {
        // textContent: a `<script>` in the result is displayed, not parsed.
        output.replaceChildren();
        setText(output, text);
      }
    };

    const subscribe = () => {
      const template = live().config?.template;
      if (!template || template === state.template) return;

      if (state.template) live().templates?.unsubscribe(live().widgetId);
      state.template = template;
      setText(output, 'Rendering…');
      live().templates?.subscribe(live().widgetId, template);
    };

    // The runtime routes results back by widget id.
    state.unlisten = ctx.templates?.onResult?.(ctx.widgetId, ({ result, error }) =>
      paint(result, error),
    );

    subscribe();

    root._destroy = () => {
      state.destroyed = true;
      state.unlisten?.();
      live().templates?.unsubscribe(live().widgetId);
    };
    root._refs = { ...refs, output, state, subscribe, paint };
    this.update(root, ctx);
    return root;
  },

  update(root, ctx) {
    const refs = root._refs;
    if (!refs) return;
    updateTile(root, refs, ctx);

    setText(refs.nameNode, ctx.config?.name || 'Template');
    setText(refs.valueNode, '');
    // A template has no backing entity, so entity availability does not apply.
    root.classList.remove('is-unavailable', 'is-missing');
    (refs.activator ?? root).setAttribute('aria-disabled', 'false');
    root.classList.toggle('is-prominent', ctx.config?.prominent === true);

    // A config edit in the builder changes the template; resubscribe.
    refs.subscribe();
  },
};
