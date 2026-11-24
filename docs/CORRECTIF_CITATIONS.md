# Fiabilité des sources et des citations — correctif ResearchPilot

Ce document décrit les changements appliqués pour garantir que les citations
d'un rapport reposent sur des sources réellement fournies et pertinentes.

## Fichiers modifiés

| Fichier | Changement |
| --- | --- |
| `src/researchpilot/tools/citations.py` | **Nouveau.** Registre de sources partagé et normalisation des URL. |
| `src/researchpilot/tools/write/__init__.py` | Délègue la construction du registre au module partagé. |
| `src/researchpilot/agents/analyst.py` | Identifiants de sources, confiance, preuves et rejet des sources inconnues. |
| `src/researchpilot/agents/writer.py` | Citations par `source_ids`, validation stricte, retry unique, bibliographie filtrée et règles de titre. |
| `src/researchpilot/agents/validator.py` | **Nouveau.** Validation factuelle des affirmations et de l'alignement titre/contenu. |
| `src/researchpilot/graph.py` | Exposition de `report_validated` dans le résultat final. |
| `src/researchpilot/__init__.py` | Affichage des identifiants, de la confiance et de l'état de validation. |
| `tests/unit/test_writer_citations.py` | **Nouveau.** Tests des citations, du retry et de la bibliographie. |
| `tests/unit/test_analyst_sources.py` | **Nouveau.** Tests des identifiants et du rejet des sources inconnues. |
| `tests/unit/test_validator.py` | **Nouveau.** Tests de la validation factuelle et du contrôle de périmètre. |
| `docs/CORRECTIF_CITATIONS.md` | Ce document. |

`src/researchpilot/agents/researcher.py` n'a pas été modifié : il fournit déjà
les sources nécessaires et les transmet correctement au reste du pipeline.

## 1. Problèmes traités

- Des URL inventées ou absentes des sources pouvaient faire échouer le Writer.
- Les faits de l'Analyst n'avaient pas d'identifiants de sources stables.
- La bibliographie pouvait contenir des références jamais citées.
- La validation vérifiait l'existence des références, pas le soutien factuel.
- Le titre pouvait promettre un classement ou une sélection non justifiée.

## 2. Registre de sources partagé

Nouveau module : `src/researchpilot/tools/citations.py`.

Il fournit :

- `normalize_url()` pour dédupliquer les variantes d'URL ;
- `build_source_registry()` pour attribuer des identifiants stables `S1`, `S2`,
  etc.

L'Analyst et le Writer utilisent désormais la même fonction. Les identifiants
des faits, du brouillon et de la bibliographie sont donc cohérents.

`ReportWritingTools.build_citation_registry()` délègue à ce registre partagé :
son comportement public reste identique.

## 3. Analyst : faits élémentaires sourcés

Dans `src/researchpilot/agents/analyst.py` :

- `SourceSummary` reçoit `source_id`.
- `AtomicFact` reçoit `source_ids` et `confidence`
  (`high`, `medium`, `low`).
- `Contradiction` reçoit `source_a_id` et `source_b_id`.
- Chaque page est présentée au modèle avec `SOURCE ID` et `SOURCE URL`.
- Le prompt demande des identifiants, une preuve et un niveau de confiance.
- `_normalize_report_sources()` vérifie le résultat du modèle :
  - les URL sont normalisées et remplacées par leur URL canonique ;
  - les identifiants sont vérifiés dans le registre ;
  - les URL inconnues et les identifiants inconnus sont rejetés ;
  - un fait sans source utilisable est rejeté ;
  - les champs `source_ids` et `source_urls` sont complétés l'un par l'autre.

Exemple de fait produit :

```json
{
  "statement": "La série compte cinq épisodes.",
  "category": "Séries",
  "source_urls": ["https://example.com/series"],
  "source_ids": ["S3"],
  "evidence": "La source indique explicitement cinq épisodes.",
  "confidence": "high"
}
```

## 4. Writer : identifiants stables et correction ciblée

Dans `src/researchpilot/agents/writer.py` :

- Le registre est construit avant la génération du brouillon.
- `ReportParagraph` accepte `source_ids` et conserve `source_urls` pour la
  compatibilité.
- Le prompt demande au modèle de citer uniquement les identifiants autorisés.
- `_find_unsupported_source_ids()` détecte les identifiants inconnus.
- `_find_unsupported_urls()` conserve la validation stricte des URL.
- Une seule nouvelle tentative est effectuée avec un feedback contenant :
  - les identifiants invalides ;
  - les URL invalides ;
  - les identifiants et URL autorisés ;
  - une instruction de correction.
- Si le second brouillon reste invalide, une `ValueError` est levée.
- `_urls_to_source_ids()` convertit les références URL ou identifiants en
  identifiants du registre, en rejetant toute référence inconnue.

