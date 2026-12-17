# Retournement au méridien

## Intention

Sur une monture équatoriale allemande, le tube et le contrepoids doivent changer
de côté quand la cible passe le méridien. Aujourd'hui, EasyAstro pointe la cible
puis enchaîne les poses sans surveiller ce passage. Selon la monture et ses
limites, la série peut s'arrêter, dériver, ou le tube peut toucher le trépied.

L'application doit faire elle-même ce retournement pendant un plan, sans perdre
l'empilement en cours.

Il n'y a pas de monture équatoriale disponible pour l'essayer : la fonction sera
annoncée comme **expérimentale** tant qu'un utilisateur ne l'aura pas validée.

## Objectifs

- Aucune pose ne chevauche le méridien ; le suivi est coupé pendant l'attente.
- Après le méridien : nouveau pointage, contrôle du changement de côté,
  recentrage par plate solving, reprise dans la même pile.
- En cas d'échec répété : suivi coupé et passage à la cible suivante.
- Même comportement avec INDI et Alpaca.
- Fonction désactivée par défaut : sans la case cochée, l'exécution d'un plan
  ne change pas, à l'exception de la correction du pointage INDI (voir plus bas).

## Non-objectifs

- Autofocus après le retournement.
- Guidage.
- Passage sous le pôle des cibles circumpolaires (culmination inférieure).
- Détection automatique du type de monture.
- Retournement pendant l'autofocus lancé depuis la page Outils.

## Ce qui a été vérifié (2026-12-16)

| Point | Résultat |
|---|---|
| Suivi au-delà du méridien, `indi_simulator_telescope` 2.2.6 | Le côté de pilier ne change pas (ouest) |
| Même pointage relancé après le méridien | Le côté change (ouest → est) |
| `TELESCOPE_PIER_SIDE` | Publié par le simulateur, en lecture seule |
| Empilement d'images tournées de 180° (champ synthétique) | 3 sur 3 recalées avec seiza, 3 sur 3 avec le stacker Python |

| Plan complet avec monture et caméra INDI simulées, résolution et pile seiza | 32 poses de 10 s sur 32 empilées, aucune rejetée ; côté ouest → est ; image tournée de 180,0° |

Reste **à vérifier** : le comportement d'une vraie monture.

## Approches envisagées

1. **L'application surveille le méridien** (retenue, validée par l'utilisateur).
   Fonctionne avec les deux pilotes et garde la même pile, au prix de plus de
   logique dans l'exécution du plan.
2. **Laisser faire la monture.** Presque rien à coder, mais le comportement
   dépend du modèle et le mouvement peut survenir en pleine pose.
3. **Couper la série en deux dans le plan.** Simple, mais produit deux piles et
   devient faux dès que le plan prend du retard.

## Comportement

### Réglages, par télescope

Deux champs dans `back/models/telescopeschema.json` :

| Champ | Type | Défaut | Rôle |
|---|---|---|---|
| `meridian_flip` | BOOL | `false` | Active la fonction (monture équatoriale allemande, expérimental) |
| `meridian_delay` | INT | `5` | Minutes d'attente après le méridien avant de repointer |

Les télescopes déjà enregistrés n'ont pas ces champs : les lire avec leur valeur
par défaut. Le délai est ramené entre 0 et 60. Si `altaz` est coché, la fonction
reste inactive, même avec `meridian_flip`.

### Angle horaire

L'angle horaire (AH) est négatif avant le méridien et positif après. Il est
calculé à partir de l'heure UTC du PC, de la longitude du site (positive à l'est)
et de l'ascension droite convertie à la date par `j2000_to_date`. Il est ramené
entre −12 h et +12 h.

Utiliser une formule de temps sidéral moyen, sans `Time.sidereal_time` d'astropy,
qui peut chercher à télécharger des tables : l'application doit marcher sans
Internet sur le terrain.

### Décision

Elle est prise avant chaque pointage et avant chaque pose. « Pointée avant »
signifie que le dernier pointage de cette cible a **commencé** avec AH < 0.

| Situation | AH | Action |
|---|---|---|
| Cible pas encore pointée | entre −`besoin` et `délai` | Attendre |
| Cible pas encore pointée | ailleurs | Pointer |
| Pointée avant | inférieur à −`besoin` | Poser |
| Pointée avant | entre −`besoin` et `délai` | Attendre |
| Pointée avant | supérieur ou égal à `délai` | Retourner |
| Pointée après | quelconque | Poser |

