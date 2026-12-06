# Production guide — install, verify, roll back

English first, French below. This guide describes what the shipped commands actually do
at version 0.3.0. It does not claim support for anything listed as untested in
[compatibility.md](compatibility.md).

## English

### Before anything

```bash
hermes-bdc-memory doctor --config ~/.config/hermes-bdc-memory/config.toml
hermes-bdc-memory plan   --config ~/.config/hermes-bdc-memory/config.toml
```

Read every `warn`. On a clean host, expect: Qdrant unreachable, versions pinned by the
example config, no vault yet. `doctor` never writes; `plan` writes nothing except an
explicit `--output` file.

### Fresh install

```bash
hermes-bdc-memory apply  --config <cfg>          # config + compose file + manifest
docker compose -f <work>/docker-compose.yml up -d   # a human does this, deliberately
hermes-bdc-memory apply  --config <cfg> --start-services --approve <digest>
hermes-bdc-memory ingest --config <cfg>
hermes-bdc-memory verify --config <cfg>          # must exit 0
```

`apply` is idempotent: run it twice, the second run prints `result: no-op` and rewrites
nothing, not even the manifest. It never starts a container without `--start-services`
**and** the digest printed by the `plan` you just read.

The `[index] vector_size` must be set before `ingest`; with `0` it refuses instead of
guessing a dimension. The shipped embedding is `hashing-v1` (384): local, lexical, free.

### Existing install

1. `doctor` and `plan` first, and read the diff of every file `apply` would change.
2. `apply` refuses a file it did not create, and a file a human edited after it wrote it.
   That is the safety property, not a bug: move the file aside or fold the change into
   the configuration.
3. An existing Qdrant and an existing collection are never recreated. A collection with
   another dimension is a hard refusal.
4. `apply` copies every file it is about to change into `<work>/backup/<UTC>/` with a
   `pre-state.json` (source paths, hashes, reason). Ten are kept.

### Backup, restore, rollback

```bash
hermes-bdc-memory rollback --config <cfg>              # most recent backup
hermes-bdc-memory restore <work>/backup/<stamp> --config <cfg>
```

Restore copies the recorded bytes back. It refuses a file that changed since apply, and
refuses when there is no manifest to prove the current file is ours. It never deletes.
A backup copied to another disk still restores: its files are resolved by name under
`files/`, not by the absolute path recorded on the machine that made it. Restore is
byte-faithful, so restore into the same layout (a re-install), not into a different
prefix.

This backup covers the files `apply` generated. The vault is separate: restore
`vault/raw` with your own tool, then `ingest` rebuilds the wiki, the registry and the
collection, and `verify` proves the retrieval works again. No automated backup of notes
plus index exists.
Notes are not part of this backup: they live in `vault/`, which belongs in git or your
own backup tool — `apply` does not manage them.

### Privacy

- Everything stays on the host: no telemetry, no cloud call, no model download. The
  embedding is computed locally.
- The only network call is to your Qdrant, on `127.0.0.1` by default.
- Credentials live in environment variables; the config stores their *names* only. The
  MCP server is started with the read-only key.
- Logs record events and note ids, never note bodies.
- `doctor` prints paths and file counts, never note content. Review its JSON before
  pasting it anywhere.

### Rollback of a bad release

1. `git -C <checkout> checkout <previous tag>` and reinstall.
2. `hermes-bdc-memory rollback --config <cfg>` to restore the configuration the previous
   version wrote.
3. `ingest` again; the registry and the collection are derived from `vault/`, so a
   re-ingest rebuilds the index without touching the notes.

### Limits

No production installation has been rehearsed. Scrib is not integrated (file contract
only). No neural embedding. No scale benchmark. Backups are unencrypted. MCP registration
is manual. See the release notes for the full list.

## Français

### Avant tout

```bash
hermes-bdc-memory doctor --config ~/.config/hermes-bdc-memory/config.toml
hermes-bdc-memory plan   --config ~/.config/hermes-bdc-memory/config.toml
```

Lisez chaque `warn`. Sur un hôte neuf, attendez : Qdrant injoignable, versions épinglées
par la config d'exemple, pas encore de coffre. `doctor` n'écrit jamais ; `plan` n'écrit
rien sauf un `--output` demandé explicitement.

