# Support INDI et page de configuration du pilote

## Intention

EasyAstro pilote aujourd'hui le matériel via ASCOM Alpaca (ou un simulateur
interne). Il doit pouvoir piloter le même matériel via INDI, et l'utilisateur
doit choisir le pilote (et ses paramètres) depuis l'interface web, sans
éditer de fichier.

## Objectifs

- `IndiTelescope` implémente toute l'interface `TelescopeInterface`
  (`back/models/telescope_interface.py`), plus les méthodes appelées hors
  interface : `set_cooler`, `set_fast_read_out`.
- Client INDI en Python pur (XML sur TCP, protocole 1.7) : aucune
  compilation, fonctionne sous Windows contre un `indiserver` distant.
- Pilote choisi dans la configuration : `simulator`, `alpaca` ou `indi`, avec
  hôte/port et (INDI) le nom de chaque appareil. L'hôte/port Alpaca devient
  configurable (aujourd'hui figé à `localhost:11111`).
- Page front « Pilote » : choix du pilote, paramètres, liste des appareils
  INDI lus sur le serveur, bouton « Tester la connexion », enregistrement.
- Changement de pilote pris en compte sans redémarrer le back, refusé pendant
  une observation en cours.

## Non-objectifs

- Pilote ASCOM natif (COM) : hors sujet.
- Guidage, coupole, rotateur, météo INDI.
- Refonte de l'interface `TelescopeInterface` ou du code Alpaca existant
  au-delà de l'hôte/port configurable.

## Contraintes

- Python 3.13 (venv de l'utilisateur, Windows). Pas de nouvelle dépendance
  d'exécution : `xml.etree` (stdlib), `astropy` et `numpy` déjà présents.
- Unités INDI : RA en heures, DEC en degrés, longitude 0–360 Est ;
  `FILTER_SLOT` commence à 1 (Alpaca à 0, la config garde l'index 0).
- Image : la caméra envoie un BLOB `.fits` (éventuellement `.fits.z`, zlib) ;
  `camera_capture` renvoie un objet avec `.data` (ndarray H×W), `.width`,
  `.height`, comme `ImageData` d'Alpaca, et renseigne
  `telescope_state.last_picture`.

## Approches envisagées

1. **pyindi-client** (ébauche existante) : binding C++ de libindi ; doit être
   compilé, quasi impossible sous Windows. Écarté.
2. **Bibliothèque Python pure tierce** (indipyclient…) : évite d'écrire le
   protocole, mais ajoute une dépendance asynchrone dont la maintenance n'est
   pas vérifiée, dans une base synchrone.
3. **Client XML minimal maison** (retenu, validé par l'utilisateur) : un fil
   de lecture qui tient l'état des propriétés, des méthodes bloquantes avec
   délai (`set_number`, `set_switch`, `wait_state`, `wait_blob`). ~300 lignes,
   testable contre les simulateurs INDI installés localement.

## Conception

### Back

- `services/drivers/indi_client.py` : `IndiClient(host, port)` —
  connexion TCP, envoi de `getProperties`, lecture XML incrémentale
  (`XMLPullParser` sur un flux enveloppé), stockage `devices[dev][prop]`
  (type, état, éléments), `enableBLOB Also` sur la caméra, décodage base64 et
  zlib des BLOB. API : `devices()`, `interfaces(dev)` (bitmask de
  `DRIVER_INFO.DRIVER_INTERFACE`), `connect_device`, `get`, `set_number`,
  `set_switch`, `set_text`, `wait_idle(prop, timeout)`, `wait_blob(timeout)`.
- `services/interfaces/indi.py` : `IndiTelescope(TelescopeInterface)`
  qui traduit chaque méthode en propriétés standard INDI :
  monture `EQUATORIAL_EOD_COORD` + `ON_COORD_SET` (SLEW/SYNC),
  `TELESCOPE_TRACK_STATE`, `TELESCOPE_TRACK_RATE`, `TELESCOPE_PARK`,
  `GEOGRAPHIC_COORD`, `TIME_UTC` ; caméra `CCD_EXPOSURE`, `CCD_FRAME_TYPE`,
  `CCD_BINNING`, `CCD_GAIN` ou `CCD_CONTROLS.Gain`, `CCD_TEMPERATURE`,
  `CCD_COOLER`, `CCD_CFA`, `UPLOAD_MODE=UPLOAD_CLIENT`, BLOB `CCD1` ;
  focuser `ABS_FOCUS_POSITION`, `FOCUS_MAX`, `FOCUS_ABORT_MOTION` ;
  roue `FILTER_SLOT`. Erreurs journalisées et valeurs de retour identiques à
  `AlpacaTelescope` (False/None plutôt qu'exception).
- `services/telescope_interface.py` : `telescope_interface` devient un
  mandataire qui délègue à l'implémentation courante ; `switch_driver()`
  la remplace (déconnexion de l'ancienne, connexion de la nouvelle).
  Les modules qui importent `telescope_interface` n'ont rien à changer.
- Configuration `config/driver.json` :
  `{"driver": "alpaca", "alpaca": {"host","port"}, "indi": {"host","port",
  "telescope","camera","focuser","filterwheel"}}`. Absent : `simulator` si
  `mode_simulator` vaut vrai dans la config globale, sinon `alpaca`.
- Routes `routes/driver.py` : `GET /driver`, `POST /driver` (valide,
  enregistre, bascule ; 409 si observation en cours), `GET
  /driver/indi/devices?host&port` (appareils classés par type), `POST
  /driver/test` (connexion de chaque appareil, statut par appareil).

### Front

- `front/src/config/driver.tsx` (route `tools/driver`, lien dans le menu
  Outils) : sélecteur de pilote ; champs Alpaca ou INDI selon le choix ;
  pour INDI, bouton « Lire les appareils » qui remplit quatre listes
  déroulantes ; « Tester la connexion » affiche le statut par appareil ;
  « Enregistrer ».

### Tests

- `back/tests/` (pytest, dépendance de développement) :
  analyse XML et BLOB sur fragments enregistrés ; tests d'intégration contre
  `indiserver` + `indi_simulator_telescope/ccd/focus/wheel` (sautés si
  `indiserver` est absent) : connexion, pointage, synchro, suivi, focuser,
  filtre, capture → FITS ; mandataire et bascule de pilote ; routes `/driver`.
- Front : `tsc -b` et `eslint` passent ; vérification manuelle de la page.

## Laissé au constructeur

Délais d'attente par défaut, découpage interne du client, libellés exacts.
