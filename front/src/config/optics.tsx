import ObservatoryList from '../../components/observatory/observatory';
import { apiService } from '../../api/api';
import { useEffect, useState } from 'react';
import type {  ConfigItems } from '../../store/config.type';
import type { Field } from '../../types/dynamicform.type';
import { TelescopeCard} from '../../components/observatory/telescopeCard';

import { useObserverStore } from "../../store/store";

const  OpticsConfig =  () => {
    const [items, setItems] = useState<ConfigItems[]>([]);
    const [layout, setLayout] = useState<Field[]>([]);

    const {observatory, telescope, initializeObserver, sunRise, sunSet, date } = useObserverStore();

    useEffect(() => {
        const loadTelescope = async () => {
            const obs = await apiService.getTelescope();
            const layout = await apiService.getTelescopeSchema();
            setLayout(layout);
            setItems(obs);
        }

        loadTelescope();
    },[])

    const handleEdit = async (item: ConfigItems, isDelete: boolean = false) => {
        if (isDelete) {
            await apiService.deleteTelescope(item);
        } else {
            await apiService.setTelescope(item);
            // Élément sélectionné : la modification s'applique aussitôt, comme côté back.
            if (item.id === telescope.id) initializeObserver(item, observatory, date, sunSet, sunRise);
        }
        const obs = await apiService.getTelescope();
        setItems(obs);

    };

    const changeTelescope = async (telescope : ConfigItems) =>{
        apiService.setCurrentTelescope(telescope.id as string);
        initializeObserver(telescope, observatory, date, sunSet, sunRise);
        
        
    }

    return ( <div>
                <div className="flex items-center justify-center">
                </div>
                    <ObservatoryList 
                        items={items} 
                        onSelect={changeTelescope} 
                        selectedItem={telescope.id as string} 
                        onEdit={handleEdit} 
                        formLayout={layout} 
                        CardComponent={TelescopeCard}
                    />
                </div>
            )

}

export default OpticsConfig;