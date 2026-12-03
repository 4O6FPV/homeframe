/**
 * The languages manifest, made from the catalogs at build and test time
 * (tools/i18n-languages.js languagesPlugin; src/core/i18n.js imports it).
 */
declare module 'virtual:homeframe/languages' {
  interface LanguageEntry {
    dir: 'ltr' | 'rtl';
    screens: number;
    admin: number;
    derived?: boolean;
    digits?: string;
  }
  const manifest: {
    source: string;
    messages: { screens: number; admin: number };
    languages: Record<string, LanguageEntry>;
  };
  export default manifest;
}
