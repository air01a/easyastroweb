import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { CheckCircle, XCircle } from "lucide-react";
import { apiService } from "../../api/api";
import { H1, H2 } from "../../design-system/text/titles";
import TextInput from "../../design-system/inputs/input";
import SelectInput from "../../design-system/inputs/select";
import Button from "../../design-system/buttons/main";
import { FlashMessage } from "../../design-system/messages/flashmessages";
import type {
  DeviceKey,
  DriverConfig,
  DriverName,
  DriverTestResult,
  IndiDevices,
} from "../../types/api.type";

const DEVICE_KEYS: DeviceKey[] = ["telescope", "camera", "focuser", "filterwheel"];
const DRIVERS: DriverName[] = ["simulator", "alpaca", "indi"];

/** Extrait le « detail » FastAPI d'une erreur « HTTP 409: {...} » levée par apiService. */
function errorDetail(error: unknown): string {
  const text = error instanceof Error ? error.message : String(error);
  const json = text.indexOf("{");
  if (json >= 0) {
    try {
      const detail = JSON.parse(text.slice(json)).detail;
      if (typeof detail === "string") return detail;
    } catch {
      /* message non JSON : on l'affiche tel quel */
    }
  }
  return text;
}

type Flash = { type: "success" | "error" | "info"; message: string } | null;

