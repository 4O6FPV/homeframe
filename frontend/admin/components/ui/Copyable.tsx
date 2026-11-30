/**
 * Text to copy somewhere else (a terminal, a file on a card): shown whole,
 * with a Copy button, and a way out when the browser refuses the clipboard.
 */

import { useState } from 'react';

import { Button, Field, Textarea } from './ad';

export function Copyable({ label, text, rows, hint }: { label: string; text: string; rows: number; hint?: string }) {
  const [copied, setCopied] = useState<boolean | null>(null);
  return (
    <Field label={label} hint={hint} as="div">
      <Textarea mono readOnly rows={rows} value={text} aria-label={label} />
      <div className="hda-row">
        <Button
          size="sm"
          onClick={() => {
            navigator.clipboard?.writeText(text).then(() => setCopied(true), () => setCopied(false));
          }}
        >
          Copy
        </Button>
        {copied === true ? <span role="status">Copied.</span> : copied === false ? <span role="status">Select it and copy by hand.</span> : null}
      </div>
    </Field>
  );
}
