# Assistant de mise en station (alignement polaire)

## Intention

Aider à aligner l'axe horaire d'une monture équatoriale sur le pôle céleste,
sans viseur polaire et sans voir la Polaire : la caméra mesure l'erreur, puis
l'interface guide le réglage des vis en direct.

Aucune monture équatoriale n'est disponible pour l'essayer : la fonction est
**expérimentale** tant qu'un utilisateur ne l'a pas validée.

## Non-objectifs

- Monture sans GoTo (rotation à la main) : la résolution d'image a besoin d'une
  position approchée.
- Monture AltAz : refusée.
- Guidage, mesure par dérive, correction motorisée de l'axe.

## Principe

1. Trois photos résolues, en tournant seulement autour de l'axe horaire. Les trois
   directions, exprimées dans le repère du sol, sont sur un cercle dont le centre
   est l'axe réel. Le suivi entre les photos ne gêne pas : il tourne autour du même axe.
2. L'écart entre cet axe et le pôle donne l'erreur en hauteur et en azimut.
3. Pendant le réglage, la monture suit la dernière position. Chaque photo donne le
   déplacement du tube, donc la rotation des vis, donc le nouvel axe.

Vérification préalable avec les simulateurs INDI 2.2.6 (2026-12-17) :

| Défaut injecté | Défaut mesuré |
|---|---|
| aucun | 0,02′ |
| azimut 60′ | 59,98′ (sur le ciel) |
| hauteur 40′ | 39,95′ |

Assistant complet, avec le réglage en direct (même jour, sans réfraction) :

| Étape | Attendu | Affiché |
|---|---|---|
| Mesure, azimut 40′ et hauteur 25′ sur le ciel | 47,17′ au total | 47,17′ |
| Vis ramenées à zéro depuis 47,2′ | 0′ | 0,86′ |
| Vis ramenées à zéro depuis 23,6′ | 0′ | 0,22′ |

L'écart du réglage est divisé par 4 quand le défaut est divisé par 2 : il vient des
formules au premier ordre du simulateur. La mesure de contrôle repart de zéro.

Deux particularités du simulateur :

- Il n'a pas d'atmosphère, alors que l'application corrige la réfraction. Une monture
  simulée parfaite affiche donc environ 1,7′ d'erreur en hauteur.
- `MM_MA` déplace l'axe sans la rotation que produit une vraie vis d'azimut, qui tourne
  autour de la verticale. Pour la simuler, il faut aussi changer `MM_IH`.

Une erreur d'horloge de 1 min change la mesure de moins de 0,3′ (défaut de 20′ et 30′) :
elle fait tourner le ciel autour du pôle, dont l'axe est tout proche.

## Approches envisagées

1. **Trois photos** (retenue) : marche sans voir le pôle et chiffre l'erreur.
2. Position de la Polaire dans le viseur : simple, mais exige un nord dégagé.
3. Dérive d'une étoile : précise, mais longue et à répéter.

## Comportement

- **Positions :** choisies dans le ciel dégagé du site (masque d'azimut, hauteur
  d'au moins 25°), d'un seul côté du méridien, sur 60° si possible et 30° au minimum.
  De préférence à l'ouest, où le suivi éloigne la monture du méridien. On termine près
  du méridien, là où les deux vis font bouger l'image.
- **Même déclinaison, vue de la monture :** le pointage se fait dans ses propres
  coordonnées. Convertir trois cibles J2000 ferait bouger l'axe de déclinaison de
  quelques minutes d'arc et fausserait la mesure.
- **Pas de synchronisation** entre les photos, pour la même raison.
- **Réfraction :** prise en compte. L'axe est comparé au pôle vrai.
- **Contrôles :** au moins 10° parcourus entre la première et la dernière photo,
  pas de changement de côté de pilier, erreur totale inférieure à 10°.
- **Réglage :** limité à 30 min, puis suivi coupé. « Mesurer à nouveau » relance
  les trois photos pour confirmer le résultat.
- **Image non résolue :** trois essais par position pendant la mesure ; pendant le
  réglage, la dernière valeur reste affichée avec un avertissement.

## Conception

- `back/services/polar_math.py` : calcul pur (repère local, axe, réglage, positions).
- `back/services/polar_alignment.py` : automate, dans `telescope_state.scheduler`
  comme l'autofocus ; un plan, un autofocus ou un changement de pilote est donc refusé
  pendant l'assistant.
- `back/routes/polar.py` : `GET /polar`, `POST /polar/start`, `/measure`, `/stop`.
- `slew_to_mount_coordinates` dans `TelescopeInterface` : pointage sans conversion.
- `BasicAutomate.slew_to_target` active le suivi avant de pointer : l'assistant ou le
  retournement au méridien ont pu le couper, et une monture ASCOM refuse alors de pointer.
- `front/src/polar/polar-page.tsx` : page `tools/polar`, qui lit l'état chaque seconde.

## Risques restants

- Les modèles de pointage internes de certaines montures peuvent déplacer aussi la
  déclinaison. Trois photos ne permettent pas de le voir ; la mesure de contrôle, si.
- Flexions, jeu des vis et blocage de la monture pendant le serrage : non simulés.
