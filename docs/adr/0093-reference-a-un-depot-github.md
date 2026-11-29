---
titre: Une référence externe peut citer un dépôt GitHub — genre `github_repository`, en lecture seule, borné par propriétaire
date: 2026-11-29
statut: Proposition
affects: backend/src/ea/domain/external.py, backend/src/ea/core/config.py, backend/src/ea/repositories/external_providers.py, backend/src/ea/repositories/external_store.py, backend/src/ea/domain/ports.py, backend/src/ea/services/external.py, backend/src/ea/api/schemas.py, backend/src/ea/mcp/server.py, frontend/src/features/external
---

# 93. Une référence externe peut citer un dépôt GitHub — genre `github_repository`, en lecture seule, borné par propriétaire

Date : 2026-11-29
Statut : Proposition — amende [`0073`](0073-references-externes-et-cibles-nommees.md)

Lot 8.1 de la vague 4 du programme « EA au standard TOGAF ». Le flow `importer-depots` (lot 8.2,
`pipelines/`) tient un `application_component` par dépôt de `nicolaslallier` et le lie à son dépôt par
l'API REST, avec le contrat `kind=github_repository`, `reference=owner/repo`, `target=github`.

## Contexte

[`0073`](0073-references-externes-et-cibles-nommees.md) ne connaît que l'objet d'un outil — un ticket,
une page. Un composant applicatif, lui, a un *code* : son dépôt. Le citer comme `kind=url` le rendrait
muet — un lien libre n'est jamais appelé, donc l'archivage du dépôt ne se verrait pas — et passerait à
côté de la cible nommée, de la liste `allow`, de l'admission et de la seule porte de sortie.

La liste `allow` d'une cible GitHub nomme des dépôts exacts. Pour « tous les dépôts de
`nicolaslallier` », il faudrait réécrire la configuration à chaque dépôt créé, et le flow en crée.

## Décision

