/**
 * The translation coverage per language and surface, made from the catalogs,
 * the apps' strings and the e-ink words at build and test time
 * (tools/i18n-languages.js languagesPlugin). The admin imports it lazily, so it
 * is a chunk of its own.
 */
declare module 'virtual:homeframe/coverage' {
  /** 0..1 of English's words a language has on a surface, or null where it was not measured. */
  type Share = number | null;
  const coverage: {
    minScreens: number;
    languages: Record<string, { screens: Share; admin: Share; tv: Share; tablet: Share; eink: Share }>;
  };
  export default coverage;
}
