# Syndicat Durance Luberon — télérélevé pour Home Assistant

Intégration personnalisée Home Assistant (compatible HACS) qui récupère les
**télérélevés journaliers** de votre compteur d'eau sur le portail abonnés
[espace-personnel.duranceluberon.fr](https://espace-personnel.duranceluberon.fr/public/connexion)
et les expose sous forme de capteurs et de compteurs.

> ⚠️ Intégration non officielle. Elle utilise l'API interne du portail
> (JVS-Mairistem « Pôle OMEGA »), qui n'est ni documentée ni garantie : elle
> peut changer ou être restreinte à tout moment. Utilisez-la avec votre propre
> compte et à une fréquence raisonnable.

## Capteurs créés

Pour chaque contrat configuré, l'intégration crée un appareil
`Télérélevé <n° de contrat>` avec cinq capteurs :

| Capteur | Description | Unité | `state_class` |
| --- | --- | --- | --- |
| **Index compteur** | Dernier index total du compteur (`ni` du portail, converti en m³) : consommation cumulée du compteur depuis sa pose. Attributs : `date_releve`, `numero_serie` | m³ | `total_increasing` |
| **Consommation du jour** | Consommation du dernier jour relevé (`l` du portail, en litres). Attributs : `date_releve`, `estime`, `numero_serie` | L | `measurement` |
| **Consommation du mois** | Somme des consommations journalières du mois calendaire en cours (`l` du portail). Attributs : `mois` (`AAAA-MM`), `jours` (nombre de jours comptés), `last_reset` (1er du mois) | L | `total` |
| **Consommation de l'année** | Somme des consommations journalières de l'année civile en cours (`l` du portail). Attributs : `annee`, `jours`, `last_reset` (1er janvier) | L | `total` |
| **Compteur total** | Index total du compteur (`ni` du portail, en litres) : consommation totale réelle du compteur, reprise telle quelle sans addition | L | `total_increasing` |

### Fonctionnement des compteurs

- **`ni` est l'index total du compteur** : sa consommation cumulée depuis la
  pose, en litres (par exemple `ni = 42 148` → **42,148 m³**). C'est cette
  valeur qui alimente l'« Index compteur » (en m³) et le « Compteur total »
  (en litres). Le compteur total n'est donc pas une somme calculée par
  l'intégration : il reflète exactement le compteur du réseau.
- **`l` est la consommation du jour**, en litres. Le portail la publie avec
  **un jour de décalage** : l'index le plus récent peut être en avance d'un jour
  sur la dernière consommation journalière disponible.
- **Consommation du mois** et **Consommation de l'année** additionnent les `l`
  du mois calendaire / de l'année civile en cours, à partir des relevés du
  portail (sans estimation par différence d'index). Elles repartent de 0 au
  début du mois / de l'année ; ce sont des compteurs `total` dont l'attribut
  `last_reset` marque le début de la période, si bien que Home Assistant gère
  correctement ces remises à zéro (et les éventuelles corrections à la baisse
  du portail) dans ses statistiques. Le mois et l'année en cours sont exacts
  dès le premier démarrage grâce à l'historique chargé depuis le 1er janvier.
- **Historique en mémoire** : au démarrage (et au changement d'année),
  l'intégration charge l'année en cours par tranches, puis chaque
  rafraîchissement ne relit que les **14 derniers jours** (nouveaux relevés et
  corrections éventuelles ; la fenêtre s'étend après une panne). Aucun état
  n'est stocké dans `.storage` : après un redémarrage, l'historique de l'année
  est simplement rechargé depuis le portail.
- Les jours sans relevé (`add: true`, lignes futures du portail) sont ignorés.
  Une consommation estimée par le portail est signalée par l'attribut
  `estime: true` et reste comptée dans les totaux.

## Vues journalière, mensuelle et annuelle

### Tableau de bord Énergie (recommandé)

L'entité **Index compteur** (eau, m³, `total_increasing`) est directement
compatible avec la section **Eau** du tableau de bord Énergie de Home
Assistant :

1. **Paramètres → Tableaux de bord → Énergie**.
2. Dans **Consommation d'eau**, cliquez sur **Ajouter une source**, puis
   choisissez `Index compteur` (ou `Compteur total` en litres, mais pas les
   deux : cela compterait deux fois la même eau).
3. Le tableau de bord Énergie affiche alors les graphiques par jour, semaine,
   mois et année (barres par heure, par jour ou par mois), avec un coût
   facultatif.

Le tableau de bord Énergie s'appuie sur les statistiques à long terme de Home
Assistant : son historique se construit à partir de l'installation de
l'intégration. Les capteurs **Consommation du mois** et **Consommation de
l'année** donnent immédiatement les totaux en cours (y compris les jours
antérieurs à l'installation, depuis le 1er janvier).

### Exemple de vue Lovelace

À coller dans une carte **YAML manuel** d'un tableau de bord (remplacez
`sensor.teleleve_xxxx_...` par les identifiants de vos entités). La première
carte affiche les consommations en cours ; les deux suivantes tracent les
consommations journalières et mensuelles à partir des statistiques de
l'« Index compteur » :

```yaml
type: vertical-stack
cards:
  - type: entities
    title: Consommation d'eau
    entities:
      - entity: sensor.teleleve_xxxx_consommation_du_jour
        name: Dernier jour relevé
      - entity: sensor.teleleve_xxxx_consommation_du_mois
        name: Mois en cours
      - entity: sensor.teleleve_xxxx_consommation_de_l_annee
        name: Année en cours
      - entity: sensor.teleleve_xxxx_index_compteur
        name: Index compteur
  - type: statistics-graph
    title: Consommation journalière (30 jours)
    chart_type: bar
    period: day
    days_to_show: 30
    stat_types:
      - change
    entities:
      - sensor.teleleve_xxxx_index_compteur
  - type: statistics-graph
    title: Consommation mensuelle (12 mois)
    chart_type: bar
    period: month
    days_to_show: 365
    stat_types:
      - change
    entities:
      - sensor.teleleve_xxxx_index_compteur
```

## Installation

### Via HACS (dépôt personnalisé)

1. Dans HACS, ouvrez le menu ⋮ puis **Dépôts personnalisés**.
2. Ajoutez l'URL de ce dépôt GitHub, catégorie **Integration**.
3. Recherchez « Syndicat Durance Luberon (télérélevé) », installez l'intégration
   puis redémarrez Home Assistant.

### Installation manuelle

Copiez le dossier `custom_components/duranceluberon` dans le dossier
`custom_components` de votre configuration Home Assistant, puis redémarrez.

## Configuration

1. **Paramètres → Appareils et services → Ajouter une intégration**.
2. Recherchez **Syndicat Durance Luberon (télérélevé)**.
3. Saisissez l'adresse e-mail et le mot de passe de votre espace personnel.
4. Si plusieurs contrats sont liés au compte, choisissez le contrat à suivre.

La connexion est vérifiée immédiatement auprès du portail.

### Options

| Option | Défaut | Plage | Rôle |
| --- | --- | --- | --- |
| Intervalle de rafraîchissement | 6 h | 1–24 h | Fréquence de consultation du portail |

Les options sont accessibles via **Configurer** sur la carte de l'intégration.
Toute modification recharge l'intégration.

## Limites connues

- **Double authentification (MFA)** : si le portail demande un code à 6 chiffres
  à la connexion, l'intégration ne peut pas se connecter toute seule et
  l'indique dans le formulaire de configuration.
- **API non officielle** : les points d'entrée utilisés sont
  `POST /api/v1/iclients/signin`, `GET /api/v1/iclients/contrat` et
  `GET /api/v1/iclients/teleindex2/{contrat}/{debut}/{fin}`. Une mise à jour du
  portail peut nécessiter une adaptation.
- **Identifiants** : ils sont stockés dans le `.storage` de Home Assistant, comme
  pour toute intégration cloud. En cas de changement de mot de passe, Home
  Assistant propose automatiquement de saisir le nouveau (réauthentification).
- **Session** : l'intégration se reconnecte automatiquement si le portail
  invalide la session en cours.
- **Pas de relevé immédiat** : les données proviennent uniquement du
  télérélevé ; un compteur non télérelevé ou sans données récentes donnera des
  capteurs indisponibles ou figés.
- **Historique limité à l'année en cours** : les consommations mensuelle et
  annuelle sont recalculées depuis le 1er janvier (pas de récupération des
  années précédentes) ; le tableau de bord Énergie accumule son propre
  historique au fil du temps.

## Développement

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements_test.txt
.\.venv\Scripts\python.exe -m pytest
```

Les tests couvrent le client API (avec une fausse session HTTP et un faux
portail aiohttp local), la logique des compteurs (`counter.py`) et le cache des
relevés (`history.py`), sans nécessiter l'installation de Home Assistant.

### Structure

```
custom_components/duranceluberon/
  __init__.py       # chargement/déchargement de l'entrée de configuration
  api.py            # client JSON:API du portail (connexion, contrats, télérélevés)
  config_flow.py    # formulaire de configuration, réauthentification, options
  const.py          # constantes
  coordinator.py    # rafraîchissement périodique (charge l'année, relit 14 jours)
  counter.py        # logique pure des compteurs (index, jour, mois, année)
  history.py        # cache pur des relevés (année en cours + fenêtre récente)
  models.py         # modèles de données (Contract, DailyReading)
  sensor.py         # capteurs Index, Consommation du jour/du mois/de l'année, Total
  manifest.json
  strings.json
  translations/     # fr.json, en.json
tests/
  test_api.py       # client API avec fausse session
  test_api_http.py  # flux complet contre un faux portail aiohttp
  test_counter.py   # logique des compteurs
  test_history.py   # cache des relevés (année, fenêtre récente, pannes)
hacs.json
```

### Détails de l'API utilisée

Le portail est une application monopage qui appelle une API JSON:API sous
`https://espace-personnel.duranceluberon.fr/api` :

- `POST /v1/iclients/signin` avec
  `{"data":{"type":"POICL_Signin","id":"","attributes":{"login":"…","password":"…"}}}`.
  Comme le portail, chaque requête porte l'en-tête `Api-Id` (identifiant
  statique de l'application) et `Authorization` (valeur `JWT` avant connexion,
  puis jeton de session renvoyé par le portail, en clair). Le jeton est
  également stocké dans le cookie `Authorization` **encodé en pourcentage**
  par `js-cookie` côté portail (le portail réécrit ce cookie à partir de
  l'en-tête de réponse, avec un encodage différent de son propre `Set-Cookie`,
  par exemple `=` non encodé), puis renvoyé dans l'en-tête `Cookie` avec les
  autres cookies de session (`App-Id`, `Sso-Id`…) ; le cookie et l'en-tête
  sont tous deux nécessaires. Un code d'erreur `10300004`
  signale des identifiants refusés, `10300017` un compte dont l'adresse e-mail
  n'est pas encore validée, et une ressource `POICL_UserToken` une MFA requise.
- `GET /v1/iclients/contrat?include=pconso,pconso.pdessadr,redevable_actif,redevable_actif.personne&page[size]=100`
  pour lister les contrats (`POICL_Contrat`, attribut `numcontrat`).
- `GET /v1/iclients/teleindex2/{contrat_id}/{AAAAMMJJ}/{AAAAMMJJ}?option[sort]=asc&option[algorithm]=reverse`
  pour les télérélevés (`PORLV_Teleconso2` : `dateni`, `ni` index total du
  compteur en litres, `l` consommation du jour en litres, `add`,
  `estimated_consumption`, `numserie`…).

## Licence

MIT — voir [LICENSE](LICENSE).