export default function DriverConfigPage() {
  const { t } = useTranslation();
  const [config, setConfig] = useState<DriverConfig | null>(null);
  const [devices, setDevices] = useState<IndiDevices | null>(null);
  const [testResult, setTestResult] = useState<DriverTestResult | null>(null);
  const [busy, setBusy] = useState<"" | "discover" | "test" | "save">("");
  const [flash, setFlash] = useState<Flash>(null);

  useEffect(() => {
    apiService
      .getDriver()
      .then(setConfig)
      .catch((e) => setFlash({ type: "error", message: errorDetail(e) }));
  }, []);

  if (!config) {
    return <div className="p-6">{t("driver.loading")}</div>;
  }

  const update = (patch: Partial<DriverConfig>) => {
    setConfig({ ...config, ...patch });
    setTestResult(null);
  };
  const updateServer = (section: "alpaca" | "indi", field: "host" | "port", value: string) => {
    // Champ vide = NaN (envoyé comme null) : l'affichage reste vide et le back refuse avec un message clair.
    const parsed = field === "port" ? (value.trim() === "" ? NaN : Number(value)) : value;
    update({ [section]: { ...config[section], [field]: parsed } } as Partial<DriverConfig>);
  };
  const updateDevice = (key: DeviceKey, value: string) =>
    update({ indi: { ...config.indi, [key]: value } });

  const discover = async () => {
    setBusy("discover");
    try {
      const found = await apiService.getIndiDevices(config.indi.host, config.indi.port);
      setDevices(found);
      // Préremplit les appareils encore vides quand le serveur n'en propose qu'un.
      const indi = { ...config.indi };
      for (const key of DEVICE_KEYS) {
        if (!indi[key] && found[key].length === 1) indi[key] = found[key][0];
      }
      update({ indi });
      // Un même appareil peut avoir plusieurs rôles (caméra avec roue intégrée) : on compte les noms.
      const total = new Set(DEVICE_KEYS.flatMap((k) => found[k])).size;
      setFlash({ type: total ? "success" : "info", message: t("driver.devicesFound", { count: total }) });
    } catch (e) {
      setDevices(null);
      setFlash({ type: "error", message: errorDetail(e) });
    } finally {
      setBusy("");
    }
  };

  const test = async () => {
    setBusy("test");
    try {
      setTestResult(await apiService.testDriver(config));
    } catch (e) {
      setFlash({ type: "error", message: errorDetail(e) });
    } finally {
      setBusy("");
    }
  };

  const save = async () => {
    setBusy("save");
    try {
      const result = await apiService.setDriver(config);
      setConfig(result.driver);
      const connected = DEVICE_KEYS.filter((k) => result.connected[k]).length;
      setFlash({ type: "success", message: t("driver.saved", { connected, total: DEVICE_KEYS.length }) });
    } catch (e) {
      setFlash({ type: "error", message: errorDetail(e) });
    } finally {
      setBusy("");
    }
  };

  const serverFields = (section: "alpaca" | "indi") => (
    <div className="flex flex-wrap items-center gap-4 mb-4">
      <label className="flex items-center">
        {t("driver.host")}
        <TextInput
          value={config[section].host}
          onChange={(e) => updateServer(section, "host", e.target.value)}
        />
      </label>
      <label className="flex items-center">
        {t("driver.port")}
        <TextInput
          type="number"
          min={1}
          max={65535}
          className="w-28"
          value={Number.isNaN(config[section].port) ? "" : config[section].port}
          onChange={(e) => updateServer(section, "port", e.target.value)}
        />
      </label>
    </div>
  );

  return (
    <div className="p-6 max-w-3xl mx-auto">
      <H1>{t("driver.title")}</H1>

      <label className="flex items-center mb-6">
        {t("driver.driver")}
        <SelectInput value={config.driver} onChange={(e) => update({ driver: e.target.value as DriverName })}>
          {DRIVERS.map((d) => (
            <option key={d} value={d}>
              {t(`driver.names.${d}`)}
            </option>
          ))}
        </SelectInput>
      </label>

      {config.driver === "simulator" && <p className="mb-6 text-gray-300">{t("driver.simulatorHelp")}</p>}

      {config.driver === "alpaca" && (
        <section className="mb-6">
          <H2>{t("driver.names.alpaca")}</H2>
          {serverFields("alpaca")}
        </section>
      )}

      {config.driver === "indi" && (
        <section className="mb-6">
          <H2>{t("driver.names.indi")}</H2>
          {serverFields("indi")}
          <Button type="button" disabled={busy !== ""} onClick={discover} className="mb-4">
            {busy === "discover" ? t("driver.discovering") : t("driver.discover")}
          </Button>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {DEVICE_KEYS.map((key) => {
              const options = new Set(devices ? devices[key] : []);
              if (config.indi[key]) options.add(config.indi[key]);
              return (
                <label key={key} className="flex items-center justify-between">
                  {t(`driver.devices.${key}`)}
                  {devices ? (
                    <SelectInput value={config.indi[key]} onChange={(e) => updateDevice(key, e.target.value)}>
                      <option value="">{t("driver.none")}</option>
                      {[...options].map((name) => (
                        <option key={name} value={name}>
                          {name}
                        </option>
                      ))}
                    </SelectInput>
                  ) : (
                    <TextInput
                      value={config.indi[key]}
                      placeholder={t("driver.deviceName")}
                      onChange={(e) => updateDevice(key, e.target.value)}
                    />
                  )}
                </label>
              );
            })}
          </div>
        </section>
      )}

      {testResult && (
        <table className="w-full mb-6 text-left">
          <tbody>
            {DEVICE_KEYS.map((key) => (
              <tr key={key} className="border-b border-gray-700">
                <td className="py-2">{t(`driver.devices.${key}`)}</td>
                <td className="py-2">{testResult[key].name}</td>
                <td className="py-2">
                  {testResult[key].connected ? (
                    <CheckCircle className="text-green-500" />
                  ) : (
                    <span className="flex items-center gap-2 text-red-400">
                      <XCircle /> {testResult[key].error}
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <div className="flex justify-center gap-4">
        <Button type="button" disabled={busy !== ""} onClick={test} className="bg-gray-600 hover:bg-gray-700">
          {busy === "test" ? t("driver.testing") : t("driver.test")}
        </Button>
        <Button type="button" disabled={busy !== ""} onClick={save}>
          {busy === "save" ? t("driver.saving") : t("driver.save")}
        </Button>
      </div>

      {flash && (
        <FlashMessage type={flash.type} message={flash.message} duration={5000} onClose={() => setFlash(null)} />
      )}
    </div>
  );
}
