/**
 * Settings → Connections, by dependency (ADMIN-UX-PLAN §16.2): everything the
 * features that are on rely on, each with its state, the features it serves
 * and where it is set up: the form below on this page, or Home Assistant (with
 * its help article). The forms themselves stay below, one per connection.
 */

import { goTo } from '../../lib/utils';
import { HelpLink } from '../help/HelpSheet';
import { Section } from '../Shell';
import { Button, Empty } from '../ui/ad';
import { CONNECTION_FOR } from './connectionFor';
import { DependencyState } from './DependencyBadge';
import { useFeatures } from './useFeatures';

export function ConnectionsOverview() {
  const catalog = useFeatures();
  if (!catalog) return null;
  const names = new Map(catalog.features.map((feature) => [feature.id, feature.name]));
  // What a feature that is on relies on, or what has a form here; worst first.
  const rank = { not_working: 0, found: 1, missing: 2, configured: 3, working: 4 } as const;
  const shown = catalog.dependencies
    .filter((dep) => !dep.core && ((dep.used_by?.length ?? 0) > 0 || CONNECTION_FOR[dep.id]))
    .sort((a, b) => rank[a.state] - rank[b.state] || a.name.localeCompare(b.name));
  return (
    <Section
      id="connections-overview"
      title="What your features use"
      hint="Each service and device a feature relies on, how it is doing, and where to set it up."
    >
      {shown.length === 0 ? <Empty nothingToDo>No feature that is on needs anything beyond Home Assistant.</Empty> : (
        <ul className="hda-deps">
          {shown.map((dep) => {
            const form = CONNECTION_FOR[dep.id];
            const usedBy = (dep.used_by ?? []).map((id) => names.get(id) ?? id);
            return (
              <li key={dep.id} className="hda-dep">
                <div className="hda-dep__lead">
                  <strong>{dep.name}</strong>
                  <DependencyState dep={dep} />
                </div>
                <p className="hda-dep__used">
                  {usedBy.length ? `Used by ${usedBy.slice(0, 4).join(', ')}${usedBy.length > 4 ? ` and ${usedBy.length - 4} more` : ''}.` : 'No feature that is on uses it yet.'}
                  {dep.message ? ` ${dep.message}` : ''}
                </p>
                <div className="hda-dep__act">
                  {form ? (
                    <Button size="sm" onClick={() => goTo(form.section)}>{dep.state === 'working' ? 'Open' : 'Set up'}</Button>
                  ) : (
                    <span className="hda-dep__where">In Home Assistant</span>
                  )}
                  {dep.help ? <HelpLink article={dep.help}>How</HelpLink> : null}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </Section>
  );
}
