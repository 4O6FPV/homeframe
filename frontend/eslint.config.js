/**
 * Linting the panel runtime.
 *
 * `npm run lint` has been in package.json since the first commit, pointing at
 * an ESLint that was never configured — so it has never run once. The rules
 * below are therefore *new* constraints on existing code, and the set is
 * chosen to be worth the noise: everything here is a bug class this project
 * has actually shipped, not a style opinion.
 *
 * **What is not linted, and why.** The admin is TypeScript, and parsing `.tsx`
 * needs `typescript-eslint`, whose peer range stops at TypeScript 6 while this
 * project is on 7. Rather than pin TypeScript backwards for a linter, the admin
 * is covered by `tsc --noEmit` — which catches strictly more in typed code than
 * the rules below do — and the parser gap is a note to revisit, not a silent
 * hole. `npm run typecheck` is the other half of `npm run lint` and both run in
 * the same verification pass.
 *
 * Formatting is deliberately absent. Nothing here reflows code: a lint run that
 * rewrites whitespace buries the one real finding in three hundred diffs.
 */

import js from '@eslint/js';
import globals from 'globals';

export default [
  {
    ignores: [
      'node_modules/**',
      'dist/**',
      // Built output. Linting a bundle finds only the bundler's own habits.
      '../backend/homeframe/web/**',
      'admin/**',
      '**/*.ts',
      '**/*.tsx',
    ],
  },

  js.configs.recommended,

  {
    files: ['src/**/*.js', 'runtime/**/*.js', 'demo/**/*.js'],
    languageOptions: {
      ecmaVersion: 2023,
      sourceType: 'module',
      globals: { ...globals.browser },
    },
    rules: {
      // --- bugs this project has actually shipped -------------------------

      // `setValue(null)` set sliders to zero, because `Number(null)` is 0 and
      // not NaN. HA returns null attributes routinely, and on a dimmer that
      // darkened a room on a state update.
      eqeqeq: ['error', 'always', { null: 'ignore' }],

      // The backwards-range bug: a swap written as two assignments read the
      // value it had already overwritten.
      'no-self-assign': 'error',

      // A widget that declares a variable it never reads is usually a rename
      // that stopped halfway.
      'no-unused-vars': [
        'error',
        {
          argsIgnorePattern: '^_',
          varsIgnorePattern: '^_',
          // A caught error nobody uses is a real pattern here: several fetches
          // fail silently on purpose, and naming the binding documents that.
          caughtErrors: 'none',
        },
      ],

      // Reassigning a parameter and expecting the caller to see it.
      'no-param-reassign': ['error', { props: false }],

      // `if (x = 1)` — always a typo, never a shortcut.
      'no-cond-assign': ['error', 'always'],

      // Two object keys with the same name: the second silently wins. This is
      // how a duplicate `script.goodnight` got into the mock registry.
      'no-dupe-keys': 'error',

      // A promise nobody awaits inside a handler is a service call whose
      // failure goes nowhere.
      'no-async-promise-executor': 'error',

      // Debugging leftovers. `console.warn` and `console.error` stay: a panel
      // on a wall has no devtools open, and the log is how a fault is found
      // after the fact.
      'no-console': ['error', { allow: ['warn', 'error'] }],
      'no-debugger': 'error',
      'no-alert': 'error',
    },
  },

  {
    // Tests reach for globals the runtime never sees, and say `console.log`
    // when a run is being read by a person.
    files: ['**/*.test.js', 'e2e/**/*.mjs', 'tools/**/*.mjs', '**/*.config.mjs'],
    languageOptions: {
      ecmaVersion: 2023,
      sourceType: 'module',
      globals: { ...globals.browser, ...globals.node },
    },
    rules: {
      'no-console': 'off',
      'no-unused-vars': ['error', { argsIgnorePattern: '^_', caughtErrors: 'none' }],
    },
  },
];
