/**
 * A small 16:9 picture of a TV's home screen as its draft settings would draw
 * it. A picture of the TV app, not admin chrome: it wears the TV's colours and
 * type (tv-preview.css), the way the board editor shows the wall's own runtime.
 */

import { tvHub, type TvConfig } from '../tvhub';

/** The TV app's themes: id, label, swatch, and the scrim drawn over a photo. */
export const THEMES: [string, string, string, string][] = [
  ['night', 'Night', '#0b0d12', 'rgba(0,0,0,.55)'],
  ['frost', 'Frost', '#e9eef5', 'rgba(255,255,255,.22)'],
  ['warm', 'Warm', '#1d140c', 'rgba(40,20,0,.55)'],
  ['mono', 'Mono', '#000000', 'rgba(0,0,0,.8)'],
];

/** A small 16:9 picture of the home screen as the draft would draw it. */
export function TvPreview({ cfg, wallpaper, labels }: { cfg: TvConfig; wallpaper?: string; labels: Map<string, string> }) {
  const theme = THEMES.find((entry) => entry[0] === cfg.theme) ?? THEMES[0]!;
  const now = new Date();
  const time = now.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' }).replace(/ [AP]M$/, '');
  const date = now.toLocaleDateString('en-US', { weekday: 'long', month: 'long', day: 'numeric' });
  // Sample events, minus the ones this TV hides.
  const hide = (cfg.calendar_hide ?? []).map((word) => word.toLowerCase());
  const events = ['8:00 Alex working', '8:00 PM Trash out', '6:30 PM Dinner with Sam']
    .filter((event) => !hide.some((word) => event.toLowerCase().includes(word)))
    .slice(0, 2);
  const style = {
    backgroundImage: wallpaper ? `url(${tvHub.imageUrl(wallpaper)})` : undefined,
    '--scrim': theme[3],
    '--acc': cfg.accent,
  } as React.CSSProperties;
  return (
    <div className={`hda-tvs-preview hda-tvs-preview--${cfg.theme}`} style={style} aria-label="Home screen preview" role="img">
      <div className="hda-tvs-preview__scrim" />
      {cfg.layout !== 'minimal' && <div className="hda-tvs-preview__time">{time}<small>{date}</small></div>}
      {cfg.layout === 'minimal' && <div className="hda-tvs-preview__big">{time}<small>54° Cloudy</small></div>}
      {cfg.layout !== 'minimal' && <div className="hda-tvs-preview__weather">☁ 54°<small>H 58 · L 48</small></div>}
      {cfg.layout === 'frame' && (
        <div className="hda-tvs-preview__events">{events.map((event) => <span key={event}>{event}</span>)}</div>
      )}
      {cfg.layout === 'panel' && (
        <div className="hda-tvs-preview__panel">
          <span>● Alex · Office</span><span>● Front door locked</span><span>● Dogs fed 7:10</span>
          <span className="hda-tvs-preview__ctrl">Lights</span><span className="hda-tvs-preview__ctrl">Movie mode</span>
        </div>
      )}
      {cfg.layout !== 'minimal' && (
        <div className="hda-tvs-preview__apps">
          {(cfg.favorites ?? []).slice(0, 6).map((favorite, index) => (
            <span key={favorite.package} className={index === 0 ? 'is-focused' : undefined}>
              {labels.get(favorite.package) ?? favorite.package.split('.').slice(-2, -1)[0] ?? favorite.package}
            </span>
          ))}
          <span>All apps</span>
        </div>
      )}
    </div>
  );
}

