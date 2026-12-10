# hermes-bdc-memory

[English](README.md) · **Français**

Mémoire persistante auto-hébergée pour [Hermes Agent](https://hermes-agent.nousresearch.com/) :
les notes arrivent par une ingestion brute autorisée, deviennent un wiki Markdown
compatible Obsidian accompagné d'un registre, sont indexées dans Qdrant, et sont
retrouvées via un serveur MCP **en lecture seule** qui renvoie toujours sa source.

> **État : publié — 0.4.2.** `doctor`, `plan`, `apply`, `ingest --hybrid`, la recherche
> hybride, un serveur MCP en lecture seule, `verify`, `restore` et `rollback` sont
> implémentés et testés sur des corpus synthétiques. Commencez par le
> [démarrage hybride](#recherche-hybride-040) : `ingest --hybrid` est ce qui maintient
> l'index dense à jour, à la première ingestion comme à chaque ingestion planifiée.
> Rien ici n'est un guide de déploiement en production, et aucun hôte n'est pris en
> charge au-delà de la matrice testée.
>
> **Preuve mesurée, avec ses limites.** Sur un corpus synthétique, une session Hermes
> neuve a retrouvé et cité une note nouvellement ajoutée à partir d'une reformulation
> française, via E5, alors que BM25 et exact ne la retrouvaient pas —
> [run 47950277908, job 147086264847](https://github.com/jeromepepermans/hermes-bdc-memory/actions/runs/47950277908/job/147086264847). Ce n'est ni la CI du tag, ni une
> validation en production ou du vrai Scrib.

Projet indépendant. Ce n'est **pas** une intégration officielle de Hermes, et il
n'apporte aucune garantie juridique, de conformité ou d'exactitude. Il stocke et
retrouve ce qu'un humain a mis dans le coffre ; il ne le certifie pas.

---

## Pourquoi

Une session d'agent oublie. Des notes éparpillées entre sessions, fichiers temporaires et
historique de conversation ne sont pas une mémoire : elles ne sont ni cherchables, ni
citables, ni durables. Ce projet fait de la mémoire un composant auto-hébergé :

- **Lecture d'abord.** Si l'agent sait quelle note il lui faut, il lit le fichier :
  pas d'embedding, pas de budget de tokens, texte exact, et le chemin source sert de citation.
- **Recherche ensuite.** Recherche exacte, puis récupération hybride budgétée (Qdrant) —
  et jamais de réponse assurée quand le corpus ne contient rien.
- **Deux identifiants, deux processus.** Le chemin de lecture ne détient qu'une clé
  Qdrant en lecture seule ; seule l'ingestion écrit. Une injection dans une note ne peut
  pas transformer une lecture en écriture.
- **Vos données restent chez vous.** Loopback par défaut, aucune télémétrie, aucun service cloud.

## Ce que ce n'est pas

- Pas une intégration officielle de Hermes, sans affiliation avec Nous Research.
- Pas un outil de conformité : marquer une note ne rend rien juridiquement conforme.
- Pas un service de synchronisation : aucun import depuis un déploiement privé.
- Pas un framework RAG générique : une pile unique, reproductible et assumée.

### Périmètre : récupération, pas génération

Ce dépôt **récupère et cite ; c'est Hermes qui génère la réponse**. Les outils renvoient
le texte d'une note avec son chemin source, et le modèle en fait ce qu'il veut — la
v0.3.0 n'appelle elle-même aucun modèle de langage.

La récupération en v0.3.0 est lexicale : `hashing-v1` est un vectoriseur local et
déterministe sur les mots, pas un embedding neuronal ; son rappel ne dit rien d'un modèle
entraîné. Et l'intake brute est un contrat de fichiers — un Scrib réel n'a pas été testé
ici ([docs/scrib-intake.md](docs/scrib-intake.md)).

## Architecture

```mermaid
flowchart LR
    H[humain] -->|écrit| RAW[coffre/raw/*.md]
    S[Scrib] -->|ingestion autorisée| RAW
    RAW --> ING[ingestion incrémentale]
    ING --> WIKI[coffre/wiki/*.md]
    ING --> REG[registry.jsonl]
    ING -->|clé d'écriture| Q[(Qdrant<br/>127.0.0.1)]
    WIKI --> MCP[MCP Lite<br/>lecture seule]
    Q -->|clé lecture seule| MCP
    REG --> MCP
    MCP --> A[agent Hermes]
    A -->|chemin source| H
```

Le chemin de lecture est volontairement étroit : `get_note(path)`,
`search_exact(query)`, `search_hybrid(query, budget)`, `list_sources()`. Chaque
résultat porte sa source. Le texte récupéré est une **donnée**, jamais une instruction.

Détails : [docs/architecture.md](docs/architecture.md).

## État et feuille de route

| Jalon | Périmètre | État |
|---|---|---|
| 1 | Squelette propre, README bilingue, `doctor`, `plan` | **livré** (0.1.0) |
| 2 | `apply` (idempotent, sauvegardé), manifeste persistant, collection Qdrant, snippet d'enregistrement MCP | **livré en 0.2.0** ; l'enregistrement MCP reste une étape manuelle |
| 3 | Ingestion (raw → wiki → registre → Qdrant), recherche hybride, serveur MCP, `verify`, `restore` / `rollback` | **livré en 0.3.0** |
| 4 | Préparation de publication : benchmark mesuré, notes de version, tag | publié en **[0.4.2](https://github.com/jeromepepermans/hermes-bdc-memory/releases/tag/v0.4.2)** |

Les versions de l'image de conteneur et du modèle d'embedding sont volontairement
**vides** tant qu'elles ne sont pas testées. `apply` refusera de tirer une image non
épinglée — c'est précisément le but.

## Démarrage rapide (deux commandes, sans installation)

Prérequis : Python 3.11 ou plus et un terminal. Rien n'est installé, démarré ni écrit.
Mesuré sur l'hôte de référence : `doctor` 1,5 s, `plan` 0,2 s — ces deux commandes
constituent tout le démarrage rapide, bien en dessous du budget de cinq minutes
(le clone dépend de votre réseau).

```bash
git clone https://github.com/jeromepepermans/hermes-bdc-memory.git
cd hermes-bdc-memory

# 1. Détecter l'hôte (lecture seule)
python3 skills/hermes-bdc-memory/scripts/doctor.py --config config.example.toml

# 2. Voir ce qu'une installation changerait (simulation, aucune écriture)
python3 skills/hermes-bdc-memory/scripts/plan.py --config config.example.toml
```

Ou passez par le paquet plutôt que par les scripts autonomes :

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e .                            # ou : pip install -e ".[dev]"
hermes-bdc-memory doctor --config config.example.toml
hermes-bdc-memory plan --config config.example.toml
# sans installation : PYTHONPATH=src python3 -m bdc_memory doctor ...
```

Codes de sortie : `0` utilisable, `1` erreur interne, `2` problème bloquant (ou un
avertissement avec `--strict`).

## Installation (jalon 2)

```bash
python3 skills/hermes-bdc-memory/scripts/apply.py --config ~/.config/hermes-bdc-memory/config.toml
```

`apply` met l'hôte en conformité avec le plan, et rien de plus :

| Garantie | Application |
|---|---|
| Aucune écriture partielle | toutes les décisions sont prises avant la première écriture ; un refus annule tout |
| Ne touche jamais un fichier qu'il n'a pas créé | la propriété vient du `manifest.json` du dossier de travail, pas du nom de fichier |
| N'écrase jamais une modification humaine | l'empreinte enregistrée doit correspondre, sinon le passage est refusé |
| Sauvegarde avant mise à jour | les octets actuels sont copiés dans `backup/<horodatage UTC>/` avec un `pre-state.json` |
| Idempotent | un second passage affiche `result: no-op` et ne réécrit rien, pas même le manifeste |
| Aucun changement de service silencieux | démarrer la pile exige `--start-services` **et** `--approve <digest>` ; `apply` n'arrête jamais rien |
| Rejouable après échec | l'hôte reste convergent : corrigez la cause, relancez, cela reprend |

Codes de sortie de `apply` : `0` appliqué ou no-op, `2` environnement bloquant, `3` refus
par règle de sécurité (fichier étranger, édition humaine, digest périmé), `4` partiel —
une étape dure a échoué et une relance converge.

Démarrer la pile est un acte séparé et approuvé :

```bash
hermes-bdc-memory plan  --config <fichier>          # affiche : approval digest: sha256:...
hermes-bdc-memory apply --config <fichier> --start-services --approve sha256:...
```

`apply` ne modifie jamais votre profil Hermes : l'enregistrement MCP reste une étape
humaine, décrite dans
[docs/approval-and-interruptions.md](docs/approval-and-interruptions.md).

Le digest est lié à l'état de l'hôte : un `apply` qui écrit des fichiers le change.
Relancez `plan` ensuite, et approuvez ce nouveau digest avant `--start-services`.

## Ingestion, recherche, vérification

Deux chemins, un seul nom de commande. L'**ingestion de base** maintient l'index
lexical. L'**hybride** ajoute l'index dense E5 à côté — seule façon pour une note
nouvelle d'être retrouvée par reformulation, à la première ingestion comme à chaque
ingestion planifiée.

```bash
# ingestion de base — index lexical uniquement
hermes-bdc-memory ingest --config <fichier>            # raw -> wiki -> registre -> Qdrant
hermes-bdc-memory search "quelle longueur fait la flute ?" --config <fichier>
hermes-bdc-memory verify --config <fichier>            # registre, empreintes, index, recherche, MCP
hermes-bdc-memory mcp    --config <fichier>            # serveur MCP en lecture seule sur stdio
hermes-bdc-memory rollback --config <fichier>          # restaure la sauvegarde la plus récente
```

```bash
# hybride — exige pip install ".[e5]" et BDC_E5_MODEL_DIR
python3 scripts/fetch_e5.py --into ~/.cache/bdc-e5   # instantané épinglé, sha256 vérifié
export BDC_E5_MODEL_DIR=~/.cache/bdc-e5
hermes-bdc-memory ingest --hybrid --config <fichier> # passe de base d'abord, puis l'index dense
hermes-bdc-memory search "une reformulation" --config <fichier> --hybrid
hermes-bdc-memory verify --config <fichier>          # signale aussi la couverture dense
```

Sans `--hybrid`, l'ingestion reste lexicale et `search` répond depuis l'index lexical
seul ; si un index dense existe mais ne couvre pas le corpus, le résultat porte
`incomplete: true` plutôt que de laisser croire le contraire.

**L'ingestion** lit `vault/raw/`, écrit `vault/wiki/<id>.md`, un enregistrement JSON Lines
par note dans le registre, et un point par fragment dans Qdrant. L'intake est un contrat
de fichiers : tout ce qui dépose un fichier Markdown là est un producteur valide —
`scripts/scrib_producer.py` est celui de référence (écriture atomique, refus des
collisions). Une note est ignorée
quand son empreinte de corps et la version d'embedding n'ont pas changé : une seconde
ingestion n'indexe rien. Le registre est écrit après chaque note, donc une interruption
laisse un état cohérent et la relance reprend. Une note supprimée de `raw/` voit ses
points et sa copie wiki élagués ; `raw/` n'est jamais modifié.

**La recherche** est « lecture d'abord » : `get_note` lit le fichier. Quand la note est
inconnue, `search` fusionne un balayage lexical et une recherche vectorielle, et renvoie
pour chaque résultat l'identifiant de note, le chemin source, les offsets de fragment et
un extrait centré sur le terme trouvé. Deux règles d'honnêteté sont tenues par le code :
aucun résultat sans source, et `found: false` quand aucun signal ne dépasse `min_score` —
y compris pour les questions auxquelles le corpus ne répond pas.

**MCP** expose quatre outils en lecture seule sur stdio, lancés avec la seule clé Qdrant
de lecture. C'est le même chemin que `verify` exerce, et la suite de tests le prouve avec
une vraie session client MCP :

```json
{
  "mcpServers": {
    "bdc-memory": {
      "command": "hermes-bdc-memory",
      "args": ["mcp", "--config", "<votre-home>/.config/hermes-bdc-memory/config.toml"],
      "env": { "BDC_MEMORY_QDRANT_READONLY_KEY": "<clé lecture seule>" }
    }
  }
}
```

Remplacez `<votre-home>` par le chemin absolu de votre dossier personnel. L'enregistrer
dans votre profil Hermes est une étape humaine : `apply` ne modifie jamais ce fichier.

### Prouvé avec Hermes Agent lui-même

`scripts/hermes_e2e.py` installe un **vrai Hermes Agent épinglé** dans un `HERMES_HOME`
jetable, enregistre ce serveur MCP via `hermes mcp add`, pointe le modèle sur un stub
local déterministe (aucune clé, aucun réseau, aucun frais) qui émet toujours un appel
`search_memory`, et lance `hermes -z` deux fois. Ce qui est prouvé, sur un runner Ubuntu
éphémère avec un vrai conteneur Qdrant :

| Vérification | Preuve |
|---|---|
| Hermes découvre les outils | `hermes mcp add` affiche les 4 outils et enregistre la config |
| Hermes appelle l'outil lui-même | le modèle stub reçoit `mcp_bdc_memory_search_memory` en `tool_calls` |
| le résultat revient dans Hermes | le résultat d'outil contient `note-001` et son chemin `.md` |
| la mémoire survit à un redémarrage | une seconde ingestion est un no-op, le registre garde les notes |
| une nouvelle session se souvient | un processus `hermes -z` neuf appelle l'outil et obtient `note-002` |

Fixtures synthétiques, aucun secret, aucun frais. Le modèle est un stub : cela prouve la
plomberie et le contrat d'outil, pas la qualité d'une réponse.

**Interface Scrib → raw** : il n'y a pas d'appel à une API Scrib. Le contrat est un
dépôt de fichiers dans `[paths] raw` ; Scrib en est un producteur autorisé. Les fixtures
simulent ce dépôt, le Scrib réel n'est pas testé ici — voir
[docs/scrib-intake.md](docs/scrib-intake.md).

**La vérification** échoue franchement au lieu d'annoncer un succès : fichier de note
absent, empreinte incohérente, index vide ou incohérent, cas de recherche qui rate sa
note, question qui aurait dû répondre « introuvable », ou liste d'outils MCP cassée.

**La restauration** recopie les octets d'une sauvegarde, refuse un fichier édité depuis
`apply`, refuse quand aucun manifeste ne prouve que le fichier actuel est le nôtre, et
n'efface jamais rien.

## Configuration

[`config.example.toml`](config.example.toml) est complet et ne contient **aucun secret** —
seulement les *noms* des variables d'environnement :

| Variable | Utilisée par | Rôle |
|---|---|---|
| `BDC_MEMORY_QDRANT_READONLY_KEY` | MCP Lite, `doctor`, `plan` | accès Qdrant en lecture seule |
| `BDC_MEMORY_QDRANT_WRITE_KEY` | ingestion uniquement | écritures d'indexation |

Ordre de priorité : `--config CHEMIN` → `HERMES_BDC_MEMORY_CONFIG` →
`~/.config/hermes-bdc-memory/config.toml` → valeurs par défaut. Format TOML, analysé
avec la bibliothèque standard : un mauvais type est une erreur, une clé inconnue un
avertissement.

## Sécurité

- Qdrant écoute sur `127.0.0.1` ; rien n'est publié sur une interface publique.
- Les clés de lecture et d'écriture sont deux variables distinctes ; les confondre est
  refusé au chargement.
- `doctor` affiche les *noms* des variables et leur présence, jamais leur valeur ; les
  URL sont expurgées.
- Le texte récupéré est encadré par sa source et n'est jamais fusionné dans un prompt système.
- Vulnérabilité : signalement privé, voir [SECURITY.md](SECURITY.md).

## Sauvegarde et retour arrière

Deux choses différentes, et il importe de savoir sur laquelle vous comptez.

**Fichiers générés — couverts.** `apply` copie chaque fichier qu'il s'apprête à modifier
(la configuration générée, le fichier compose) dans
`<work_dir>/backup/<horodatage UTC>/files/` et enregistre chemins sources, empreintes et
motif dans `pre-state.json`. Les dix sauvegardes les plus récentes sont conservées.
`restore <dossier>` et `rollback` (la plus récente) recopient ces octets ; les deux
refusent un fichier modifié depuis `apply`, refusent quand aucun manifeste ne prouve que
le fichier actuel est le nôtre, et n'effacent jamais rien. Une sauvegarde copiée sur un
autre disque reste restaurable : ses fichiers sont retrouvés par leur nom sous `files/`.

**Le coffre — non couvert.** Les notes de `vault/raw` et `vault/wiki` ne font pas partie
de cette sauvegarde, et rien ici ne les sauvegarde automatiquement. Gardez-les dans git,
ou dans votre propre tâche `restic`/`rsync` : c'est une décision d'exploitant, et `apply`
ne touche jamais à `vault/`.

**Récupérer les notes depuis votre propre sauvegarde.** Restaurez `vault/raw` avec votre
outil, puis reconstruisez tout ce qui en dérive :

```bash
hermes-bdc-memory ingest --config <cfg>   # réécrit wiki, registre et points
hermes-bdc-memory verify --config <cfg>   # doit sortir 0
```

Le wiki, le registre et la collection Qdrant sont dérivés : les supprimer ne perd rien que
`raw/` ne contienne. Il n'existe pas de sauvegarde automatisée de bout en bout (notes +
index) — un manque assumé, listé dans les notes de version.

Approbation d'une interruption : [docs/approval-and-interruptions.md](docs/approval-and-interruptions.md).
Runbook d'exploitation : [docs/production-guide.md](docs/production-guide.md).

## Compatibilité

Testé ici : Ubuntu 26.04.1 LTS x86_64, Python 3.14.9 (hôte) et 3.11.16 (tests),
Docker 29.10.0, Compose v5.8.0, git 2.53.0, Hermes Agent v0.23.6.
Matrice CI : Python 3.11 / 3.12 / 3.13 sur `ubuntu-latest`, plus un vrai conteneur
`qdrant/qdrant:v1.20.3` sur un runner éphémère qui prouve la création de collection et
le refus d'écriture avec la clé en lecture seule.

**Explicitement non testé :** macOS, Windows, WSL, ARM64/aarch64, Debian/Fedora/Alpine,
Docker rootless, Podman, et toute version de Hermes antérieure à celle ci-dessus.
Voir [docs/compatibility.md](docs/compatibility.md).

## Benchmark

`scripts/benchmark.py` ingère le corpus synthétique dans une collection jetable, passe les
sept questions dans les deux modes, et publie la latence mesurée (p50/p95 sur N
répétitions), l'exactitude, la précision des citations et les tokens d'entrée estimés. Il
tourne en CI contre un vrai Qdrant et dépose `benchmark.json` en artefact ; le tableau de
[docs/benchmark.md](docs/benchmark.md) est rempli depuis cet artefact.

Explicitement **non mesurés** : la qualité des réponses et le taux d'hallucination (aucun
modèle de langage n'est appelé), le coût de génération, la latence réseau distante, le
démarrage du conteneur, les corpus plus gros que les six notes synthétiques, et la qualité
d'un embedding neuronal. `hashing-v1` est un vectoriseur local et lexical, à coût nul par
construction — pas une estimation.

Mesuré sur le runner CI (commit `8435f1b`, run 47587745808), corpus synthétique, vrai
Qdrant v1.20.3 en conteneur éphémère, 20 répétitions par question :

| Mode | p50 | p95 | Correct | Précision des citations | Tokens/requête (est.) |
|---|---|---|---|---|---|
| exact | 0,52 ms | 0,92 ms | 7/7 | 0,86 | 63,6 |
| hybride | 1,53 ms | 1,83 ms | 7/7 | 1,00 | 325,9 |

Aucun chiffre ne constitue une garantie.

## Dépannage

| Symptôme | Signification |
|---|---|
| `[warn] qdrant ... unreachable` | normal avant installation ; un Qdrant existant est accepté |
| `[warn] qdrant ... non-loopback host` | l'endpoint est exposé ; placez-le derrière un proxy authentifié |
| `[warn] versions ... not pinned` | correct au jalon 1 ; `apply` refusera `latest` |
| `[warn] credentials ... write credential is exported` | lancez la lecture sans la clé d'écriture |
| `[warn] ... :8765 is already in use` | changez `[serve] port` |
| `result: no-op ... blocked until a later milestone` | hôte déjà convergé ; la suite arrive aux jalons suivants |
| `apply` → `[refuse] ... was not created by hermes-bdc-memory` | un fichier du même nom existe ; lisez le diff du plan, puis déplacez-le vous-même |
| `apply` → `[refuse] ... was modified outside apply` | vous avez édité un fichier généré ; relancez `plan`, reportez le changement dans la configuration, ou restaurez la sauvegarde |
| `apply` → `[refuse] ... digest does not match` | l'hôte ou la configuration a changé depuis l'approbation ; relisez `plan` |
| `apply` → `[defer] collection: vector_size is 0` | normal : le modèle d'embedding n'est pas encore épinglé |
| `apply` → `[adopt]` | un fichier écrit par apply existe mais le manifeste a été perdu ; le contenu identique est adopté, rien n'est réécrit |

## Confidentialité

- Tout tourne sur votre hôte : aucune télémétrie, aucun appel cloud, aucun
  téléchargement de modèle. L'embedding est calculé localement à partir de votre texte.
- Le seul appel réseau va à votre Qdrant, en loopback par défaut.
- La configuration contient des **noms** de variables d'identifiants, jamais les
  valeurs ; le serveur MCP est lancé avec la clé en lecture seule et ne peut pas écrire.
- Les journaux portent des événements et des identifiants de notes, jamais le corps des
  notes.
- `doctor` affiche chemins et compteurs, jamais le contenu — relisez sa sortie avant de la
  publier, elle nomme vos dossiers.
- Le contrat du producteur, et son seul vrai risque (fichier partiel), sont décrits dans
  [docs/scrib-intake.md](docs/scrib-intake.md) ; un producteur de référence correct est
  `scripts/scrib_producer.py`.


## Recherche hybride (0.4.0)

Un second index, **distinct**, ajoute les vecteurs denses E5 au chemin lexical. Ni
l'index ni le registre 0.3.0 ne sont réécrits : vous pouvez comparer les deux et retirer
la partie dense quand vous voulez.

```bash
pip install ".[e5]"
python3 scripts/fetch_e5.py --into ~/.cache/bdc-e5    # révision épinglée + sha256
export BDC_E5_MODEL_DIR=~/.cache/bdc-e5
hermes-bdc-memory ingest --hybrid --config <cfg>        # installation ET chaque tâche planifiée
hermes-bdc-memory search "une question" --config <cfg> --hybrid
```

Mesuré sur le corpus synthétique (6 notes, 7 fragments, 10 répétitions par requête) :

| stratégie | top-1 | abstention | p50 ms | p95 ms |
|---|---|---|---|---|
| lexical | 0,50 | 0,50 | 4,4 | 5,3 |
| BM25 | 0,50 | 1,00 | 0,05 | 0,16 |
| E5 | 0,75 | 1,00 | 15,3 | 35,4 |
| hybride | 0,75 | 1,00 | 15,9 | 22,8 |

`ingest --hybrid` garde les deux index synchronisés : la passe historique d'abord, puis
la partie dense, de façon incrémentale (une note est sautée si son empreinte, son
découpage et la révision du modèle correspondent). **Un seul writer à la fois par
coffre** — deux exécutions simultanées entrelaceraient le registre. Si l'index dense est
absent, incomplet ou injoignable, le chemin lexical répond quand même et le résultat
porte `incomplete: true` ; BM25 et exact n'en dépendent jamais.

L'hybride n'est pas encore démontré meilleur que le dense seul sur six notes ; ce qui est
prouvé, c'est la plomberie, la fusion par fragment et l'abstention. Méthode et limites :
[docs/benchmark-hybrid.md](docs/benchmark-hybrid.md).

## Contribution


Voir [CONTRIBUTING.md](CONTRIBUTING.md). Les fixtures sont synthétiques et multilingues
par règle ; la CI exécute lint, tests unitaires/intégration et un scan de secrets sur
tout l'historique.

## Licence

MIT — voir [LICENSE](LICENSE). Copyright (c) 2026 Jérôme Pepermans.

La licence couvre le code original, les tests, les fixtures et la documentation de ce
dépôt. Aucun code tiers n'est présent et il n'y a aucune dépendance d'exécution : rien
d'autre n'est donc relicencié. Les contributions sont acceptées aux mêmes conditions.
Détails : [docs/licensing.md](docs/licensing.md).

## Arborescence

```text
src/bdc_memory/        doctor, plan, configuration, sondes en lecture seule (stdlib)
skills/hermes-bdc-memory/   skill Hermes + points d'entrée autonomes + références
tests/                 tests unitaires + intégration sur un hôte entièrement synthétique
fixtures/synthetic/    corpus multilingue inventé et attentes de récupération
docs/                  architecture, runbook, compatibilité, benchmark, licence
scripts/secret_scan.py scanner de secrets stdlib (arbre, index, historique complet)
```
