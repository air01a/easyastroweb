import { useLanguage } from "../../i18n/hook";

/** Passe du français à l'anglais et inversement ; le choix est mémorisé sur l'appareil. */
export default function LanguageButton() {
  const { currentLanguage, changeLanguage } = useLanguage();
  const next = currentLanguage === "fr" ? "en" : "fr";
  const label = next === "fr" ? "Passer en français" : "Switch to English";

  return (
    <button
      type="button"
      onClick={() => changeLanguage(next)}
      aria-label={label}
      title={label}
      className="rounded-lg px-2 py-1.5 text-sm font-medium text-slate-300 transition-colors hover:bg-white/10 hover:text-white"
    >
      {next.toUpperCase()}
    </button>
  );
}
