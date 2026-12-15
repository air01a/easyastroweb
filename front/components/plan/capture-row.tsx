import { Trash2 } from "lucide-react";
import { useTranslation } from "react-i18next";
import type { ImageConfig } from "./plan.type";
import { captureSeconds, formatDuration } from "../../src/plan/plan-schedule";

const FIELD = "w-full rounded-lg border border-white/20 bg-slate-800 px-2 py-1.5 text-sm text-white focus:border-sky-400 focus:outline-none focus:ring-1 focus:ring-sky-400";

export default function CaptureRow({ capture, filters, expositions, gains, hasDark, onChange, onRemove }: {
  capture: ImageConfig; filters: string[]; expositions: number[]; gains: number[]; hasDark: boolean;
  onChange: (change: Partial<ImageConfig>) => void; onRemove: () => void;
}) {
  const { t } = useTranslation();
  const label = "mb-1 block text-xs text-slate-400";
  // Champ vidé pendant la saisie : 0, signalé en rouge et refusé au lancement
  const number = (value: string) => Math.max(0, Number(value) || 0);
  const invalid = (value: number) => (value > 0 ? "" : "border-rose-400");

  return (
    <div className="grid grid-cols-2 items-end gap-3 rounded-lg bg-white/5 p-3 sm:grid-cols-[5rem_6rem_6rem_1fr_auto_auto]">
      <label>
        <span className={label}>{t("form.imagesNumber")}</span>
        <input type="number" min={1} className={`${FIELD} ${invalid(capture.imageCount)}`} value={capture.imageCount || ""}
          onChange={(e) => onChange({ imageCount: Math.floor(number(e.target.value)) })} />
      </label>
      <label>
        <span className={label}>{t("form.exposition")} (s)</span>
        <input type="number" min={1} list={`expositions-${capture.id}`} className={`${FIELD} ${invalid(capture.exposureTime)}`} value={capture.exposureTime || ""}
          onChange={(e) => onChange({ exposureTime: number(e.target.value) })} />
        <datalist id={`expositions-${capture.id}`}>{expositions.map((v) => <option key={v} value={v} />)}</datalist>
      </label>
      <label>
        <span className={label}>{t("form.gain")}</span>
        <input type="number" min={0} list={`gains-${capture.id}`} className={FIELD} value={capture.gain}
          onChange={(e) => onChange({ gain: number(e.target.value) })} />
        <datalist id={`gains-${capture.id}`}>{gains.map((v) => <option key={v} value={v} />)}</datalist>
      </label>
      <label>
        <span className={label}>{t("form.filter")}</span>
        <select className={FIELD} value={capture.filter} onChange={(e) => onChange({ filter: e.target.value })}>
          {filters.map((f) => <option key={f} value={f}>{f}</option>)}
        </select>
      </label>
      <label className="flex cursor-pointer items-center gap-2 py-1.5 text-sm">
        <input type="checkbox" className="h-4 w-4 accent-sky-500" checked={capture.focus} onChange={(e) => onChange({ focus: e.target.checked })} />
        {t("plan.refocus")}
      </label>
      <div className="flex items-center justify-end gap-3">
        <span className="text-right text-sm tabular-nums text-slate-300">
          {formatDuration(captureSeconds(capture))}
          {!hasDark && <span className="block text-xs text-amber-300">{t("plan.noDark")}</span>}
        </span>
        <button type="button" onClick={onRemove} aria-label={t("form.delete")} title={t("form.delete")}
          className="rounded-lg p-2 text-slate-400 transition-colors hover:bg-rose-500/15 hover:text-rose-300">
          <Trash2 className="h-4 w-4" />
        </button>
      </div>
    </div>
  );
}
