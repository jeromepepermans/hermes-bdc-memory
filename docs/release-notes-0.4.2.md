# Release notes — 0.4.2

**Distribution fix.** 0.4.1 shipped the hybrid work but its metadata still said 0.4.0:
`pip show` and `hermes-bdc-memory --version` reported the wrong version. Nothing else
changed in the product.

## English

- `pyproject.toml` and `bdc_memory.__version__` now agree on **0.4.2**.
- The wheel is built and checked: filename (`hermes_bdc_memory-0.4.2-py3-none-any.whl`),
  `Version: 0.4.2` metadata, the pinned E5 manifest inside the package, and `--version`
  after a clean-venv install.
- The Hermes end-to-end test added after 0.4.1 is part of this release's CI: a note that
  arrives after the first session is ingested with `ingest --hybrid`, and a fresh Hermes
  session retrieves it by paraphrase, with the tool result read in full from the stub log.

## Français

- `pyproject.toml` et `bdc_memory.__version__` annoncent désormais **0.4.2**.
- La wheel est construite et contrôlée : nom de fichier
  (`hermes_bdc_memory-0.4.2-py3-none-any.whl`), métadonnée `Version: 0.4.2`, manifeste E5
  épinglé présent dans le paquet, et `--version` après installation dans un venv propre.
- Le test de bout en bout Hermes ajouté après la 0.4.1 fait partie de la CI de cette
  version : une note qui arrive après la première session est ingérée par
  `ingest --hybrid`, et une session Hermes neuve la retrouve par paraphrase, le résultat
  d'outil étant lu en entier dans le log du stub.

Synthetic data only. No production, profile, Scrib or global skill touched.
