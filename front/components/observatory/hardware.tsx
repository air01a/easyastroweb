import React from "react";
import { useTranslation } from 'react-i18next';
import { InfoRow } from '../../design-system/box/card';

type DeviceStatusProps = {
  mount_name: string;
  fw_name: string;
  focuser_name: string;
  camera_name: string;
  date: string;
  location: string;
};

const isConnected = (name: string) => name !== "Not connected";

const truncateWithTooltip = (name: string) => {
  const truncated = name.length > 40 ? name.slice(0, 40) + "..." : name;
  return (
    <span title={name} className="truncate max-w-[200px] inline-block align-middle">
      {truncated}
    </span>
  );
};

const DeviceStatus: React.FC<DeviceStatusProps> = ({
  mount_name,
  fw_name,
  focuser_name,
  camera_name,
  date,
  location,
}) => {
  const { t } = useTranslation();

  const devices = [
    { label: "mount", name: mount_name },
    { label: "camera", name: camera_name },
    { label: "focuser", name: focuser_name },
    { label: "filterwheel", name: fw_name },

  ];

  return (
    <div>
      {devices.map((device) => (
        <InfoRow key={device.label} label={t(`global.${device.label}`)}>
          <span className={isConnected(device.name) ? "" : "text-slate-500"}>{truncateWithTooltip(device.name)}</span>
          <span
            role="img"
            aria-label={isConnected(device.name) ? "OK" : "Not connected"}
            className={`ml-2 inline-block h-2 w-2 rounded-full align-middle ${isConnected(device.name) ? "bg-emerald-400" : "bg-rose-500"}`}
          />
        </InfoRow>
      ))}
      <InfoRow label="Date">{date}</InfoRow>
      <InfoRow label="Location">{location}</InfoRow>
    </div>
  );
};

export default DeviceStatus;
