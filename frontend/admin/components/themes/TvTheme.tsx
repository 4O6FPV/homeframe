/**
 * A TV's theme, in its editor (Screens → a TV → Look): which theme it wears
 * (its own pick, else its room's, else the house's: the same picker a wall
 * screen has, keyed "tv:<id>"), whose accent it wears, and how the theme
 * arranges its Frame layout.
 *
 * The accent rule, said in the editor rather than left to be discovered: the
 * theme's accent wins unless this TV has one of its own. "#FFFFFF" (the
 * default) is "none"; any other colour is the TV's explicit choice (tv-app
 * Looks.kt `ownAccent`).
 */

import { useState } from 'react';

import type { ThemeSummary } from '../../api';
import { Field, Input, Note, Status } from '../ui/ad';
import { ThemePick } from './ThemePick';
import { themeName, tvTarget, useThemes, wornBy } from './useThemes';

/** The accent value that means "the theme's" (the TV config's default). */
export const THEME_ACCENT = '#FFFFFF';

export const hasOwnAccent = (accent: string | undefined): boolean =>
  !!accent && accent.toUpperCase() !== THEME_ACCENT && accent.toLowerCase() !== 'white';

/** Its own accent starts from the theme's, as a colour input can hold it (#rrggbb). */
function startingAccent(themeAccent: string | undefined): string {
  const hex = themeAccent?.match(/^#[0-9a-f]{6}/i)?.[0];
  return hex && hasOwnAccent(hex) ? hex : '#5B8CFF';
}

const ARRANGEMENT: Record<string, string> = {
  grid: 'the regular arrangement',
  hero: 'the clock as the headline, with more room around it',
  dense: 'more on screen, closer together',
  shelf: 'the app row as a shelf of larger tiles',
  roomy: 'fewer, larger things with more room',
};

export function TvTheme({ tv, accent, layout, onAccent }: {
  tv: { id: string; name: string; room: string };
  accent: string;
  layout: string;
  onAccent: (accent: string) => void;
}) {
  const { library, setLibrary } = useThemes();
  const [error, setError] = useState<string | null>(null);
  // The accent and the layout note do not wait for the library: without it the words say "the theme".
  const target = tvTarget(tv.id);
  const worn = library ? wornBy(library.assignments, target, tv.room || null) : null;
  const theme: ThemeSummary | undefined = worn ? library?.themes.find((entry) => entry.id === worn.theme) : undefined;
  const name = theme ? themeName(library?.themes, theme.id) : 'the theme';
  const Name = name.charAt(0).toUpperCase() + name.slice(1);
  const own = hasOwnAccent(accent);
  // A theme that leaves the TVs their own look (tv_look "app", e.g. "Your current look"):
  // the TV keeps the app's white accent and its own arrangement.
  const appLook = theme?.tv?.look === 'app';
  const themeAccent = appLook ? '#ffffff' : theme?.swatch.day.accent;
  const arrangement = appLook ? 'grid' : theme?.tv?.layout ?? 'grid';

  return (
    <div className="hda-tvtheme">
      {library ? (
      <div className="hda-frow">
        <label className="hda-frow__label" htmlFor="tv-theme">Theme</label>
        <div className="hda-frow__control">
          <ThemePick
            id="tv-theme"
            scope="screen"
            target={target}
            name={tv.name}
            roomId={tv.room || null}
            themes={library.themes}
            assignments={library.assignments}
            onChanged={(next) => { setLibrary({ ...library, assignments: next }); setError(null); }}
            onError={setError}
          />
          {error ? <Status status={{ tone: 'error', message: error }} /> : null}
        </div>
      </div>
      ) : null}
      <Field as="div" label="Accent" hint={own ? `This TV’s own colour, used instead of ${name}’s accent. (Pure white means “the theme’s”.)` : appLook ? `${Name} keeps the TV’s own look: white, with the app’s own typeface. Choose a colour of its own to use that instead.` : `${Name}’s accent. Choose a colour of its own to use that instead.`}>
        <div className="hda-tvtheme__accent" role="radiogroup" aria-label="Accent">
          <label className="hda-check">
            <input type="radio" name={`tv-accent-${tv.id}`} checked={!own} onChange={() => onAccent(THEME_ACCENT)} />
            <span className="hda-tvtheme__dot" style={{ background: themeAccent }} aria-hidden="true" />
            The theme’s
          </label>
          <label className="hda-check">
            <input
              type="radio"
              name={`tv-accent-${tv.id}`}
              checked={own}
              onChange={() => onAccent(startingAccent(themeAccent))}
            />
            Its own
          </label>
          {own ? (
            <Input type="color" className="hda-input--color" aria-label="This TV’s accent" value={accent} onChange={(event) => onAccent(event.target.value)} />
          ) : null}
        </div>
      </Field>
      <Note>
        {layout === 'frame'
          ? theme ? `Frame follows ${name}: ${ARRANGEMENT[arrangement] ?? ARRANGEMENT.grid}.` : 'Frame follows the theme’s arrangement.'
          : `${layout === 'panel' ? 'Panel' : 'Minimal'} is this TV’s own layout and keeps its arrangement. Choose Frame to follow ${name}’s.`}
      </Note>
    </div>
  );
}
