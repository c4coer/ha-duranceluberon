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
`Télérélevé <n° de contrat>` avec trois capteurs :

| Capteur | Description | Unité | `state_class` |
| --- | --- | --- | --- |
| **Index compteur** | Dernier index total du compteur (`ni` du portail, converti en m³) : consommation cumulée du compteur depuis sa pose. Attributs : `date_releve`, `numero_serie` | m³ | `total_increasing` |
| **Compteur journalier** | Consommation du dernier jour relevé (`l` du portail, en litres). Attributs : `date_releve`, `estime`, `numero_serie` | L | `measurement` |
| **Compteur total** | Index total du compteur (`ni` du portail, en litres) : consommation totale réelle du compteur, reprise telle quelle sans addition | L | `total_increasing` |

### Fonctionnement des compteurs

- **`ni` est l'index total du compteur** : sa consommation cumulée depuis la
  pose, en litres (par exemple `ni = 42 148` → **42,148 m³**). C'est cette
  valeur qui alimente l'« Index compteur » (en m³) et le « Compteur total »
  (en litres). Le compteur total n'est donc pas une somme calculée par
  l'intégration : il reflète exactement le compteur du réseau.
- **`l` est la consommation du jour**, en litres : c'est l'écart entre deux
  index consécutifs (`l` du 16 = `ni` du 17 − `ni` du 16). Le portail publie
  `l` avec **un jour de décalage** : l'index le plus récent (par exemple le 17)
  peut donc être en avance d'un jour sur la dernière consommation journalière
  disponible (le 16).
- À chaque rafraîchissement, l'intégration relit une **fenêtre glissante de
  30 jours** (pour couvrir le décalage de publication et un arrêt temporaire de
  Home Assistant). Aucun état n'est stocké dans `.storage` : le compteur total
  et l'index sont recalculés directement depuis les relevés du portail et
  résistent aux redémarrages.
- Les jours sans relevé (`add: true`, lignes futures du portail) sont ignorés.
  Une consommation estimée par le portail est signalée par l'attribut
  `estime: true`.

Si vous préférez laisser Home Assistant gérer les cycles (jour/semaine/mois),
vous pouvez utiliser l'entité **Index compteur** avec un `utility_meter` ou le
tableau de bord Énergie (Eau).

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

## Développement

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements_test.txt
.\.venv\Scripts\python.exe -m pytest
```

Les tests couvrent le client API (avec une fausse session HTTP et un faux
portail aiohttp local) et la logique des compteurs (`counter.py`), sans
nécessiter l'installation de Home Assistant.

### Structure

```
custom_components/duranceluberon/
  __init__.py       # chargement/déchargement de l'entrée de configuration
  api.py            # client JSON:API du portail (connexion, contrats, télérélevés)
  config_flow.py    # formulaire de configuration, réauthentification, options
  const.py          # constantes
  coordinator.py    # rafraîchissement périodique (fenêtre glissante de 30 jours)
  counter.py        # logique pure des compteurs (index total et consommation journalière)
  models.py         # modèles de données (Contract, DailyReading)
  sensor.py         # capteurs Index compteur, Compteur journalier, Compteur total
  manifest.json
  strings.json
  translations/     # fr.json, en.json
tests/
  test_api.py       # client API avec fausse session
  test_api_http.py  # flux complet contre un faux portail aiohttp
  test_counter.py   # logique des compteurs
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
  (comme le fait `js-cookie` / `encodeURI` côté portail) et renvoyé dans
  l'en-tête `Cookie` avec `App-Id` et `Sso-Id` ; les deux formes sont
  nécessaires. Un code d'erreur `10300004`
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