**Un genre nommé, `github_repository`.** Identifiant canonique `owner/repo` en minuscules (GitHub ne
distingue pas la casse, la contrainte d'unicité doit le savoir), adresse construite
`{web_url}/owner/repo` — `https://github.com/owner/repo` pour la cible de prod. Une adresse collée n'est
que *lue*, et seulement sur le site configuré ; le `.git` d'une adresse de clonage
(`https://github.com/owner/repo.git`, `owner/repo.git`) est retiré, si bien que le même dépôt collé
ainsi est un doublon (`409`), jamais un second identifiant ; un identifiant stocké qui finit par `.git`
est refusé à la relecture. `owner/repo#12` (un ticket), `…/issues/12`, `…/tree/main`, une adresse qui
porte une requête ou un fragment (`…/repo?tab=readme`, `…/repo#12`, même vides) et toute adresse d'un
autre site sont refusés (`invalid_external_reference`). La portée est le dépôt
lui-même (`scope_of`). **Aucune migration** : `external_references.kind` est un `String(32)` sans
énumération (`0019`).

**Lecture seule.** Le genre n'entre pas dans `WRITABLE_KINDS` : une cible `github_repository` déclarée
`writable` est refusée au démarrage, `open_issue` ne la trouve pas (il ne cherche que des cibles
`github_issue`), et le fournisseur lui-même refuse `create_issue` sans appel.

**Le fournisseur** (`GithubRepositories`, `repositories/external_providers.py`) passe par
`EgressClient`, la seule porte de sortie, avec les en-têtes GitHub des tickets : `GET /repos/{owner}/{repo}`,
dont il ne lit que `full_name` (le titre, une donnée de tiers nettoyée et bornée par
`ExternalSnapshot.of`, rendue en texte par la SPA et donnée à un agent dans `untrusted_title`, comme
toute référence — le registre de `test_mcp_untrusted_registry.py` ne change pas) et `archived`
(booléen strict : `false` → `open`, `true` → `closed`, autre chose → indisponible, rien en cache).
404/410 → `external_refused`, avec nos mots ; un dépôt renommé répond 301, qui n'est pas suivi : il est
indisponible et vieillit comme tel. La sonde est `/rate_limit`, comme pour les tickets.

**Un dépôt disparu est à douter** — et cela vaut pour tous les genres. Une actualisation dont le
fournisseur répond que l'objet n'est plus là (ou plus dans la portée) passe l'état à `unknown`, garde le
titre (déjà le cas) et, nouveau, **ne déplace plus `synced_at`** : `synced_at` est désormais la date de la
dernière *confirmation* par le fournisseur. Seul `attempted_at` avance (l'objet passe au fond de la file
de `0076`, il n'en sort pas). La réponse à cette actualisation est marquée `stale` ; la liste le dit à son
tour une fois les 24 h écoulées depuis la dernière confirmation. Une référence n'est toujours jamais
supprimée par une actualisation. (`update_snapshot(..., confirmed=False)`, aucune colonne nouvelle.)

**Un motif « tous les dépôts d'un propriétaire » : `owner/`.** Pour une cible `github_repository`
seulement, une entrée de `allow` peut être `owner/` — le propriétaire exact, la barre oblique comprise,
rien d'autre. `scope_allowed` (pur, `domain/external.py`) l'applique : `nicolaslallier/` couvre
`nicolaslallier/ea`, ni `nicolaslallier2/ea`, ni `acme/nicolaslallier`. Pas de glob, pas de `*` : la
configuration refuse `*`, `*/`, `nicolas*/`, `acme/*`, `/`. Une cible `github_issue` garde des dépôts
exacts — un ticket ouvert *chez un tiers* mérite une liste écrite dépôt par dépôt. La vérification a lieu
avant tout appel, comme pour les autres genres.

**Cible de prod**, à déclarer par Nicolas (aucune n'existe aujourd'hui) :

```json
EA_EXTERNAL_TARGETS={"github":{"kind":"github_repository","api_url":"https://api.github.com","web_url":"https://github.com","allow":["nicolaslallier/"]}}
EA_EXTERNAL_TOKENS={"github":"<PAT fin, lecture seule : Metadata, dépôts de nicolaslallier>"}
```

Une seule cible par genre : une cible `github_issue` éventuelle prendrait un autre nom (`github-tickets`),
et l'appelant peut alors omettre `target` pour chacun des deux genres.

## Conséquences

- Le flow `importer-depots` cite un dépôt sans jeton GitHub à lui pour cette partie : c'est l'API qui
  résout, avec le jeton de `EA_EXTERNAL_TOKENS`, jamais partagé avec le worker.
- La SPA nomme le genre « Dépôt GitHub » et dit « actif » / « archivé » plutôt que « ouvert » /
  « fermé » ; elle reste sans règle, la liste des genres vient du schéma OpenAPI régénéré.
- Le docstring MCP de `link_external_reference` cite le genre ; aucun outil nouveau.
- `synced_at` change de sens pour un objet disparu : avant, une actualisation refusée le ramenait à
  maintenant, et la ligne semblait fraîche alors que le fournisseur venait de dire qu'il ne la
  connaissait plus.
- **À surveiller** : une référence disparue reste dans la file des périmées (`synced_at` ne bouge plus,
  `attempted_at` la renvoie au fond) et le flow `rafraichir-references` la redemande donc à chaque
  passage, un appel GitHub par référence et par passage, sans fin tant que personne ne la délie. Sans
  effet sur le quota aux volumes actuels (quelques dizaines de dépôts) ; si cela grossit, un plafond de
  tentatives ou un délai croissant sur `attempted_at` sera à décider (suite, hors de ce lot).
- Un dépôt privé que le jeton ne voit pas répond 404 : il ne peut pas être lié, et un dépôt dont le
  jeton perd l'accès devient `unknown`.

## Alternatives écartées

| Option | Pourquoi non |
|---|---|
| `kind=url` vers `https://github.com/owner/repo` | Jamais appelé : ni titre ni archivage ; hors cible nommée et hors `allow` |
| `allow` vide = tout ce que le jeton voit | Une cible sans portée est inactive par décision de `0073` ; le jeton n'est pas une portée |
| Glob libre (`nicolas*/*`) | Une seconde grammaire à valider, et un motif qui couvre plus que voulu au premier caractère près |
| Supprimer la référence d'un dépôt disparu | Un refresh ne supprime jamais ; la dérive est l'affaire du flow, en deux temps |