`besoin` est le temps à garder avant le méridien :

- avant une pose : durée de la pose + 30 s de lecture ;
- avant un pointage : durée de la pose + 3 min ;
- avant un autofocus du plan : 15 min.

Un repointage demandé en cours de série (`has_to_slew`, après des images
refusées) passe par la même décision.

### Attente

- Couper le suivi, puis afficher `waiting for meridian (hh:mm)`, où l'heure est
  celle du repointage prévu.
- Vérifier chaque seconde la demande d'arrêt et l'heure de la cible suivante. Si
  cette heure arrive, terminer la série comme aujourd'hui.
- Si la coupure du suivi échoue, le journaliser et poursuivre l'attente.

### Retournement

1. Afficher `meridian flip`.
2. Réactiver le suivi : une monture ASCOM refuse un pointage si le suivi est coupé.
3. Appeler `slew_to_target`, qui pointe, résout l'image et recentre.
4. Contrôler le changement de côté :
   - si le côté de pilier est connu avant et après, il doit avoir changé ;
   - sinon, l'orientation donnée par le plate solving doit avoir tourné de
     180° ± 20°, en tenant compte du passage 360° → 0°.
5. Reprendre les poses dans le même stacker, avec le même dossier et le même
   compteur d'images.

Le côté et l'orientation de référence sont relevés après chaque pointage réussi
commencé avant le méridien.

### Échecs

- **Le pointage ou le plate solving échoue** (nuages, par exemple) : traitement
  existant des échecs de pointage. Cela ne compte pas comme un retournement raté,
  sauf si la monture annonce un côté de pilier et que celui-ci n'a pas changé.
- **Le pointage réussit mais le côté n'a pas changé :** couper le suivi, attendre
  5 min, recommencer. Au troisième essai raté, laisser le suivi coupé, afficher
  `meridian flip failed`, fermer proprement l'observation et passer à la suite.
- **Séries suivantes de la même cible** (mêmes `ra` et `dec`) : ignorées après un
  échec définitif, sinon la monture reviendrait dans la même position à risque.

Si une cible a plusieurs séries consécutives, l'état (pointée avant, côté,
orientation) est conservé de l'une à l'autre.

### Suivi entre les cibles

Avec la fonction active, le suivi est aussi coupé pendant l'attente de l'heure
d'une cible et à la fin normale du plan. Sinon, la monture continuerait de suivre
la dernière cible au-delà du méridien. Le suivi est réactivé avant tout pointage.

Ce point **s'ajoute** au comportement validé dans la discussion. Un arrêt demandé
par l'utilisateur garde le comportement actuel.

## Conception

### Back

- **`back/services/meridian.py`** (nouveau) : calcul de l'AH, décision du tableau
  ci-dessus et contrôle du changement de côté, en fonctions pures qui reçoivent
  l'heure en paramètre. Un petit objet garde l'état de la cible.
- **`back/models/telescope_interface.py`** : deux méthodes non abstraites, pour ne
  pas casser les implémentations existantes.
  - `get_pier_side()` renvoie `"east"`, `"west"` ou `None` (inconnu, par défaut).
  - `telescope_stop_tracking()` renvoie un booléen (`False` par défaut).
- **`back/services/interfaces/indi.py`** : lit `TELESCOPE_PIER_SIDE`
  (`PIER_EAST`, `PIER_WEST` ; aucun actif → `None`) et coupe le suivi avec
  `TELESCOPE_TRACK_STATE.TRACK_OFF`.
- **`back/services/interfaces/alpaca.py`** : lit `sideofpier` (0 → est,
  1 → ouest, −1, erreur ou valeur absente → `None`) et coupe le suivi avec
  `set_tracking(False)`.
- **`back/services/interfaces/simulator.py`** : `telescope_stop_tracking` renvoie
  `True`. Le côté reste inconnu. Ce simulateur rejoue des images fixes et ne peut
  donc pas valider un retournement.
- **`back/models/basic_automate.py`** : `slew_to_target` garde l'orientation de la
  dernière résolution réussie. Sa valeur de retour ne change pas.
