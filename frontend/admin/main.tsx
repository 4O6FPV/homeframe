import { StrictMode, type ReactNode } from 'react';
import { createRoot } from 'react-dom/client';
import { Direction } from 'radix-ui';
import { App } from './App';
import { useLocaleDirection } from './hooks/useLocaleDirection';
import './styles.css';

const container = document.getElementById('admin-root');
if (!container) throw new Error('#admin-root is missing');

/** Radix's primitives read and key the way the language does (right to left in Arabic). */
function DirectionRoot({ children }: { children: ReactNode }) {
  const dir = useLocaleDirection();
  return <Direction.DirectionProvider dir={dir}>{children}</Direction.DirectionProvider>;
}

createRoot(container).render(
  <StrictMode>
    <DirectionRoot>
      <App />
    </DirectionRoot>
  </StrictMode>,
);
