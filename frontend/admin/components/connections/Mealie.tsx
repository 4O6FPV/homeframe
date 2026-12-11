import { useEffect, useState } from 'react';

import { api } from '../../api';
import { StatusLine, useAction } from '../action';
import { Section } from '../Shell';
import { Button, Field, Input } from '../ui/ad';
import { Groceries } from './Groceries';
import { MealPlanShopping } from './MealPlan';
import { ActionRow, StateChip, usePending, type ConnectionState } from './shared';

// --- Mealie (recipes) ------------------------------------------------------

export function Mealie() {
  const [baseUrl, setBaseUrl] = useState('');
  const [token, setToken] = useState('');
  const [configured, setConfigured] = useState(false);
  const [available, setAvailable] = useState<boolean | null>(null);
  const [version, setVersion] = useState<string | null>(null);
  const { status, run } = useAction();
  const { pending, track } = usePending<'save'>();

  useEffect(() => {
    api
      .getMealie()
      .then((current) => {
        setConfigured(current.configured);
        if (current.base_url) setBaseUrl(current.base_url);
        // The probe is the only liveness Mealie has; ask it once so the chip
        // can say "connected" rather than merely "stored".
        if (current.configured) {
          api
            .mealieStatus()
            .then((health) => {
              setAvailable(health.available);
              setVersion(health.version || null);
            })
            .catch(() => setAvailable(false));
        }
      })
      .catch(() => undefined);
  }, []);

  const save = () =>
    track('save', () =>
      run('Saving…', async () => {
        await api.saveMealie({ base_url: baseUrl, token: token || undefined });
        setToken('');
        setConfigured(true);
        // Mealie has no test route; the save stores, and the status probe is
        // the evidence that it works — a version, not just "saved". A stored
        // token pointed at the wrong port answers `available:false` here,
        // which is the "it says saved and nothing works" state to surface.
        const health = await api.mealieStatus();
        setAvailable(health.available);
        setVersion(health.version || null);
        if (!health.available) {
          throw new Error('Saved, but Mealie did not answer. Check the address and the token.');
        }
        return health.version ? `Connected. Mealie ${health.version}.` : 'Connected.';
      }));

  const state: ConnectionState = configured ? (available ? 'connected' : 'configured') : 'unconfigured';

  return (
    <Section
      id="connection-mealie"
      title="Mealie"
      hint="Optional — for Recipes and Meals: search the library, read a recipe on a wall, plan the week and send its ingredients to the shopping list. Saving asks Mealie for its version."
      actions={<StateChip state={state} detail={version ? `Mealie ${version}` : null} />}
    >
      <div className="hda-fields hda-fields--pair">
        <Field label="Address">
          <Input
            mono
            value={baseUrl}
            placeholder="http://mealie.local:9000"
            autoComplete="off"
            onChange={(event) => setBaseUrl(event.target.value)}
          />
        </Field>
        <Field
          label="API token"
          hint={configured ? 'A token is stored. Type a new one to replace it.' : 'Mealie → Profile → API tokens.'}
        >
          <Input
            type="password"
            value={token}
            autoComplete="off"
            placeholder={configured ? '••••••••' : ''}
            onChange={(event) => setToken(event.target.value)}
          />
        </Field>
      </div>

      <ActionRow>
        <Button
          variant="primary"
          disabled={!baseUrl || (!configured && !token) || pending !== null}
          onClick={save}
          state={pending === 'save' ? 'loading' : 'idle'}
        >
          {pending === 'save' ? 'Saving…' : 'Save'}
        </Button>
      </ActionRow>
      <StatusLine status={status} />
      {configured ? <MealPlanShopping /> : null}
      {configured ? <Groceries /> : null}
    </Section>
  );
}