- **`back/services/scheduler.py`** : applique la décision avant l'autofocus, le
  pointage et chaque pose. La logique de retournement va dans des méthodes
  séparées, pas dans la boucle.

La fonction reste active avec `mode_debug`, qui ne supprime que l'attente de
l'heure des cibles.

### Correction du pointage INDI

`IndiTelescope._goto` considère le pointage terminé dès que la monture annonce une
position proche de la cible. Lors d'un retournement, elle en est déjà proche au
départ : une mise à jour périodique suffirait à conclure avant le mouvement. Le
défaut a été reproduit avec un serveur INDI scripté ; il ne s'est pas manifesté
avec le simulateur officiel, car il dépend de l'instant de cette mise à jour.

Nouvelle règle, si la monture est **déjà proche de la cible** à l'envoi :

- attendre jusqu'à 5 s que le pilote passe en `Busy` ;
- s'il y passe, attendre la fin du mouvement ;
- sinon, considérer le pointage comme terminé (il n'y avait rien à faire).

Cette correction s'applique même sans `meridian_flip` : le recentrage après plate
solving est exposé au même défaut. Elle peut ajouter jusqu'à 5 s par recentrage
avec un pilote qui n'annonce pas `Busy`.

### Front

- **Réglages :** le formulaire du télescope est construit depuis le schéma. Vérifier
  que les deux champs s'affichent et s'enregistrent.
- **Frise (`front/components/plan/night-timeline.tsx`) :** un trait vertical à
  l'heure du méridien, dans le bloc de chaque cible qui le franchit, si la fonction
  est active pour le télescope sélectionné. L'heure vient de `item.meridian`,
  convertie en heure continue par `toNightHour`.
- **Ligne de détail :** ajouter « Retournement vers 23:12 » pour le bloc actif, où
  l'heure est celle du méridien plus le délai.
- **Traductions :** `front/i18n/locales/fr.json` et `en.json`.
- **Durée du plan :** inchangée. L'attente n'est pas ajoutée à la frise ; si une
  autre cible suit, les dernières poses seront perdues.
- **Page du plan en cours :** elle affiche déjà les messages de statut.

### README

Ajouter la fonction à la liste, avec la mention « expérimental, testé seulement
avec le simulateur INDI ».

## Tests

**Unitaires (pytest), avec une heure injectée :**

- AH : cas connus, passage 24 h → 0 h, longitudes est et ouest.
- Décision : chaque ligne du tableau, valeurs limites, délai à 0.
- Contrôle du côté : changé, inchangé, inconnu avec repli sur l'orientation,
  angles de part et d'autre de 0°.
- Exécution du plan avec une fausse monture :
  - pas de pose à cheval sur le méridien, un seul stacker, compteur conservé ;
  - suivi coupé puis réactivé avant le pointage ;
  - trois échecs, puis passage à la cible suivante et séries de la même cible
    ignorées ;
  - échec de plate solving non compté comme retournement raté ;
  - arrêt pendant l'attente pris en compte en moins de 2 s ;
  - heure de la cible suivante atteinte pendant l'attente ;
  - fonction désactivée ou `altaz` coché : mêmes appels qu'aujourd'hui.

**Intégration avec les simulateurs INDI** (sautés si INDI est absent) :

- Pointer une cible 20 s avant le méridien, attendre son passage, repointer :
  `get_pier_side()` doit changer et `slew_to_target` ne doit rendre la main
  qu'une fois la monture arrêtée.
- Couper puis réactiver le suivi.
- Relever si l'orientation de l'image simulée change après le retournement, et
  noter le résultat dans ce document (fait : elle tourne de 180°).

**Front :** `npm run build` et `npm run lint`, puis contrôle visuel de la frise.

## Risques restants

- Certaines montures ne se retournent que plus loin après le méridien, ou selon un
  réglage de leur pilote. Le délai réglable et les trois essais en couvrent une
  partie.
- Une heure, une longitude ou une date fausse décale le méridien calculé : 1 min
  d'erreur d'horloge décale le retournement de 1 min.
- Couper le suivi évite d'avancer vers le trépied, mais ne remplace pas les limites
  de sécurité de la monture. Le README doit le dire.

## Laissé au constructeur

Noms internes, découpage des méthodes, libellés exacts de l'interface et style du
trait sur la frise.
