import { useState } from "react";
import { Eye } from "lucide-react";
import { useTranslation } from "react-i18next";

const STORAGE_KEY = "night-mode"; // relu par index.html avant le premier affichage

/** Bascule tout l'écran en rouge pour préserver la vision nocturne (filtre dans index.css). */
export default function NightModeButton() {
  const { t } = useTranslation();
  const [active, setActive] = useState(() => document.documentElement.classList.contains("night"));

  const toggle = () => {
    const next = !active;
    document.documentElement.classList.toggle("night", next);
    localStorage.setItem(STORAGE_KEY, next ? "1" : "0");
    setActive(next);
  };

  return (
    <button
      type="button"
      onClick={toggle}
      aria-pressed={active}
      aria-label={t("nav.nightMode")}
      title={t("nav.nightMode")}
      className={`rounded-lg p-2 transition-colors ${active ? "bg-white/20 text-white" : "text-red-400 hover:bg-white/10"}`}
    >
      <Eye className="h-5 w-5" />
    </button>
  );
}
