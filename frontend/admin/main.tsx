import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { App } from './App';
import './styles.css';

const container = document.getElementById('admin-root');
if (!container) throw new Error('#admin-root is missing');

createRoot(container).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
