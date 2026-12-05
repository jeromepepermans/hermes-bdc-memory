# hermes-bdc-memory

[English](README.md) · **Français**

Mémoire persistante auto-hébergée pour [Hermes Agent](https://hermes-agent.nousresearch.com/) :
les notes arrivent par une ingestion brute autorisée, deviennent un wiki Markdown
compatible Obsidian accompagné d'un registre, sont indexées dans Qdrant, et sont
retrouvées via un serveur MCP **en lecture seule** qui renvoie toujours sa source.

> **État : jalon 1 sur 4.** Ce dépôt contient un squelette propre, un README bilingue,
> et deux commandes : `doctor` (détection en lecture seule) et `plan` (simulation avec
> diffs). `apply`, `verify`, `backup`, `restore` et `rollback` sont prévues, pas
> implémentées. **Rien ici n'est prêt pour la publication, et rien n'a encore été
> éprouvé sur une installation de production.**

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
| 2 | `apply` (idempotent, sauvegardé), persistance, collection Qdrant, enregistrement MCP | prévu |
| 3 | `verify` (ingestion et récupération réelles), `backup` / `restore` / `rollback`, répétition d'interruption | prévu |
| 4 | Publication : benchmark, runbook, compatibilité, mise en ligne | prévu |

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

Prévus au jalon 3, avec restauration éprouvée : `apply` devra écrire une archive
restaurable avant sa première modification, refuser d'écraser un fichier qu'il n'a pas
créé, et fournir `restore` + `rollback` qui n'effacent jamais de notes. La procédure
d'approbation d'une interruption par un humain est déjà documentée dans
[docs/approval-and-interruptions.md](docs/approval-and-interruptions.md).

## Compatibilité

Testé ici : Ubuntu 26.04.1 LTS x86_64, Python 3.14.9 (hôte) et 3.11.16 (tests),
Docker 29.10.0, Compose v5.8.0, git 2.53.0, Hermes Agent v0.23.6.
Matrice CI : Python 3.11 / 3.12 / 3.13 sur `ubuntu-latest`.

**Explicitement non testé :** macOS, Windows, WSL, ARM64/aarch64, Debian/Fedora/Alpine,
Docker rootless, Podman, et toute version de Hermes antérieure à celle ci-dessus.
Voir [docs/compatibility.md](docs/compatibility.md).

## Benchmark

Méthodologie seulement, aucun chiffre publié à ce stade : [docs/benchmark.md](docs/benchmark.md).
Les résultats, quand ils existeront, seront publiés en latence mesurée (p50/p95), tokens
d'entrée, qualité et exactitude des citations, corpus et versions — sans garantie implicite.

## Dépannage

| Symptôme | Signification |
|---|---|
| `[warn] qdrant ... unreachable` | normal avant installation ; un Qdrant existant est accepté |
| `[warn] qdrant ... non-loopback host` | l'endpoint est exposé ; placez-le derrière un proxy authentifié |
| `[warn] versions ... not pinned` | correct au jalon 1 ; `apply` refusera `latest` |
| `[warn] credentials ... write credential is exported` | lancez la lecture sans la clé d'écriture |
| `[warn] ... :8765 is already in use` | changez `[serve] port` |
| `result: no-op ... blocked until a later milestone` | hôte déjà convergé ; la suite arrive aux jalons suivants |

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
