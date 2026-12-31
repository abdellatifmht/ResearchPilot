# Citations et validation des rapports

Les chemins ci-dessous sont relatifs à `src/researchpilot/`.

## De la recherche aux faits

1. `agents/researcher.py` recueille les résultats des outils de recherche.
   `agents/graph.py` transmet la liste des sources à l’analyste puis au rédacteur.
2. Dans `tools/citations.py`, `build_source_registry()` déduplique les URL
   et attribue des identifiants stables comme `S1` et `S2`.
3. Dans `tools/analysis.py`, `prepare_sources()` récupère le contenu des pages.
   Si seule la deuxième page est lisible, elle conserve l’identifiant `S2`.
4. `agents/analyst.py` demande au modèle de fournir les faits, les preuves
   et le niveau de confiance. `normalize_report_sources()` vérifie les références
   par rapport aux pages effectivement lues. Les modèles sont dans `schemas.py`.

Voici un exemple de fait associé à la troisième source.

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

## Rédaction et correction

`agents/writer.py` fournit au modèle les identifiants autorisés.
Dans `tools/citations.py`, `resolve_sections()` convertit les URL et identifiants
du brouillon en références au registre. Si des références sont inconnues,
`UnknownCitations` les regroupe pour que le rédacteur puisse les corriger.

`tools/validation.py` signale les paragraphes sans référence et prépare les
preuves associées à chaque affirmation. `agents/validator.py` demande au modèle
de vérifier les paragraphes et de comparer le titre et l’introduction au
contenu. Une simple mention du sujet ne suffit pas à confirmer une affirmation.
Si le modèle est indisponible, les rejets déjà établis sont conservés.

Le rédacteur dispose d’une seule correction pour l’ensemble du brouillon.
Elle peut servir à corriger des citations, des affirmations ou le périmètre.
Des références encore inconnues après correction bloquent l’export.

## Rapport final

`tools/write.py` limite la bibliographie aux sources citées, vérifie la
structure du Markdown et contrôle les numéros des citations. Le résultat
expose `report_validated` et le détail des contrôles dans `validation`.

| Champ de `validation` | Contenu |
| --- | --- |
| `structure` | Présence du titre et des sections requises |
| `citations` | Correspondance des numéros avec la bibliographie |
| `factual` | Paragraphes vérifiés, rejets et adéquation du titre et de l’introduction |
| `used_source_ids`, `unused_source_ids` | Sources citées et sources écartées |
| `valid` | Résultat global |

Quand le rapport est produit mais reste à vérifier, il contient un
avertissement et la commande renvoie le code de sortie `3`.

## Tests

Les tests incluent un parcours complet avec Gemini et Tavily simulés, du
premier appel de recherche à la relecture du fichier Markdown exporté.
Ils fonctionnent sans clé API.

```sh
uv run --locked python -m unittest discover -s tests/unit -v
```

## Limites

La validation compare les paragraphes aux preuves extraites par l'analyste.
Elle ne garantit ni l'exactitude des pages sources ni celle de chaque
formulation de la synthèse. Les sources originales restent à consulter.
