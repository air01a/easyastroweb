// services/api.ts
import type { PlanType, SavedPlan, DarkLibraryType, DarkLibraryProcessType, PlansHistory, NightReport, ImageSettings, FhwmType, FwhmResults, DriverConfig, DriverTestResult, IndiDevices, PolarStatus, GotoStatus, GotoTarget, GotoSearchResult, JogDirection} from "../types/api.type";
import type { ConfigItems } from "../store/config.type";
import type {Field} from '../types/dynamicform.type'

export class ApiService {
  private baseUrl: string;

  constructor() {
    const isDevelopment = process.env.NODE_ENV === 'development';
    this.baseUrl = isDevelopment 
      ? 'http://localhost:8000/api/v1'
      : '/api/v1';
  }

  private getFullUrl(endpoint: string): string {
    return `${this.baseUrl}${endpoint}`;
  }

  private async request<T>(endpoint: string, options: RequestInit): Promise<T> {
    try {
      const response = await fetch(this.getFullUrl(endpoint), {
        ...options,
        headers: {
          'Content-Type': 'application/json',
          ...(options.headers || {}),
        }
      });

      if (!response.ok) {
        const errorText = await response.text();
        throw new Error(`HTTP ${response.status}: ${errorText}`);
      }

      const contentType = response.headers.get('content-type');
      return contentType && contentType.includes('application/json')
        ? await response.json()
        : ({} as T);  // ou throw si tu attends toujours du JSON
    } catch (error) {
      console.error('API error:', error);
      throw error;
    }
  }

  getBaseUrl():string {
    return this.baseUrl
  }

  // Exemple de méthode métier
  async sendPlans(plans: PlanType[]): Promise<boolean> {
    return this.request<boolean>('/observation/start', {
      method: 'POST',
      body: JSON.stringify(plans),
    });
  }

  async sendConfig(config : ConfigItems) {
    return this.request<boolean>('/config', {
      method: 'POST',
      body: JSON.stringify(config),
    });
  }

  async getConfig() {
    return this.request<ConfigItems>('/config', {
      method: 'GET'
    });
  }

  async getDriver(): Promise<DriverConfig> {
    return this.request<DriverConfig>('/driver', { method: 'GET' });
  }

  async setDriver(config: DriverConfig): Promise<{ driver: DriverConfig; connected: Record<string, boolean> }> {
    return this.request('/driver', { method: 'POST', body: JSON.stringify(config) });
  }

  async testDriver(config: DriverConfig): Promise<DriverTestResult> {
    return this.request<DriverTestResult>('/driver/test', { method: 'POST', body: JSON.stringify(config) });
  }

  async getIndiDevices(host: string, port: number): Promise<IndiDevices> {
    const query = new URLSearchParams({ host, port: String(port) });
    return this.request<IndiDevices>(`/driver/indi/devices?${query}`, { method: 'GET' });
  }

  async getConfigScheme(): Promise<Field[]> {
    return this.request<Field[]>('/config/scheme', {
      method: 'GET'
    });
  }

  
  async getObservatory() : Promise<ConfigItems[]> {
    return this.request<ConfigItems[]>('/observatories', {
      method: 'GET'
    });
  }

  async setObservatory(observatoryConfiguration : ConfigItems) : Promise<void> {
    await this.request<ConfigItems[]>('/observatories', {
      method: 'POST',
      body: JSON.stringify(observatoryConfiguration)
    });
  }

  async deleteObservatory(observatoryConfiguration : ConfigItems) : Promise<void> {
    await this.request<ConfigItems[]>('/observatories', {
      method: 'DELETE',
      body: JSON.stringify(observatoryConfiguration)
    });
  }


  async setCurrentObservatory(observatory : string) : Promise<void> {
      await this.request<ConfigItems[]>('/observatories/current', {
        method: 'PUT',
        body: JSON.stringify({observatory})
      });
  }

  async getObservatoryScheme(): Promise<Field[]> {
    return this.request<Field[]>('/observatories/schema', {
      method: 'GET'
    });
  }

  async getCurrentObservatory(): Promise<ConfigItems> {
    return this.request<ConfigItems>('/observatories/current', {
      method: 'GET'
    });
  }

  async getTelescope(): Promise<ConfigItems[]> {
    return this.request<ConfigItems[]>('/telescopes', {
      method: 'GET'
    });
  }

  async getTelescopeSchema(): Promise<Field[]> {
    return this.request<Field[]>('/telescopes/schema', {
      method: 'GET'
    });


  }

  async setTelescope(telescopeConfiguration : ConfigItems) : Promise<void> {
    await this.request<ConfigItems[]>('/telescopes', {
      method: 'POST',
      body: JSON.stringify(telescopeConfiguration)
    });
  }

