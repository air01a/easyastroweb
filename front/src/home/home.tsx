
import { ObservatoryCard } from "../../components/observatory/observatoryCard";
import { TelescopeSumUpCard } from "../../components/observatory/telescopeSumUpCard";
import Button from "../../design-system/buttons/main";
import { useCatalogStore, useObserverStore } from "../../store/store";
import { H1 } from "../../design-system/text/titles";
import Card, { InfoRow } from "../../design-system/box/card";
import { Cable, MapPin, Moon, Sun, Telescope } from "lucide-react";
import DeviceStatus from "../../components/observatory/hardware";
import { useEffect, useState } from "react";
import { apiService } from "../../api/api";
import LoadingIndicator from "../../design-system/messages/loadingmessage";
import { useTranslation } from 'react-i18next';

export default function Home() {

  const { catalog } = useCatalogStore()
  const {observatory, telescope, camera, filterWheel, setConnected, setFWConnected, setCameraConnected, setFocuserConnected, setTelescopeConnected} = useObserverStore();
  const [hardware, setHardware] = useState<Record<string, string>|null>(null);
  const { t } = useTranslation();

  const location = observatory.name || t('global.unknownObservatory');
  const sun = {
    rise: catalog[0]?.sunrise?.toLocaleString().split(' ')[1] || '',
    set: catalog[0]?.sunset?.toLocaleString().split(' ')[1] || '',
    meridian: catalog[0]?.meridian?.toLocaleString().split(' ')[1] || '',
  }
  const moon = {
    rise: catalog[1]?.sunrise?.toLocaleString().split(' ')[1] || '',
    set: catalog[1]?.sunset?.toLocaleString().split(' ')[1] || '',
    illumination: catalog[1]?.illumination || 0, 
    image: catalog[1]?.image||'', 
  }

  const checkConnection = async () => {
      const isConnected = await apiService.getIsConnected();
      if (isConnected) {
        if (isConnected.telescope_connected && isConnected.camera_connected) {
          setConnected(true);
        } else {
          setConnected(false);
        }
        setFWConnected(isConnected.filter_wheel_connected);
        setCameraConnected(isConnected.camera_connected);
        setFocuserConnected(isConnected.focuser_connected);
        setTelescopeConnected(isConnected.telescope_connected);

      }

    }

  const fetchHardware = async (rescan=false) => {
      try {
        if (rescan) {
          const connection = await apiService.connectHardWare();
          const nowUtcIso = new Date().toISOString();

          if (connection && connection.telescope_connected && connection.camera_connected) {
            await apiService.setUtcDate(nowUtcIso);
            checkConnection();
          }

        } 
        const hardwareData = await apiService.getHardwareName();
        setHardware(hardwareData);
        
      } catch (error) {
        console.error("Error fetching hardware data:", error);
      }
    };


  useEffect(() => {
    

    checkConnection();
    fetchHardware();
  },[]);

  return (
    <div className="mx-auto w-full max-w-5xl py-4">
      <H1>{t('home.observatoryWelcome', {observatory:location})}</H1>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
        <Card title={t('home.theHardware')} icon={<Cable className="h-5 w-5 text-sky-400" />} className="md:col-span-2 lg:col-span-1">
          {hardware ? <DeviceStatus
              mount_name={hardware.mount_name}
              fw_name={hardware.fw_name}
              focuser_name={hardware.focuser_name}
              camera_name={hardware.camera_name}
              date={hardware.utc_date}
              location={hardware.telescope_location}
            /> : <LoadingIndicator/>}
          <div className="mt-4 flex justify-center"><Button onClick={()=>{ setHardware(null); fetchHardware(true)}}>{t('global.update')}</Button></div>
        </Card>

        <Card title={t('home.theSun')} icon={<Sun className="h-5 w-5 text-amber-300" />}>
          <InfoRow label={t('global.rise')}>{sun.rise}</InfoRow>
          <InfoRow label={t('global.set')}>{sun.set}</InfoRow>
          <InfoRow label={t('global.meridian')}>{sun.meridian}</InfoRow>
        </Card>

        <Card title={t('home.theMoon')} icon={<Moon className="h-5 w-5 text-slate-300" />}>
          <InfoRow label={t('global.rise')}>{moon.rise}</InfoRow>
          <InfoRow label={t('global.set')}>{moon.set}</InfoRow>
          <InfoRow label={t('global.illumination')}>{moon.illumination.toFixed(1)}%</InfoRow>
          {moon.image && <img
            src={`/catalog/${moon.image}`}
            alt={`Phase lunaire : ${moon.illumination}`}
            width={100}
            height={100}
            className="mx-auto mt-4 rounded-full"
          />}
        </Card>
      </div>

      <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-2">
        <Card title={t('home.theSite')} icon={<MapPin className="h-5 w-5 text-sky-400" />}>
          <ObservatoryCard item={observatory}/>
        </Card>
        <Card title={t('home.theScope')} icon={<Telescope className="h-5 w-5 text-sky-400" />}>
          <TelescopeSumUpCard telescope={telescope} camera={camera} filterWheel={filterWheel} />
        </Card>
      </div>
    </div>
  )
}
