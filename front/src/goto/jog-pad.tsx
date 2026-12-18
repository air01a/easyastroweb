import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Camera, LoaderCircle, Move, Square } from "lucide-react";
import { useTranslation } from "react-i18next";
import { apiService } from "../../api/api";
import Card from "../../design-system/box/card";
import Button from "../../design-system/buttons/main";
import Input from "../../design-system/inputs/input";
import type { JogDirection } from "../../types/api.type";

const RENEW_MS = 300; // le back arrête la monture sans nouvelle au bout de 1,5 s
// Vue vers le sud dans l'hémisphère nord : l'est est à gauche, l'ouest à droite.
const KEYS: Record<string, JogDirection> = { ArrowUp: "north", ArrowDown: "south", ArrowLeft: "east", ArrowRight: "west" };

export default function JogPad({ disabled, altaz }: { disabled: boolean; altaz: boolean }) {
  const { t } = useTranslation();
  const [speed, setSpeed] = useState(0);
  const [rates, setRates] = useState<string[]>([]);
  const [moving, setMoving] = useState<JogDirection | null>(null);
  const [failed, setFailed] = useState(false);
  const [exposure, setExposure] = useState("2");
  const [photo, setPhoto] = useState<string | null>(null);
  const [shooting, setShooting] = useState(false);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);
  const movingRef = useRef<JogDirection | null>(null);

  const stop = useCallback(() => {
    if (timer.current) clearInterval(timer.current);
    timer.current = null;
    if (movingRef.current) {
      movingRef.current = null;
      setMoving(null);
      apiService.stopMove().catch(() => undefined);
    }
  }, []);

  const start = useCallback((direction: JogDirection) => {
    if (disabled || movingRef.current === direction) return;
    stop();
    movingRef.current = direction;
    setMoving(direction);
    setFailed(false);
    const send = () => apiService.moveMount(direction, speed).catch(() => { setFailed(true); stop(); });
    send();
    timer.current = setInterval(send, RENEW_MS);
  }, [disabled, speed, stop]);

  // Vitesses de la monture (crans du pilote INDI, échelle régulière en Alpaca).
  useEffect(() => {
    apiService.getMoveRates()
      .then(({ rates, default: initial }) => { setRates(rates); setSpeed(initial); })
      .catch(() => setRates([]));
  }, []);

  // Flèches du clavier, sauf pendant une saisie.
  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      const direction = KEYS[e.key];
      const typing = e.target instanceof Element && e.target.closest("input, textarea, select") !== null;
      if (!direction || e.repeat || typing) return;
      e.preventDefault();
      start(direction);
    };
    const up = (e: KeyboardEvent) => { if (KEYS[e.key]) stop(); };
    const hidden = () => { if (document.hidden) stop(); };
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    window.addEventListener("blur", stop);
    document.addEventListener("visibilitychange", hidden);
    return () => {
      window.removeEventListener("keydown", down);
      window.removeEventListener("keyup", up);
      window.removeEventListener("blur", stop);
      document.removeEventListener("visibilitychange", hidden);
    };
  }, [start, stop]);

  useEffect(() => stop, [stop]); // quitter la page arrête la monture
  useEffect(() => { if (disabled) stop(); }, [disabled, stop]);
  useEffect(() => () => { if (photo) URL.revokeObjectURL(photo); }, [photo]);

  const seconds = Number(exposure.replace(",", "."));
  const validExposure = Number.isInteger(seconds) && seconds >= 1 && seconds <= 60;

  // Valeurs lues à chaque tour de la boucle, sans la relancer.
  const secondsRef = useRef(seconds);
  secondsRef.current = seconds;
  const disabledRef = useRef(disabled);
  disabledRef.current = disabled;
  const loopRef = useRef(false);
  const shootingRef = useRef(false);
  const [loop, setLoop] = useState(false);

  const shootOnce = async (): Promise<boolean> => {
    setShooting(true);
    try {
      const blob = await apiService.capture(secondsRef.current);
      setPhoto(URL.createObjectURL(blob));
      return true;
    } catch {
      setFailed(true);
      return false;
    } finally {
      setShooting(false);
    }
  };

  const runLoop = async () => {
    if (shootingRef.current) return; // une pose est déjà en cours : la boucle la suivra
    shootingRef.current = true;
    try {
      do {
        if (disabledRef.current) {
          // Pointage en cours : la route de capture renverrait l'ancienne image sans poser.
          await new Promise((resolve) => setTimeout(resolve, 1000));
          continue;
        }
        if (!(await shootOnce())) {
          loopRef.current = false;
          setLoop(false);
        }
      } while (loopRef.current);
    } finally {
      shootingRef.current = false;
    }
  };

  const toggleLoop = (enabled: boolean) => {
    loopRef.current = enabled;
    setLoop(enabled);
    if (enabled) runLoop();
  };

  useEffect(() => () => { loopRef.current = false; }, []); // quitter la page arrête la boucle

  const label = (direction: JogDirection) => t(`goto.jog.${altaz ? "altaz" : "eq"}.${direction}`);

  const arrow = (direction: JogDirection, Icon: typeof ArrowUp, area: string) => (
    <button type="button" aria-label={label(direction)} title={label(direction)} disabled={disabled}
      style={{ gridArea: area }}
      onPointerDown={(e) => {
        try { e.currentTarget.setPointerCapture(e.pointerId); } catch { /* pointeur déjà relâché */ }
        start(direction);
      }}
      onPointerUp={stop} onPointerCancel={stop} onLostPointerCapture={stop}
      onContextMenu={(e) => e.preventDefault()}
      className={`flex h-16 w-16 touch-none select-none flex-col items-center justify-center rounded-xl border text-xs transition-colors disabled:opacity-40 ${
        moving === direction ? "border-sky-400 bg-sky-600 text-white" : "border-white/10 bg-slate-800 text-slate-200 hover:bg-slate-700"}`}>
      <Icon className="h-6 w-6" />
      <span>{label(direction)}</span>
    </button>
  );

  return (
    <Card title={t("goto.jog.title")} icon={<Move className="h-5 w-5 text-sky-400" />}>
      <div className="flex flex-wrap items-start gap-6">
        <div className="grid gap-2" style={{ gridTemplateAreas: '". n ." "e s w" ". d ."' }}>
          {arrow("north", ArrowUp, "n")}
          {arrow("east", ArrowLeft, "e")}
          <button type="button" aria-label={t("goto.jog.stop")} title={t("goto.jog.stop")} disabled={disabled} onClick={stop}
            style={{ gridArea: "s" }}
            className="flex h-16 w-16 items-center justify-center rounded-xl border border-rose-400/40 bg-rose-500/10 text-rose-200 hover:bg-rose-500/20 disabled:opacity-40">
            <Square className="h-6 w-6" />
          </button>
          {arrow("west", ArrowRight, "w")}
          {arrow("south", ArrowDown, "d")}
        </div>

        <div className="min-w-48 flex-1 space-y-3 text-sm">
          <div>
            <p className="mb-1 text-slate-300">{t("goto.jog.speed")}</p>
            <div className="flex flex-wrap gap-2">
              {rates.map((rate, s) => (
                <button key={rate} type="button" onClick={() => setSpeed(s)} disabled={moving !== null}
                  className={`rounded-lg px-3 py-1.5 ${speed === s ? "bg-sky-600 text-white" : "bg-slate-800 text-slate-300 hover:bg-slate-700"}`}>
                  {rate}
                </button>
              ))}
              {rates.length === 0 && <span className="text-slate-400">{t("goto.jog.driverSpeed")}</span>}
            </div>
          </div>
          <p className="text-xs text-slate-400">{t("goto.jog.hint")}</p>
          {failed && <p role="alert" className="text-rose-300">{t("goto.jog.failed")}</p>}
          <div className="flex flex-wrap items-center gap-3 border-t border-white/5 pt-3">
            <label className="text-slate-300">
              {t("goto.jog.exposure")}
              <Input type="text" inputMode="numeric" className="w-16" value={exposure} onChange={(e) => setExposure(e.target.value)} />
            </label>
            <Button disabled={disabled || shooting || loop || moving !== null || !validExposure} onClick={runLoop}>
              {shooting ? <LoaderCircle className="h-4 w-4 animate-spin" /> : <Camera className="h-4 w-4" />}
            </Button>
            <span className="text-slate-400">{t("goto.jog.photo")}</span>
            <label className="flex items-center gap-2 text-slate-300">
              <input type="checkbox" checked={loop} disabled={!validExposure && !loop} onChange={(e) => toggleLoop(e.target.checked)} />
              {t("goto.jog.loop")}
            </label>
          </div>
        </div>
      </div>
      {photo && <img src={photo} alt={t("goto.jog.photo")} className="mx-auto mt-4 max-h-[50vh] rounded-lg border border-white/10" />}
    </Card>
  );
}