  async deleteTelescope(telescopeConfiguration : ConfigItems) : Promise<void> {
    await this.request<ConfigItems[]>('/telescopes', {
      method: 'DELETE',
      body: JSON.stringify(telescopeConfiguration)
    });
  }

  async getCurrentTelescope(): Promise<ConfigItems> {
    return this.request<ConfigItems>('/telescopes/current', {
      method: 'GET'
    });
  }


  async setCurrentTelescope(telescope: string): Promise<void> {
    this.request<ConfigItems>('/telescopes/current', {
      method: 'PUT',
      body: JSON.stringify({telescope})
    });

  }


  async setBinX(binx: number): Promise<void> {
    this.request('/cameras/binx', {
      method: 'PUT',
      body: JSON.stringify({binx})
    });

  }

  
  async setBinY(biny: number): Promise<void> {
    this.request('/cameras/biny', {
      method: 'PUT',
      body: JSON.stringify({biny})
    });

  }


  async getImageSettings(): Promise<ImageSettings> {
    return this.request<ImageSettings>('/observation/image_settings', {
      method: 'GET',
    });
  }

  async setImageSettings(stretch:number, black_point: number): Promise<void> {
    await this.request<ConfigItems>('/observation/image_settings', {
      method: 'PUT',
      body: JSON.stringify({stretch, black_point})
    });

  }

  async getCameras(): Promise<ConfigItems[]> {
    return this.request<ConfigItems[]>('/cameras', {
      method: 'GET'
    });
  }

  async getCamerasSchema(): Promise<Field[]> {
    return this.request<Field[]>('/cameras/schema', {
      method: 'GET'
    });


  }

  async setCameras(telescopeConfiguration : ConfigItems) : Promise<void> {
    await this.request<ConfigItems[]>('/cameras', {
      method: 'POST',
      body: JSON.stringify(telescopeConfiguration)
    });
  }

  async deleteCameras(telescopeConfiguration : ConfigItems) : Promise<void> {
    await this.request<ConfigItems[]>('/cameras', {
      method: 'DELETE',
      body: JSON.stringify(telescopeConfiguration)
    });
  }



  async getCurrentCamera(): Promise<ConfigItems> {
    return this.request<ConfigItems>('/cameras/current', {
      method: 'GET'
    });
  }


  async setCurrentCamera(camera: string): Promise<void> {
    await  this.request<ConfigItems>('/cameras/current', {
      method: 'PUT',
      body: JSON.stringify({camera})
    });

  }


  
  async getFilterWheels(): Promise<ConfigItems[]> {
    return this.request<ConfigItems[]>('/filterwheels', {
      method: 'GET'
    });
  }

  async getFilterWheelsSchema(): Promise<Field[]> {
    return this.request<Field[]>('/filterwheels/schema', {
      method: 'GET'
    });


  }

  async setFilterWheels(wheelConfiguration : ConfigItems) : Promise<void> {
    await this.request<ConfigItems[]>('/filterwheels', {
      method: 'POST',
      body: JSON.stringify(wheelConfiguration)
    });
  }

  async deleteFilterWheels(wheelConfiguration : ConfigItems) : Promise<void> {
    await this.request<ConfigItems[]>('/filterwheels', {
      method: 'DELETE',
      body: JSON.stringify(wheelConfiguration)
    });
  }

  async getCurrentFilterWheel(): Promise<ConfigItems> {
    return this.request<ConfigItems>('/filterwheels/current', {
      method: 'GET'
    });
  }


  async setCurrentFilterWheel(wheel: string): Promise<void> {
    this.request<ConfigItems>('/filterwheels/current', {
      method: 'PUT',
      body: JSON.stringify({wheel})
    });

  }

  async getIsPlanRunning(): Promise<boolean> {
    return this.request<boolean>('/observation/is_running', {
      method: 'GET',
    });
  }


  async stopPlan(): Promise<boolean> {
    return this.request<boolean>('/observation/stop', {
      method: 'POST',
       body: ''
    });
  }


  async getPlanHistory(): Promise<PlansHistory> {
    return this.request<PlansHistory>(`/observation/history`, {
      method: 'GET',
    });
  }

  async getNight(): Promise<NightReport> {
    return this.request<NightReport>('/observation/night', {
      method: 'GET',
    });
  }

  async getSavedPlans(): Promise<SavedPlan[]> {
    return this.request<SavedPlan[]>('/plans', { method: 'GET' });
  }

  /** Ajoute le plan, ou remplace celui du même nom. */
  async savePlan(plan: SavedPlan): Promise<SavedPlan[]> {
    return this.request<SavedPlan[]>('/plans', { method: 'PUT', body: JSON.stringify(plan) });
  }

  async deleteSavedPlan(name: string): Promise<SavedPlan[]> {
    return this.request<SavedPlan[]>(`/plans?name=${encodeURIComponent(name)}`, { method: 'DELETE' });
  }

