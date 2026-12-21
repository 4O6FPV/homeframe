/**
 * Settings → API and assistants (docs/AUTOMATION-API.md): AI assistants and the
 * keys they, scripts and webhooks sign in with. One read feeds both sections;
 * what assistants asked for, waiting for an adult, comes first.
 */

import { t } from '../../../src/core/i18n.js';
import { Section } from '../Shell';
import { AssistantRequests } from './Access';
import { ApiKeys, LoadError, useAutomationKeys } from './ApiKeys';
import { Assistants } from './Assistants';

export function ApiAndAssistants() {
  const [state, error, reload] = useAutomationKeys();
  if (error) {
    return (
      <Section id="automation-keys" title={t('admin.automation.keys.title')}>
        <LoadError error={error} retry={reload} />
      </Section>
    );
  }
  return (
    <>
      <AssistantRequests onDecided={reload} />
      <Assistants state={state} reload={reload} />
      <ApiKeys state={state} reload={reload} />
    </>
  );
}
