# Modèle « Maison »

La vie du foyer modélisée en ArchiMate : des moteurs (santé, finances…), un objectif par moteur,
le résultat qui dira qu'il est atteint, le plan d'action qui le vise, et les capacités de la
maison que ce plan mobilise. La décision est l'[ADR 0091](../../adr/0091-modele-maison.md).

**Ce dossier ne contient que la structure.** Les vrais objectifs, les prénoms, les montants, les
échéances et la progression se saisissent dans EA, jamais ici. Un test
(`backend/tests/unit/test_modele_maison.py`) refuse tout chiffre dans un nom, une description ou
une propriété du jeu (identifiants, clés et liens compris), sauf `progress=0`, et fige chaque
fichier de ce dossier par son SHA-256 : toute modification passe par une mise à jour du test,
relue en revue.

> **Qui lit `Maison` ?** Tout compte du realm `ea`, LibreChat, Jarvis, le Portail et toute
> session Claude Code branchée sur `/mcp` : EA n'a pas de droit de lecture par paquet. Écrivez
> des intitulés que vous accepteriez de voir passer chez un modèle infonuagique.

| Fichier | Rôle | Où l'importer |
|---|---|---|
| `motivation/elements.csv`, `relations.csv`, `properties.csv` | membre du foyer, cinq moteurs, cinq objectifs, cinq résultats, trois principes | *Échanges*, paquet cible `Maison / Motivation` |
| `strategie/elements.csv`, `relations.csv`, `properties.csv` | huit capacités, cinq plans d'action, leurs liens vers la motivation | *Échanges*, paquet cible `Maison / Stratégie` |
| `profil-maison.json` | le profil « Maison » : stéréotype « Objectif personnel » sur `goal` | *Profils*, Importer |
| `modele-de-diagramme.json` | le modèle « Maison — réalisation des objectifs » | l'API, voir l'étape 4 |

## Pas à pas

### 1. Les paquets

Le gestionnaire de paquets (*Éléments*) : créer `Maison`, puis sous lui
`Motivation`, `Stratégie` et `Applications`. Ne publiez pas `Maison` : un paquet publié gèle
toutes les écritures de son sous-arbre (ADR 0074).

### 2. Le jeu de départ, par *Échanges*

L'ordre compte : les liens du second jeu visent des éléments du premier.

1. *Échanges* → Importer → format CSV. Choisir les trois fichiers de `motivation/`, paquet cible
   `Maison / Motivation`. Lancer la **simulation** : 19 éléments et 15 liens créés, aucune erreur.
2. Confirmer. Le navigateur renvoie les mêmes fichiers (leur SHA-256 est vérifié).
3. Recommencer avec les trois fichiers de `strategie/`, paquet cible `Maison / Stratégie` :
   13 éléments et 16 liens.

Un second import des mêmes fichiers ne crée rien : un élément est reconnu par son **type et son
nom, dans tout le catalogue**, pas seulement dans le paquet cible. Conséquence : si une capacité
« Architecture » existe déjà ailleurs (le référentiel TOGAF, un autre paquet), l'import la
**réutilise sur place**, sans la déplacer dans `Maison / Stratégie`, et le rapport le dit
(`package_not_applied`). Renommez l'une des deux avant d'importer si ce n'est pas la même.

**Ne réimportez pas après l'étape 5.** Une fois les éléments renommés, leurs anciens noms sont
libres : un nouvel import recréerait les objectifs, résultats et plans génériques à côté des vôtres.

### 3. Le profil

*Profils* → Importer → `profil-maison.json`. Puis, sur chaque objectif, appliquer le stéréotype
« Objectif personnel » : EA refusera dès lors un `goal_status` hors de la liste, et une `progress`
qui n'est pas un multiple de cinq entre 0 et 100 (`20` oui, `33` non).

### 4. Le modèle de diagramme