  async getDarkForCamera(camera: string): Promise<DarkLibraryType[]> {
    return this.request<DarkLibraryType[]>(`/dark/${camera}`, {
      method: 'GET',
    });
  }

    async stopDarkProcessing(): Promise<boolean> {
    return this.request<boolean>(`/dark/stop`, {
      method: 'POST',

    });
  }

  async deleteDark(camera:string, id: string) : Promise<DarkLibraryProcessType[]> {
      return this.request<DarkLibraryProcessType[]>(`/dark/${camera}/${id}`, {
        method: 'DELETE',
      });
  }

  async setNewDarkForCamera(camera: string, newDark:DarkLibraryType[]): Promise<boolean> {

    return this.request<boolean>(`/dark/${camera}`, {
      method: 'PUT',
      body: JSON.stringify(newDark)
    });
  }


    async getDarkProcessing(): Promise<DarkLibraryProcessType[]> {
      return this.request<DarkLibraryProcessType[]>("/dark/current_process", {
        method: 'GET',
      });
  }

  async getIsConnected(): Promise<Record<string, boolean>> {
    return this.request<Record<string, boolean>>('/status/is_connected', {
      method: 'GET',
    });
  }

  async getHardwareName(): Promise<Record<string, string>> {
    return this.request<Record<string, string>>('/status/connected_hardware', {
      method: 'GET',
    });
  }

  async connectHardWare(): Promise<Record<string, boolean>> {
    return this.request<Record<string, boolean>>('/status/connect_hardware', {
      method: 'POST',
    });
  }

  async setUtcDate(date: string): Promise<Record<string, string>> {
    return this.request<Record<string, string>>('/status/set_telescope_date', {
      method: 'POST',
      body: JSON.stringify({date})
    });
  }


  async getMaxFocuser(): Promise<number> {
    return this.request<number>('/focuser/max', {
      method: 'GET',
    });
  }

  
  async getFocuserPosition(): Promise<number> {
    return this.request<number>('/focuser/', {
      method: 'GET',
    });
  }

  async getFhwm(): Promise<FhwmType> {
    return this.request<FhwmType>('/observation/fwhm', {
      method: 'GET',
    });
  }

  async setFocuserPosition(position: number): Promise<number> {
    return this.request<number>(`/focuser/${position}`, {
      method: 'POST',
    });
  }

  async focuserHalt(): Promise<void> {
    this.request<void>(`/focuser/stop`, {
      method: 'POST',
    });
  }


  async getFocus(): Promise<FwhmResults> {
    return this.request<FwhmResults>(`/focuser/lastfocus`, {
      method: 'GET',
    });
  }

  async startAutoFocus(): Promise<void> {
    this.request<void>(`/focuser/autofocus`, {
      method: 'PUT',
    });
  }


  async getPolarStatus(): Promise<PolarStatus> {
    return this.request<PolarStatus>('/polar', { method: 'GET' });
  }

  async startPolar(exposure: number): Promise<PolarStatus> {
    return this.request<PolarStatus>('/polar/start', { method: 'POST', body: JSON.stringify({ exposure }) });
  }

  // Fléchées : passées telles quelles à un gestionnaire d'action.
  measurePolar = () => this.request<PolarStatus>('/polar/measure', { method: 'POST' });

  stopPolar = () => this.request<PolarStatus>('/polar/stop', { method: 'POST' });

  getGotoStatus = () => this.request<GotoStatus>('/goto', { method: 'GET' });

  searchGoto = (query: string) =>
    this.request<GotoSearchResult[]>(`/goto/search?q=${encodeURIComponent(query)}`, { method: 'GET' });

  startGoto = (target: GotoTarget, solve: boolean) =>
    this.request<GotoStatus>('/goto/start', { method: 'POST', body: JSON.stringify({ ...target, solve }) });

  stopGoto = () => this.request<GotoStatus>('/goto/stop', { method: 'POST' });

  moveMount = (direction: JogDirection, speed: number) =>
    this.request<{ moving: JogDirection | null }>('/goto/move', { method: 'POST', body: JSON.stringify({ direction, speed }) });

  stopMove = () => this.request<{ moving: null }>('/goto/move/stop', { method: 'POST' });

  getMoveRates = () => this.request<{ rates: string[]; default: number }>('/goto/move/rates', { method: 'GET' });

  /** Pose de contrôle (secondes entières), renvoyée en image. */
  async capture(exposition: number): Promise<Blob> {
    const response = await fetch(this.getFullUrl('/observation/capture'), {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ exposition }),
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.blob();
  }

  async getOperationStatus(): Promise<number> {
    return this.request<number>('/status/operation_status',
      {method:"GET"}
    )
  }
  // Exemple pour un GET générique
  async getSomething<T>(endpoint: string): Promise<T> {
    return this.request<T>(endpoint, {
      method: 'GET',
    });
  }
}

// Instance globale
export const apiService = new ApiService();