Le prompt ajoute aussi des règles d'alignement :

- le titre doit décrire les catégories réellement couvertes ;
- un titre « meilleur » ou « classement » exige des critères explicites ;
- les catégories hétérogènes doivent être présentées avec un titre neutre et
  une explication du périmètre.

## 5. Bibliographie cohérente avec le corps du rapport

Après conversion des paragraphes en identifiants :

1. le Writer calcule `used_ids` à partir des paragraphes ;
2. il ne transmet au rendu que les sources réellement citées ;
3. `unused_source_ids` est conservé dans le résultat de validation.

Une source non citée n'apparaît donc plus dans la bibliographie. Elle reste
signalée pour diagnostic, sans être ajoutée artificiellement au texte.

## 6. Validation factuelle séparée

Nouveau module : `src/researchpilot/agents/validator.py`.

`validate_factual_support()` compare chaque paragraphe cité aux faits et preuves
produits par l'Analyst. Il retourne :

- `valid` : `True`, `False`, ou `None` si la validation est impossible ;
- `checked_claims` ;
- `unsupported_claims` avec la raison de chaque rejet ;
- `scope_alignment` et `scope_comment` pour le titre et l'introduction ;
- `message`.

Règles appliquées :

- aucune connaissance extérieure n'est autorisée ;
- une simple mention du sujet ne suffit pas ;
- les détails importants (noms, rôles, dates, nombres) doivent être confirmés ;
- une preuve absente ou ambiguë rend l'affirmation non soutenue ;
- un paragraphe sans identifiant de source est signalé.

Si le validateur lui-même échoue, le pipeline ne plante pas : la validation est
marquée `None` et l'erreur est journalisée.

## 7. Niveaux de validation

| Niveau | Contrôle | Composant |
| --- | --- | --- |
| 1 | Les références existent dans le registre | `ReportWritingTools.validate_citations()` |
| 1 | Les URL et identifiants du brouillon sont autorisés | `writer.py` |
| 2 | La preuve soutient l'affirmation | `validator.py` |
| 3 | Titre, périmètre et bibliographie sont cohérents | `validator.py` + Writer |

Le résultat final expose :

```python
{
    "valid": bool,
    "structure": {...},
    "citations": {...},
    "factual": {...},
    "used_source_ids": [...],
    "unused_source_ids": [...],
}
```

## 8. Graphe et résultat final

`src/researchpilot/graph.py` transmet déjà les mêmes `sources` au Researcher, à
l'Analyst et au Writer. Le résultat public ajoute :

```python
"report_validated": bool(validation.get("valid")),
```

Le CLI affiche désormais les identifiants de sources, la confiance des faits et
l'état de validation. Un rapport rédigé est donc distinct d'un rapport validé.

## 9. Ordre du pipeline

1. Le Researcher collecte les sources.
2. L'Analyst attribue les identifiants et produit des faits avec preuves.
3. Le Writer reçoit le registre et génère un brouillon avec `source_ids`.
4. Les identifiants et URL sont validés ; une correction est tentée une fois.
5. Les références sont converties en identifiants du registre.
6. La validation factuelle compare les paragraphes aux preuves.
7. La bibliographie est limitée aux sources citées.
8. Le rapport est rendu, validé puis exporté si demandé.

## 10. Tests

Fichiers ajoutés :

- `tests/unit/test_writer_citations.py` ;
- `tests/unit/test_analyst_sources.py` ;
- `tests/unit/test_validator.py`.

Scénarios couverts :

- brouillon valide sans retry ;
- URL inconnue puis correction ;
- identifiant inconnu puis correction ;
- échec persistant après retry ;
- conversion URL → identifiant ;
- rejet des références inconnues ;
- bibliographie limitée aux sources citées ;
- attribution automatique des identifiants dans l'Analyst ;
- rejet des sources inconnues dans l'Analyst ;
- affirmation non soutenue ;
- affirmation sans citation ;
- désalignement du titre ;
- panne du validateur sans crash du pipeline.

Commande :

```sh
GEMINI_API_KEY=dummy uv run python -m unittest discover -s tests/unit -p 'test*.py' -v
```

Résultat : **23 tests OK**.

## 11. Contrôles qualité

```text
ruff format --check  → OK
ruff check           → OK
pyright              → 0 erreur
unittest             → 23 tests OK
```

## 12. Limites

- La validation factuelle utilise les preuves extraites par l'Analyst, pas une
  relecture complète de chaque page source.
- Une seule correction est tentée pour les références invalides.
- La validation factuelle signale les problèmes via `validation.valid`, sans
  relancer automatiquement le Writer.
- Un validateur indisponible produit `valid: None` : le rapport n'est pas
  déclaré vérifié, mais il n'est pas bloqué.
