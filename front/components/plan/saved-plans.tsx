import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import Swal from "sweetalert2";
import { FolderOpen, Save, Trash2 } from "lucide-react";
import { apiService } from "../../api/api";
import type { SavedPlan } from "../../types/api.type";
import { formatDuration, samePlan } from "../../src/plan/plan-schedule";

const NAME_KEY = "plan-name"; // sessionStorage : nom proposé au prochain enregistrement

const planSeconds = (plan: SavedPlan) =>
  plan.targets.reduce((sum, target) => sum + target.captures.reduce((s, c) => s + c.imageCount * c.exposureTime, 0), 0);

/** Enregistrer le plan affiché, ou en charger un autre. `current` vaut null s'il n'y a rien à enregistrer. */
export default function SavedPlans({ current, invalid, onLoad }: {
  current: SavedPlan | null; invalid: boolean; onLoad: (plan: SavedPlan) => void;
}) {
  const { t } = useTranslation();
  const [plans, setPlans] = useState<SavedPlan[]>([]);
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    apiService.getSavedPlans().then(setPlans).catch(() => setFailed(true));
  }, []);

  const confirm = async (title: string, text: string, confirmButtonText: string) =>
    (await Swal.fire({ titleText: title, text, icon: "warning", showCancelButton: true, confirmButtonText, cancelButtonText: t("plan.cancel") })).isConfirmed;

  const save = async () => {
    if (!current) return;
    const loadedName = sessionStorage.getItem(NAME_KEY) ?? "";
    const { value } = await Swal.fire({
      title: t("plan.saveTitle"),
      input: "text",
      inputValue: loadedName,
      inputPlaceholder: t("plan.savePlaceholder"),
      inputAttributes: { maxlength: "80" },
      inputValidator: (text) => (text.trim() ? undefined : t("plan.saveNameRequired")),
      showCancelButton: true,
      confirmButtonText: t("plan.save"),
      cancelButtonText: t("plan.cancel"),
    });
    const name = (value as string | undefined)?.trim();
    if (!name) return;
    try {
      // Liste relue : le plan a pu être créé depuis un autre appareil.
      const exists = (await apiService.getSavedPlans()).some((plan) => plan.name === name);
      if (exists && !(await confirm(t("plan.overwriteTitle", { name }), t("plan.overwriteText"), t("plan.overwrite")))) return;
      setPlans(await apiService.savePlan({ ...current, name }));
      setFailed(false);
      sessionStorage.setItem(NAME_KEY, name);
      Swal.fire({ titleText: t("plan.saved", { name }), icon: "success", toast: true, position: "top", timer: 2000, showConfirmButton: false });
    } catch {
      Swal.fire({ title: t("plan.saveError"), icon: "error" });
    }
  };

  const load = async (plan: SavedPlan) => {
    const unsaved = current?.targets.some((target) => target.captures.length > 0) && !plans.some((other) => samePlan(other, current));
    if (unsaved && !(await confirm(t("plan.replaceTitle"), t("plan.replaceText"), t("plan.load")))) return;
    onLoad(plan);
    sessionStorage.setItem(NAME_KEY, plan.name);
    setOpen(false);
  };

  const remove = async (plan: SavedPlan) => {
    if (!(await confirm(t("plan.deleteTitle", { name: plan.name }), t("plan.deleteText"), t("plan.delete")))) return;
    try {
      setPlans(await apiService.deleteSavedPlan(plan.name));
    } catch {
      Swal.fire({ title: t("plan.deleteError"), icon: "error" });
    }
  };

  const button = "flex items-center gap-2 rounded-lg border border-white/15 px-3 py-1.5 text-sm text-slate-200 transition-colors hover:border-sky-400 hover:text-sky-300 disabled:cursor-not-allowed disabled:opacity-40";

  return (
    <div>
      <div className="flex justify-end gap-2">
        <button type="button" className={button} aria-expanded={open} onClick={() => setOpen(!open)}>
          <FolderOpen className="h-4 w-4" />{t("plan.load")}
        </button>
        <button type="button" className={button} disabled={!current || invalid} onClick={save}>
          <Save className="h-4 w-4" />{t("plan.save")}
        </button>
      </div>
      {open && (
        <div className="mt-2 rounded-xl border border-white/10 bg-slate-900/60 p-2">
          {failed && <p className="p-2 text-sm text-rose-300">{t("plan.listError")}</p>}
          {!failed && plans.length === 0 && <p className="p-2 text-sm text-slate-400">{t("plan.noSaved")}</p>}
          {plans.map((plan) => (
            <div key={plan.name} className="flex items-center gap-2">
              <button type="button" onClick={() => load(plan)} className="min-w-0 flex-1 rounded-lg px-3 py-2 text-left hover:bg-white/10">
                <span className="block truncate font-medium text-white">{plan.name}</span>
                <span className="block truncate text-sm text-slate-400">
                  {plan.targets.map((target) => target.name).join(", ")} · {formatDuration(planSeconds(plan))}
                </span>
              </button>
              <button type="button" aria-label={`${t("plan.delete")} ${plan.name}`} onClick={() => remove(plan)}
                className="rounded-lg p-2 text-slate-400 hover:bg-white/10 hover:text-rose-300">
                <Trash2 className="h-4 w-4" />
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