### Installation neuve

```bash
hermes-bdc-memory apply  --config <cfg>          # config + compose + manifeste
docker compose -f <work>/docker-compose.yml up -d   # un humain le fait, volontairement
hermes-bdc-memory apply  --config <cfg> --start-services --approve <digest>
hermes-bdc-memory ingest --config <cfg>
hermes-bdc-memory verify --config <cfg>          # doit sortir 0
```

`apply` est idempotent : lancé deux fois, le second passage affiche `result: no-op` et ne
réécrit rien, pas même le manifeste. Il ne démarre aucun conteneur sans
`--start-services` **et** le digest du `plan` que vous venez de lire.

`[index] vector_size` doit être renseigné avant `ingest` ; à `0`, la commande refuse au
lieu de deviner une dimension. L'embedding livré est `hashing-v1` (384) : local, lexical,
gratuit.

### Installation existante

1. `doctor` puis `plan`, et lisez le diff de chaque fichier qu'`apply` modifierait.
2. `apply` refuse un fichier qu'il n'a pas créé, et un fichier édité à la main après son
   passage. C'est la propriété de sécurité, pas un défaut : déplacez le fichier ou
   reportez la modification dans la configuration.
3. Un Qdrant et une collection existants ne sont jamais recréés. Une collection d'une
   autre dimension est un refus net.
4. `apply` copie chaque fichier qu'il s'apprête à modifier dans `<work>/backup/<UTC>/`
   avec un `pre-state.json` (chemins sources, empreintes, motif). Dix sont conservées.

### Sauvegarde, restauration, retour arrière

```bash
hermes-bdc-memory rollback --config <cfg>              # sauvegarde la plus récente
hermes-bdc-memory restore <work>/backup/<horodatage> --config <cfg>
```

La restauration recopie les octets enregistrés. Elle refuse un fichier modifié depuis
`apply`, et refuse quand aucun manifeste ne prouve que le fichier actuel est le nôtre.
Elle n'efface jamais. Une sauvegarde copiée sur un autre disque reste restaurable : ses
fichiers sont retrouvés par leur nom sous `files/`, pas par le chemin absolu enregistré
sur la machine d'origine. La restauration est fidèle aux octets : restaurez dans la même
arborescence (une réinstallation), pas dans un préfixe différent.

Cette sauvegarde couvre les fichiers générés par `apply`. Le coffre est à part :
restaurez `vault/raw` avec votre propre outil, puis `ingest` reconstruit le wiki, le
registre et la collection, et `verify` prouve que la récupération fonctionne à nouveau.
Aucune sauvegarde automatisée notes + index n'existe. Les notes ne font pas partie de cette sauvegarde : elles vivent
dans `vault/`, à versionner dans git ou avec votre propre outil — `apply` ne les gère pas.

### Confidentialité

- Tout reste sur l'hôte : aucune télémétrie, aucun appel cloud, aucun téléchargement de
  modèle. L'embedding est calculé localement.
- Le seul appel réseau va à votre Qdrant, sur `127.0.0.1` par défaut.
- Les identifiants vivent dans des variables d'environnement ; la config ne stocke que
  leurs *noms*. Le serveur MCP est lancé avec la clé en lecture seule.
- Les journaux enregistrent des événements et des identifiants de notes, jamais le corps
  des notes.
- `doctor` affiche chemins et compteurs, jamais le contenu. Relisez son JSON avant de le
  coller quelque part.

### Revenir sur une mauvaise version

1. `git -C <clone> checkout <tag précédent>` puis réinstallez.
2. `hermes-bdc-memory rollback --config <cfg>` pour restaurer la configuration écrite par
   la version précédente.
3. `ingest` à nouveau ; le registre et la collection sont dérivés de `vault/`, donc une
   ré-ingestion reconstruit l'index sans toucher aux notes.

### Limites

Aucune installation de production n'a été répétée. Scrib n'est pas intégré (contrat de
fichiers seulement). Pas d'embedding neuronal. Pas de benchmark d'échelle. Sauvegardes
non chiffrées. Enregistrement MCP manuel. La liste complète est dans les notes de version.