La SPA ne sait pas encore importer un modèle depuis un fichier. Par l'API, avec un jeton
d'éditeur (par exemple l'en-tête `Authorization` d'un appel `/api/…` copié depuis les outils de
développement du navigateur, sans le mot `Bearer`). Le jeton est lu sans écho, pour qu'il ne reste
ni à l'écran ni dans l'historique du shell, puis effacé :

```bash
read -rs JETON
curl -sS -X POST https://ea.infra.famillelallier.net/api/diagram-templates \
  -H "Authorization: Bearer $JETON" -H 'Content-Type: application/json' \
  --data-binary @docs/modeles/maison/modele-de-diagramme.json
unset JETON
```

Puis *Diagrammes* → bibliothèque de modèles → « Maison — réalisation des objectifs », point de vue **En couches** (`layered`) : c'est le
seul des 25 qui admette les huit types du modèle. `goal_realization` refuse la partie prenante,
le moteur, la capacité, le plan d'action et l'application ; il reste utile pour une vue des seuls
objectifs, résultats et principes. La carte de capacités (*Analyse → Carte de capacités*, filtrée
sur `Maison`) montre les capacités sans rien dessiner.

### 5. Renommer, saisir les vraies valeurs

Dans le catalogue, et seulement là :

- dupliquer et renommer « Membre du foyer » pour chaque personne ;
- renommer chaque objectif, poser `valid_until` (l'échéance, `AAAA-MM-JJ`) et faire avancer
  `goal_status` (`à démarrer`, `en cours`, `à risque`, `atteint`) et `progress` (0 à 100, par pas
  de cinq une fois le stéréotype appliqué) ;
- poser `maturity_current` et `maturity_target` (0 à 5) sur les capacités, pour la carte de
  capacités : le jeu ne les pose pas, une maturité inventée serait une fausse réponse.

### 6. Les applications, dans la matrice

Le jeu ne crée aucune application : les dépôts arrivent par le lot 8 (paquet `Dépôts`), et les
assistants qui ne sont pas des dépôts se créent à la main dans `Maison / Applications`. Puis
*Analyse → Matrice* : lignes = paquet `Dépôts` (et `Maison / Applications`), colonnes = paquet
`Maison / Stratégie` ; dans chaque case retenue, choisir `realization` (la case ne propose que ce
que le métamodèle permet).

Les correspondances se décident dans EA. À titre indicatif, par genre d'application :

| Capacité | Genre d'application |
|---|---|
| Finances et factures | gestion des factures et du budget |
| Alimentation | assistant de recettes et de repas |
| Secrétariat (agenda, tâches, courrier) | assistant personnel |
| Loisirs | jeux et projets personnels |
| Connaissance (coffre, veille) | coffre de notes, veille, recherche documentaire |
| Développement logiciel | outils de développement et agents de code |
| Hébergement et sauvegardes | Infra, outil de sauvegarde |
| Architecture | EA |

### 7. Le tableau de bord

*Analyse → Tableau de bord*, puis l'une des deux **questions préréglées** :

- « Statut des objectifs (goal_status), par paquet » : lignes par paquet, colonnes `goal_status` ;
- « Moyenne de progress, par paquet et par statut » : la même grille, moyenne de `progress`.

Aucune des deux ne filtre : tout le catalogue est compté, un paquet par ligne. La date de lecture
(`?asof=`) est conservée.

La ligne `Maison / Motivation` porte les objectifs. Un objectif à `progress=20` et
`goal_status=en cours` donne une case « en cours » de moyenne 20. Une valeur illisible
(`20 %`) est comptée à part et nommée par *Analyse → Qualité* (`unreadable_property`).

### Vérifier que rien n'a fuité

```bash
git grep -nE '[0-9]' -- docs/modeles/maison/*/elements.csv
```

ne doit rien rendre ; le test unitaire garde la même règle sur les trois fichiers des deux jeux, le
profil et le modèle de diagramme.
