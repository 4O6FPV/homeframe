import { StrictMode, type ReactNode } from 'react';
import { createRoot } from 'react-dom/client';
import { Direction } from 'radix-ui';
import { App } from './App';
import { useLocaleDirection } from './hooks/useLocaleDirection';
import { usePageTextIsolation } from './hooks/usePageTextIsolation';
import { prefetchPages } from './lib/lazyPage';
import './styles.css';

const container = document.getElementById('admin-root');
if (!container) throw new Error('#admin-root is missing');

/** Radix's primitives read and key the way the language does (right to left in Arabic). */
function DirectionRoot({ children }: { children: ReactNode }) {
  const dir = useLocaleDirection();
  // English the admin still says in a component rather than in a catalog: kept
  // readable on a right-to-left page (hooks/usePageTextIsolation.ts).
  usePageTextIsolation(dir);
  return <Direction.DirectionProvider dir={dir}>{children}</Direction.DirectionProvider>;
}

createRoot(container).render(
  <StrictMode>
    <DirectionRoot>
      <App />
    </DirectionRoot>
  </StrictMode>,
);

// The pages loaded on demand, fetched ahead once the admin shows (lib/lazyPage.tsx).
prefetchPages();
